"""Smoke-check the three data sources: GCS trips bucket, GBFS live feed, Open-Meteo."""

import os

import httpx
from dotenv import load_dotenv
from google.cloud import storage

load_dotenv()


def check_gcs() -> None:
    bucket = os.environ.get("GCS_BUCKET")
    if not bucket:
        print("[gcs]     SKIP  set GCS_BUCKET in .env")
        return
    blobs = list(storage.Client().list_blobs(bucket, max_results=50))
    print(f"[gcs]     OK    {len(blobs)} objects in gs://{bucket}")
    for b in blobs:
        print(f"            {b.name}  {b.size / 1e6:.0f} MB")


def check_gbfs() -> None:
    idx = httpx.get(os.environ["GBFS_INDEX_URL"], timeout=10).json()
    feeds = {f["name"]: f["url"] for f in idx["data"]["en"]["feeds"]}
    status = httpx.get(feeds["station_status"], timeout=10).json()
    print(
        f"[gbfs]    OK    {len(status['data']['stations'])} stations, ttl={status['ttl']}s, feeds={sorted(feeds)}"
    )


def check_weather() -> None:
    r = httpx.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": 40.71,
            "longitude": -74.01,
            "hourly": "precipitation",
            "timezone": "America/New_York",
            "forecast_days": 1,
        },
        timeout=10,
    ).json()
    print(f"[weather] OK    {len(r['hourly']['time'])} hourly rows, tz={r['timezone']}")


if __name__ == "__main__":
    for fn in (check_gcs, check_gbfs, check_weather):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — report every source, don't stop at the first failure
            print(f"[{fn.__name__[6:]}] FAIL  {type(e).__name__}: {str(e)[:200]}")
