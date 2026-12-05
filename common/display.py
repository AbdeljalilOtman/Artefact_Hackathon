"""Formatting and limits shared by the dashboard and `make status`; both read the I4 publication only.

The limits come from the publication itself (run_metadata.json "config", copied from the dbt vars by the
scheduler), so the board, the dashboard and `make status` always judge freshness the same way.
"""

from __future__ import annotations

import pandas as pd

# Used only for a publication made before the limits were published (same values as dbt/dbt_project.yml).
DEFAULT_LIMITS = {
    "max_feed_age_seconds": 300,
    "max_collection_age_seconds": 120,
    "max_station_report_age_seconds": 300,
    "max_weather_age_seconds": 7200,
    "min_trip_link_coverage": 0.97,
}


def limits(meta: dict) -> dict:
    config = meta.get("config") or {}
    return {k: config.get(k, v) for k, v in DEFAULT_LIMITS.items()}


def age_text(seconds: float | None) -> str:
    """60 s, 12 min, 2.3 h. A negative age (a fetch that landed while the run was publishing) reads as 0 s."""
    if seconds is None or pd.isna(seconds):
        return "n/a"
    seconds = max(int(seconds), 0)
    if seconds < 120:
        return f"{seconds} s"
    if seconds < 7200:
        return f"{seconds // 60} min"
    return f"{seconds / 3600:.1f} h"


def local_time(ts, timezone: str, date_if_not_today: bool = False) -> str:
    """A naive UTC timestamp shown as HH:MM in the business time zone ('' when missing)."""
    if ts is None or pd.isna(ts):
        return ""
    local = pd.Timestamp(ts).tz_localize("UTC").tz_convert(timezone)
    if date_if_not_today and local.date() != pd.Timestamp.now(tz=timezone).date():
        return local.strftime("%Y-%m-%d %H:%M")
    return local.strftime("%H:%M")


def measure_text(row, timezone: str) -> str:
    """One pipeline_health row's value, in the unit it is read in."""
    if pd.isna(row.value):  # a timestamp measure such as COLLECTION-start
        return local_time(row.source_time_utc, timezone) + " NY" if pd.notna(row.source_time_utc) else "n/a"
    if row.measure_id == "FRESH-trips":
        return f"{row.numerator:.0f} of {row.denominator:.0f} months"
    if row.measure_id.startswith("FRESH-"):
        return age_text(row.value)
    if row.measure_id == "LT-01":
        return f"{row.value:,.0f} trips"
    return f"{row.value:.1%}"


def measure_ok(row, lim: dict) -> bool | None:
    """True / False for the measures that have a limit, None for the informational ones."""
    if pd.isna(row.value):
        return None
    checks = {
        "FRESH-gbfs": lambda v: v <= lim["max_feed_age_seconds"],
        "FRESH-collector": lambda v: v <= lim["max_collection_age_seconds"],
        "FRESH-weather": lambda v: v <= lim["max_weather_age_seconds"],
        "FRESH-trips": lambda v: v >= 1,
        "DQ-03": lambda v: v >= lim["min_trip_link_coverage"],
    }
    check = checks.get(row.measure_id)
    return None if check is None else bool(check(row.value))
