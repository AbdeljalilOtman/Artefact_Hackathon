"""Scheduler: transform what is already in data/raw, then publish gold (interfaces I4).

The scheduler never calls a source (D22). The collector (GBFS) and the loaders service (GCS trips, Open-Meteo)
land raw files first; each cycle the scheduler runs `dbt build` over them and, if it passes, publishes:

  data/published/<run_id>/<table>.parquet + run_metadata.json   one complete publication (last 10 kept)
  data/published/current.json                                    written last; points to the latest run

History models (dbt tag `history`: station_id_map, trip, trip_rejects, station_hour, demand_profile) take about a minute over 11M trips, so
they are rebuilt only when the trip manifest or the dbt code changed (D24); every other cycle excludes them and
the live models reuse the last history tables.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import duckdb
import yaml

from common.rawio import iso_utc, read_jsonl, utc_now, write_atomic
from common.settings import Settings

log = logging.getLogger("scheduler")

PUBLISHED_TABLES = [
    "live_board",
    "pipeline_health",
    "lost_trips_station_day",
    "lost_trips_segment",
    "station_interval",
    "demand_profile",
]
# A table built only when its source has landed (D23). Without the source, dbt skips the model but an old table
# may still sit in the warehouse: it is not published, so a publication never mixes in stale results.
NEEDS_SOURCE = {"demand_profile": "has_trips"}
KEEP_RUNS = 10
DBT_TIMEOUT_S = 1800  # a history rebuild takes about a minute; this only stops a hung build
HISTORY_TABLES = (
    ("silver", "station_id_map"),
    ("silver", "trip"),
    ("silver", "trip_rejects"),
    ("silver", "station_hour"),
    ("gold", "demand_profile"),
)
# dbt vars copied into run_metadata.json, so the dashboard and `make status` use the limits the build used
PUBLISHED_VARS = (
    "max_station_report_age_seconds",
    "max_feed_age_seconds",
    "max_collection_age_seconds",
    "max_weather_age_seconds",
    "min_trip_link_coverage",
)


def _any(pattern_root: Path, pattern: str) -> bool:
    return pattern_root.exists() and next(pattern_root.glob(pattern), None) is not None


def raw_status(raw: Path) -> dict:
    """What has landed in data/raw. GBFS is required; trips and weather are optional."""
    gbfs = raw / "gbfs"
    return {
        "gbfs_ready": all(
            _any(gbfs / f, "*/*.json.gz") for f in ("station_status", "station_information", "system_regions")
        )
        and (gbfs / "_fetch_log.jsonl").exists(),
        "has_trips": _any(raw / "trips" / "parquet", "*/*.parquet")
        and (raw / "trips" / "_manifest.jsonl").exists(),
        "has_weather": _any(raw / "weather", "*/*/*.json.gz")
        and (raw / "weather" / "_manifest.jsonl").exists(),
    }


def history_signature(settings: Settings) -> str:
    """Changes when a trip month lands or the dbt code changes: then the history models must be rebuilt."""
    h = hashlib.sha256()
    manifest = settings.raw_dir / "trips" / "_manifest.jsonl"
    h.update(manifest.read_bytes() if manifest.exists() else b"")
    project = Path(os.environ.get("DBT_PROJECT_DIR", "dbt"))
    for f in sorted(project.glob("**/*")):
        if f.suffix in (".sql", ".yml") and "target" not in f.parts and "logs" not in f.parts:
            h.update(f.as_posix().encode() + f.read_bytes())
    return h.hexdigest()


def dbt_project_vars() -> dict:
    project = Path(os.environ.get("DBT_PROJECT_DIR", "dbt")) / "dbt_project.yml"
    return yaml.safe_load(project.read_text()).get("vars", {})


def _state_path(settings: Settings) -> Path:
    return settings.data_dir / ".history_state.json"


def needs_history(settings: Settings, status: dict, signature: str) -> bool:
    if not status["has_trips"]:
        return False  # history models are disabled without trips (D23)
    state = _state_path(settings)
    if not state.exists() or json.loads(state.read_text()).get("signature") != signature:
        return True
    if not settings.warehouse_path.exists():
        return True
    con = duckdb.connect(str(settings.warehouse_path), read_only=True)
    try:
        existing = set(
            con.execute("select table_schema, table_name from information_schema.tables").fetchall()
        )
    finally:
        con.close()
    return not all(t in existing for t in HISTORY_TABLES)


def run_dbt(settings: Settings, run_id: str, status: dict, with_history: bool = True) -> bool:
    dbt_vars = {
        "run_id": run_id,
        "has_trips": status["has_trips"],
        "has_weather": status["has_weather"],
        "trip_months_requested": len(settings.trip_months),
        "business_timezone": settings.business_timezone,
    }
    cmd = ["dbt", "build", "--vars", json.dumps(dbt_vars), "--quiet", "--no-use-colors"]
    cmd += ["--exclude", "test_type:unit"]  # unit tests run in pytest, not every minute
    if not with_history:
        cmd += ["tag:history"]
    started = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=DBT_TIMEOUT_S, check=False)
    took = time.monotonic() - started
    if proc.returncode != 0:
        log.error("dbt build failed in %.1fs:\n%s", took, (proc.stdout + proc.stderr)[-4000:])
        return False
    log.info("dbt build passed in %.1fs%s", took, " (history rebuilt)" if with_history else "")
    return True


def publish(settings: Settings, run_id: str, status: dict) -> Path:
    """Export gold tables to a new run folder, check it, then point current.json at it (D13)."""
    pub = settings.published_dir
    run_dir = pub / run_id
    tmp_dir = pub / f".{run_id}.tmp"
    for leftover in pub.glob(".*.tmp"):  # from a publication that failed half-way
        shutil.rmtree(leftover, ignore_errors=True)
    tmp_dir.mkdir(parents=True)
    try:
        return _publish(settings, run_id, status, run_dir, tmp_dir)
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def _publish(settings: Settings, run_id: str, status: dict, run_dir: Path, tmp_dir: Path) -> Path:
    pub = settings.published_dir
    con = duckdb.connect(str(settings.warehouse_path), read_only=True)
    try:
        existing = {
            r[0]
            for r in con.execute(
                "select table_name from information_schema.tables where table_schema = 'gold'"
            ).fetchall()
        }
        tables, rows = [], {}
        for t in PUBLISHED_TABLES:
            if t not in existing or not status.get(NEEDS_SOURCE.get(t, "gbfs_ready"), False):
                continue
            out = tmp_dir / f"{t}.parquet"
            con.execute(f"COPY gold.{t} TO '{out}' (FORMAT parquet)")
            rows[t] = con.execute(f"select count(*) from read_parquet('{out}')").fetchone()[0]
            tables.append(t)
        latest_snapshot = con.execute("select max(snapshot_at_utc) from silver.station_snapshot").fetchone()[
            0
        ]
        collection_start = con.execute("select min(snapshot_at_utc) from silver.station_snapshot").fetchone()[
            0
        ]
        baseline_version = (
            con.execute("select any_value(baseline_version) from gold.demand_profile").fetchone()[0]
            if "demand_profile" in tables
            else None
        )
    finally:
        con.close()
    if "live_board" not in tables or rows["live_board"] == 0:
        raise RuntimeError("publication check failed: live_board missing or empty")

    trip_manifest = read_jsonl(settings.raw_dir / "trips" / "_manifest.jsonl")
    metadata = {
        "run_id": run_id,
        "calculated_at_utc": iso_utc(utc_now()),
        "tables": tables,
        "rows": rows,
        "latest_snapshot_utc": latest_snapshot.isoformat() + "Z" if latest_snapshot else None,
        "collection_start_utc": collection_start.isoformat() + "Z" if collection_start else None,
        "trip_months_loaded": sorted({r["month"] for r in trip_manifest}),
        "trip_months_requested": list(settings.trip_months),
        "sources": status,
        "baseline_version": baseline_version,
        "config": {
            "business_timezone": settings.business_timezone,
            "transform_interval_seconds": settings.transform_interval_seconds,
            **{k: v for k, v in dbt_project_vars().items() if k in PUBLISHED_VARS},
        },
    }
    write_atomic(tmp_dir / "run_metadata.json", json.dumps(metadata, indent=2).encode())
    os.replace(tmp_dir, run_dir)
    current = {"run_id": run_id, "published_at_utc": iso_utc(utc_now()), "tables": tables}
    write_atomic(pub / "current.json", json.dumps(current).encode())

    runs = sorted(p for p in pub.iterdir() if p.is_dir() and not p.name.startswith("."))
    for old in runs[:-KEEP_RUNS]:
        shutil.rmtree(old, ignore_errors=True)
    return run_dir


def cycle(settings: Settings) -> str:
    status = raw_status(settings.raw_dir)
    if not status["gbfs_ready"]:
        log.info("waiting for the collector's first GBFS files in %s", settings.raw_dir / "gbfs")
        return "waiting"
    run_id = utc_now().strftime("%Y%m%dT%H%M%SZ")
    signature = history_signature(settings)
    with_history = needs_history(settings, status, signature)
    if with_history:
        log.info("trip history or dbt code changed: rebuilding the history models (about a minute)")
    if not run_dbt(settings, run_id, status, with_history=with_history):
        return "failed"
    if with_history:
        write_atomic(_state_path(settings), json.dumps({"signature": signature, "run_id": run_id}).encode())
    run_dir = publish(settings, run_id, status)
    log.info("published %s (trips=%s, weather=%s)", run_dir.name, status["has_trips"], status["has_weather"])
    return "published"


@contextmanager
def scheduler_lock(settings: Settings):
    """One scheduler, one DuckDB writer (principle 3): `--once` waits while the service is mid-cycle."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    with open(settings.data_dir / ".scheduler.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def run_once(settings: Settings) -> str:
    with scheduler_lock(settings):
        return cycle(settings)


def run_forever(settings: Settings) -> None:
    with scheduler_lock(settings):
        while True:
            started = time.monotonic()
            try:
                cycle(settings)
            except Exception:  # a failed cycle is logged and retried; the last publication stays live
                log.exception("cycle failed")
            time.sleep(max(5.0, settings.transform_interval_seconds - (time.monotonic() - started)))
