"""M6 acceptance checks, end to end: raw GBFS files -> dbt build -> published live board (I4).

Uses synthetic snapshots timed relative to now, so the live window and freshness rules apply.
"""

import json
import subprocess
import time
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from collector.gbfs import save_snapshot
from common.rawio import append_jsonl
from common.settings import load_settings
from scheduler.pipeline import cycle, raw_status

REPO = Path(__file__).resolve().parents[1]


def station(sid, bikes, docks, last_reported, installed=1, renting=1, returning=1):
    return {
        "station_id": sid,
        "num_bikes_available": bikes,
        "num_ebikes_available": 0,
        "num_bikes_disabled": 0,
        "num_docks_available": docks,
        "num_docks_disabled": 0,
        "is_installed": installed,
        "is_renting": renting,
        "is_returning": returning,
        "last_reported": last_reported,
    }


def write(gbfs, feed, last_updated, payload):
    body = json.dumps({"last_updated": last_updated, "ttl": 60, "version": "2.3", "data": payload}).encode()
    append_jsonl(gbfs / "_fetch_log.jsonl", save_snapshot(gbfs, feed, "https://x", 200, body))


def write_trips(trips_dir):
    """January 2026: station B (trip ID 1000.01) has exactly 12 departures in every hour; A has no trips."""
    out = trips_dir / "parquet" / "month=202601" / "part-0.parquet"
    out.parent.mkdir(parents=True)
    duckdb.sql(f"""
        copy (
            select 'r' || h || '_' || k as ride_id, 'classic_bike' as rideable_type,
                   strftime(ts, '%Y-%m-%d %H:%M:%S') as started_at,
                   strftime(ts + interval 10 minute, '%Y-%m-%d %H:%M:%S') as ended_at,
                   'Station B' as start_station_name, '1000.01' as start_station_id,
                   'Station B' as end_station_name, '1000.01' as end_station_id,
                   '40.7' as start_lat, '-74.0' as start_lng, '40.7' as end_lat, '-74.0' as end_lng,
                   'member' as member_casual, 'synthetic.csv' as _source_file
            from (select h, k, timestamp '2026-01-01' + to_hours(h) + to_minutes(k * 4) as ts
                  from range(744) a(h), range(12) b(k))
        ) to '{out}' (format parquet)""")
    append_jsonl(
        trips_dir / "_manifest.jsonl",
        {
            "month": "202601",
            "generation": "1",
            "csv_rows": 8928,
            "parquet_rows": 8928,
            "loaded_at_utc": "2026-12-05T00:00:00Z",
        },
    )


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    with pytest.MonkeyPatch.context() as monkeypatch:
        yield from _publish(tmp_path_factory.mktemp("pipeline") / "data", monkeypatch)


def _publish(data, monkeypatch):
    gbfs = data / "raw" / "gbfs"
    now = int(time.time())
    t0, t1, t2 = now - 150, now - 90, now - 30
    info = [
        {
            "station_id": s,
            "name": f"Station {s}",
            "short_name": f"{i}000.01",
            "lat": 40.7,
            "lon": -74.0,
            "capacity": 20,
            "region_id": "71",
        }
        for i, s in enumerate(["A", "B", "C", "D", "F"])
    ]
    info[3]["region_id"] = "70"  # Jersey City: out of scope (D6)
    removed = {**info[0], "station_id": "E", "name": "Station E", "short_name": "9000.01"}
    write(gbfs, "station_information", t0 - 60, {"stations": [*info, removed]})  # E is later removed
    write(gbfs, "station_information", t0, {"stations": info})
    write(
        gbfs,
        "system_regions",
        t0,
        {
            "regions": [
                {"region_id": "71", "name": "NYC District"},
                {"region_id": "70", "name": "JC District"},
            ]
        },
    )
    for t, b_bikes in ((t0, 5), (t1, 0), (t2, 0)):
        write(
            gbfs,
            "station_status",
            t,
            {
                "stations": [
                    station("A", 0, 20, t - 10),  # empty since the first snapshot -> start unknown
                    station("B", b_bikes, 15, t - 10),  # becomes empty at t1
                    station("C", 0, 20, 86400),  # decommissioned report (D18) -> UNKNOWN, never empty
                    station("D", 0, 20, t - 10),  # out of NYC scope
                    station("E", 0, 20, t - 10),  # no longer in station_information -> not on the board
                    *([station("F", 0, 20, t - 10)] if t < t2 else []),  # missing from the newest feed
                ]
            },
        )
    write_trips(data / "raw" / "trips")
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("DBT_PROJECT_DIR", str(REPO / "dbt"))
    monkeypatch.setenv("DBT_PROFILES_DIR", str(REPO / "dbt"))
    monkeypatch.chdir(REPO)
    settings = load_settings()
    assert raw_status(settings.raw_dir) == {"gbfs_ready": True, "has_trips": True, "has_weather": False}
    assert cycle(settings) == "published"
    pointer = json.loads((data / "published" / "current.json").read_text())
    board = pd.read_parquet(data / "published" / pointer["run_id"] / "live_board.parquet").set_index(
        "station_id"
    )
    run_dir = data / "published" / pointer["run_id"]
    health = pd.read_parquet(run_dir / "pipeline_health.parquet")
    lost = pd.read_parquet(run_dir / "lost_trips_station_day.parquet").set_index("station_id")
    meta = json.loads((run_dir / "run_metadata.json").read_text())
    yield board, health.set_index("measure_id"), {"t1": t1, "now": now, "lost": lost, "meta": meta}


