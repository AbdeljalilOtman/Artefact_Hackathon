"""`make status` (scripts/status.py): exit 0 only when a publication exists and its live data is fresh (M9)."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from scripts import status


def publish(data_dir, snapshot_age_s: int) -> None:
    run = data_dir / "published" / "20261205T120000Z"
    run.mkdir(parents=True)
    latest = (datetime.now(UTC) - timedelta(seconds=snapshot_age_s)).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {"latest_snapshot_utc": latest, "trip_months_loaded": [], "trip_months_requested": ["202601"]}
    (run / "run_metadata.json").write_text(json.dumps(meta))
    (data_dir / "published" / "current.json").write_text(json.dumps({"run_id": run.name}))


@pytest.mark.parametrize(("age_s", "code"), [(30, 0), (900, 1)])
def test_exit_code_follows_freshness(tmp_path, monkeypatch, capsys, age_s, code):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    publish(tmp_path, age_s)
    assert status.main() == code
    assert ("fresh" if code == 0 else "STALE") in capsys.readouterr().out


def test_no_publication_yet(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert status.main() == 1
    assert "No publication yet" in capsys.readouterr().out
