"""Weather loader: save every Open-Meteo response as received (interface I3).

Files:    data/raw/weather/<archive|forecast>/dt=<UTC date>/<fetched_at>.json.gz   body byte for byte, gzip
Manifest: data/raw/weather/_manifest.jsonl, one line per request, errors included.

Calls (D12, D16): the full archive from 2026-01-01 to today (daily), the archive's last 7 days and the
forecast with past_days=7&forecast_days=2 (hourly). Run alone: `python -m loaders.weather [--full]`.
"""

from __future__ import annotations

import logging
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

import httpx

from common.rawio import append_jsonl, iso_utc, sha256, utc_now, write_gzip_atomic
from common.settings import Settings, load_settings

log = logging.getLogger("loaders.weather")

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
LAT, LON = 40.7829, -73.9654  # Central Park (D12)
VARIABLES = "temperature_2m,precipitation,rain,snowfall,wind_speed_10m,weather_code"
HISTORY_START = date(2026, 1, 1)


def _params(**extra) -> dict:
    return {"latitude": LAT, "longitude": LON, "hourly": VARIABLES, "timezone": "GMT", **extra}


def requests_for(full: bool, today: date) -> list[tuple[str, str]]:
    """(api, url) pairs to fetch. The archive rejects an end_date after today."""
    calls = []
    if full:
        calls.append(
            (
                "archive",
                f"{ARCHIVE_URL}?{urlencode(_params(start_date=HISTORY_START.isoformat(), end_date=today.isoformat()))}",
            )
        )
    else:
        start = max(HISTORY_START, today - timedelta(days=7))
        calls.append(
            (
                "archive",
                f"{ARCHIVE_URL}?{urlencode(_params(start_date=start.isoformat(), end_date=today.isoformat()))}",
            )
        )
    calls.append(("forecast", f"{FORECAST_URL}?{urlencode(_params(past_days=7, forecast_days=2))}"))
    return calls


def fetch_and_save(client: httpx.Client, api: str, url: str, weather_dir: Path) -> dict:
    fetched = utc_now()
    record = {
        "fetched_at_utc": iso_utc(fetched),
        "api": api,
        "url": url,
        "http_status": None,
        "bytes": None,
        "sha256": None,
        "file": None,
        "error": None,
    }
    try:
        resp = client.get(url)
        record["http_status"] = resp.status_code
        resp.raise_for_status()
        body = resp.content
        path = weather_dir / api / f"dt={fetched:%Y-%m-%d}" / f"{fetched:%Y%m%dT%H%M%S%fZ}.json.gz"
        write_gzip_atomic(path, body)
        record.update(bytes=len(body), sha256=sha256(body), file=str(path.relative_to(weather_dir)))
    except Exception as exc:  # noqa: BLE001 — keep the last good files; the error goes to the manifest
        record["error"] = f"{type(exc).__name__}: {exc}"[:500]
        log.warning("%s fetch failed: %s", api, record["error"])
    append_jsonl(weather_dir / "_manifest.jsonl", record)
    return record


def run(settings: Settings, full: bool = False) -> list[dict]:
    weather_dir = settings.raw_dir / "weather"
    today = utc_now().date()
    out = []
    with httpx.Client(timeout=60) as client:
        for api, url in requests_for(full, today):
            rec = fetch_and_save(client, api, url, weather_dir)
            if (
                api == "archive" and rec["http_status"] == 400
            ):  # server's "today" may lag UTC: retry a day earlier
                rec = fetch_and_save(
                    client,
                    api,
                    url.replace(f"end_date={today}", f"end_date={today - timedelta(days=1)}"),
                    weather_dir,
                )
            log.info("%s: %s %s", api, rec["http_status"], rec["file"] or rec["error"])
            out.append(rec)
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    run(load_settings(), full="--full" in sys.argv)
