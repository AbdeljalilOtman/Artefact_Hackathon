"""Scheduler: transform what is already in data/raw, then publish gold (interfaces I4).

The scheduler never calls a source. The collector (GBFS) and the loaders service (GCS trips, Open-Meteo)
land raw files first; each cycle the scheduler runs `dbt build` over them and, if it passes, publishes:

  data/published/<run_id>/<table>.parquet + run_metadata.json   one complete publication (last 10 kept)
  data/published/current.json                                    written last; points to the latest run
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import duckdb

from common.rawio import iso_utc, read_jsonl, utc_now, write_atomic
from common.settings import Settings

log = logging.getLogger("scheduler")

PUBLISHED_TABLES = [
    "live_board",
    "pipeline_health",
    "lost_trips_station_day",
    "demand_profile",
    "top_routes",
    "rain_effect",
    "usage_monthly",
]
KEEP_RUNS = 10
DBT_TIMEOUT_S = 600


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


def run_dbt(settings: Settings, run_id: str, status: dict) -> bool:
    dbt_vars = {
        "run_id": run_id,
        "has_trips": status["has_trips"],
        "has_weather": status["has_weather"],
        "trip_months_requested": len(settings.trip_months),
    }
    cmd = ["dbt", "build", "--vars", json.dumps(dbt_vars), "--quiet", "--no-use-colors"]
    started = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=DBT_TIMEOUT_S, check=False)
    took = time.monotonic() - started
    if proc.returncode != 0:
        log.error("dbt build failed in %.1fs:\n%s", took, (proc.stdout + proc.stderr)[-4000:])
        return False
    log.info("dbt build passed in %.1fs", took)
    return True


def publish(settings: Settings, run_id: str, status: dict) -> Path:
    """Export gold tables to a new run folder, check it, then point current.json at it (D13)."""
    pub = settings.published_dir
    run_dir = pub / run_id
    tmp_dir = pub / f".{run_id}.tmp"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True)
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
            if t not in existing:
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
        "baseline_version": None,
        "config": {
            "business_timezone": settings.business_timezone,
            "transform_interval_seconds": settings.transform_interval_seconds,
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
    if not run_dbt(settings, run_id, status):
        return "failed"
    run_dir = publish(settings, run_id, status)
    log.info("published %s (trips=%s, weather=%s)", run_dir.name, status["has_trips"], status["has_weather"])
    return "published"


def run_forever(settings: Settings) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    with open(settings.data_dir / ".scheduler.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # one scheduler, one DuckDB writer (principle 3)
        while True:
            started = time.monotonic()
            try:
                cycle(settings)
            except Exception:  # a failed cycle is logged and retried; the last publication stays live
                log.exception("cycle failed")
            time.sleep(max(5.0, settings.transform_interval_seconds - (time.monotonic() - started)))
