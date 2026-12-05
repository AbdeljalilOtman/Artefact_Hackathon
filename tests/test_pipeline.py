"""M6 acceptance checks, end to end: raw GBFS files -> dbt build -> published live board (I4).

Uses synthetic snapshots timed relative to now, so the live window and freshness rules apply.
"""

import json
import time
from pathlib import Path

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
        for i, s in enumerate(["A", "B", "C", "D"])
    ]
    info[3]["region_id"] = "70"  # Jersey City: out of scope (D6)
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
                ]
            },
        )
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("DBT_PROJECT_DIR", str(REPO / "dbt"))
    monkeypatch.setenv("DBT_PROFILES_DIR", str(REPO / "dbt"))
    monkeypatch.chdir(REPO)
    settings = load_settings()
    assert raw_status(settings.raw_dir) == {"gbfs_ready": True, "has_trips": False, "has_weather": False}
    assert cycle(settings) == "published"
    pointer = json.loads((data / "published" / "current.json").read_text())
    board = pd.read_parquet(data / "published" / pointer["run_id"] / "live_board.parquet").set_index(
        "station_id"
    )
    health = pd.read_parquet(data / "published" / pointer["run_id"] / "pipeline_health.parquet")
    yield board, health.set_index("measure_id"), {"t1": t1, "now": now}


def test_out_of_scope_station_is_not_on_the_board(published):
    board, _, _ = published
    assert sorted(board.index) == ["A", "B", "C"]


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
    assert health.loc["DQ-01", "numerator"] == 2 and health.loc["DQ-01", "denominator"] == 3
