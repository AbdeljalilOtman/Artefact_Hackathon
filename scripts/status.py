"""Print the state of the latest publication: `make status` runs it in the dashboard container.

Reads what the dashboard reads (interface I4): data/published/current.json and the run it points to. Never
DuckDB, never raw files. Exit code 1 when nothing is published yet or the live data is stale, so a script or
the clean-clone test (M9) can rely on it. Without Docker: `DATA_DIR=data uv run python -m scripts.status`.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

import pandas as pd

from common.settings import load_settings

MAX_FEED_AGE_S = 300  # dbt var max_feed_age_seconds, the dashboard's stale limit


def age_text(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    if seconds < 120:
        return f"{seconds} s"
    if seconds < 7200:
        return f"{seconds // 60} min"
    return f"{seconds / 3600:.1f} h"


def measure_text(row, timezone: str) -> str:
    measure_id, value, numerator, denominator = row.measure_id, row.value, row.numerator, row.denominator
    if pd.isna(value):  # a timestamp measure such as COLLECTION-start
        if pd.isna(row.source_time_utc):
            return "n/a"
        return pd.Timestamp(row.source_time_utc).tz_localize("UTC").tz_convert(timezone).strftime("%H:%M NY")
    if measure_id == "FRESH-trips":
        return f"{numerator:.0f} of {denominator:.0f} months"
    if measure_id.startswith("FRESH-"):
        return age_text(value)
    if measure_id == "LT-01":
        return f"{value:,.0f} trips"
    return f"{value:.1%}"


def main() -> int:
    settings = load_settings()
    current = settings.published_dir / "current.json"
    if not current.exists():
        print(
            "No publication yet. The scheduler publishes about 1 minute after start-up: make logs s=scheduler"
        )
        return 1
    run_id = json.loads(current.read_text())["run_id"]
    run_dir = settings.published_dir / run_id
    meta = json.loads((run_dir / "run_metadata.json").read_text())

    latest = meta.get("latest_snapshot_utc")
    age = (datetime.now(UTC) - pd.Timestamp(latest).to_pydatetime()).total_seconds() if latest else None
    fresh = age is not None and age <= MAX_FEED_AGE_S
    verdict = "fresh" if fresh else "STALE: is the collector or the scheduler stopped? make logs"
    print(f"Publication  {run_id}")
    print(f"Live data    {age_text(age) + ' old' if age is not None else 'none'} · {verdict}")
    months = meta.get("trip_months_loaded") or []
    print(f"Trips        {len(months)} of {len(meta.get('trip_months_requested') or [])} months loaded")
    print(f"Weather      {'loaded' if meta.get('sources', {}).get('has_weather') else 'not yet'}")

    health_path = run_dir / "pipeline_health.parquet"
    if health_path.exists():
        print("\nData health")
        for row in pd.read_parquet(health_path).itertuples():
            text = measure_text(row, settings.business_timezone)
            print(f"  {row.measure_id:<17}{text:<16}{row.label}")
    return 0 if fresh else 1


if __name__ == "__main__":
    sys.exit(main())
