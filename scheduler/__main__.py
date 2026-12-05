"""Entry point: `python -m scheduler` — every TRANSFORM_INTERVAL_SECONDS: dbt build over data/raw, then publish
gold (interface I4). Run one cycle only with `python -m scheduler --once`."""

import logging
import sys

from common.settings import load_settings
from scheduler.pipeline import cycle, run_forever

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
settings = load_settings()
if "--once" in sys.argv:
    sys.exit(0 if cycle(settings) == "published" else 1)
run_forever(settings)
