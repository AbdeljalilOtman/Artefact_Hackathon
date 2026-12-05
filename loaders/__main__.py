"""Entry point: `python -m loaders` — the batch ingestion service (milestone M4, interfaces I2 and I3).

Lands the trip history (GCS) and the weather (Open-Meteo) in data/raw, as received, independently of the
scheduler, which only reads data/raw. At start-up: full weather archive + forecast, then every trip month.
Then every hour: recent weather; every day: full weather archive and trip months again (skipped if loaded).
"""

import logging
import time

from common.settings import load_settings
from loaders import trips, weather

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("loaders")

HOUR, DAY = 3600, 86400
settings = load_settings()
last_daily = 0.0
while True:
    now = time.monotonic()
    daily = last_daily == 0.0 or now - last_daily >= DAY
    weather.run(settings, full=daily)
    if daily:
        log.info("trips: %s", trips.run(settings))
        last_daily = now
    time.sleep(max(60.0, HOUR - (time.monotonic() - now)))