def test_out_of_scope_station_is_not_on_the_board(published):
    board, _, _ = published
    assert sorted(board.index) == ["A", "B", "C", "F"]


def test_station_removed_from_the_feed_leaves_the_board(published):
    board, _, times = published
    assert "E" not in board.index
    assert "E" not in times["lost"].index


def test_station_missing_from_the_newest_feed_is_unknown(published):
    """PRODUCT.md §12: a station absent from the newest snapshot is unknown, even if its last report is recent."""
    board, _, _ = published
    assert board.loc["F", "rental_state"] == "UNKNOWN"
    assert board.loc["F", "action_label"] == "verify data"


def test_empty_since_first_snapshot_says_start_unknown(published):
    board, _, _ = published
    assert board.loc["A", "rental_state"] == "EMPTY"
    assert bool(board.loc["A", "start_unknown"])
    assert board.loc["A", "action_label"] == "review replenishment"


def test_shortage_timed_from_the_station_report(published):
    board, _, times = published
    assert board.loc["B", "rental_state"] == "EMPTY" and not bool(board.loc["B", "start_unknown"])
    # B changed between t0 and t1; its own last_reported (t1 - 10 s) times the change (M0 review R4)
    assert board.loc["B", "empty_since_utc"] == pd.Timestamp(times["t1"] - 10, unit="s")


def test_stale_station_is_unknown_not_empty(published):
    board, health, _ = published
    assert board.loc["C", "rental_state"] == "UNKNOWN"
    assert board.loc["C", "action_label"] == "verify data"
    assert health.loc["DQ-01", "numerator"] == 2 and health.loc["DQ-01", "denominator"] == 4


def test_publication_carries_the_limits_it_was_built_with(published):
    _, _, times = published
    config = times["meta"]["config"]
    assert config["max_feed_age_seconds"] == 300 and config["min_trip_link_coverage"] == 0.97
    assert times["meta"]["tables"] == [
        "live_board",
        "pipeline_health",
        "lost_trips_station_day",
        "lost_trips_segment",
        "station_interval",
        "demand_profile",
    ]


def test_lost_trips_use_the_station_baseline(published):
    board, _, times = published
    lost = times["lost"]
    assert board.loc["B", "expected_departures_per_hour"] == pytest.approx(12)
    assert bool(board.loc["B", "baseline_available"])
    b = lost.loc["B"]
    assert b.estimate_status == "complete" and b.scored_empty_seconds > 0
    assert b.estimated_unmet_departures == pytest.approx(12 * b.scored_empty_seconds / 3600, abs=0.01)
    assert board.loc["B", "estimated_lost_trips_today"] == pytest.approx(b.estimated_unmet_departures)


def test_station_without_baseline_says_estimate_unavailable(published):
    board, health, times = published
    a = times["lost"].loc["A"]
    assert a.estimate_status == "unavailable" and pd.isna(a.estimated_unmet_departures)
    assert not bool(board.loc["A", "baseline_available"])
    assert board.loc["A", "rental_state"] == "EMPTY"  # still on the board (DQ-04)
    assert health.loc["DQ-04", "numerator"] == 1 and health.loc["DQ-04", "denominator"] == 2
    assert health.loc["DQ-03", "value"] == pytest.approx(1.0)


def test_lost_trips_unit_tests_pass(published):
    """LT acceptance checks of PRODUCT.md §3.1/§9.2, as dbt unit tests (dbt/models/gold/_lost_trips_unit_tests.yml)."""
    proc = subprocess.run(
        ["dbt", "test", "--select", "test_type:unit", "--vars", '{"has_trips": true}', "--no-use-colors"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-3000:]
    assert "PASS=2" in proc.stdout
