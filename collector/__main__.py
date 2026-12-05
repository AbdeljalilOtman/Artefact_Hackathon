"""Entry point: `python -m collector` — always-on GBFS poller (milestone M3, interface I1)."""

import logging

from collector.gbfs import Collector
from common.settings import load_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
settings = load_settings()
Collector(index_url=settings.gbfs_index_url, gbfs_dir=settings.raw_dir / "gbfs").run_forever()
