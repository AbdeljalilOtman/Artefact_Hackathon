"""GBFS collector: fetch the live feeds at their ttl and save every new snapshot untouched (interface I1).

File:      data/raw/gbfs/<feed>/dt=<UTC date of last_updated>/<last_updated>.json.gz  (body byte for byte, gzip)
Fetch log: data/raw/gbfs/_fetch_log.jsonl, one line per attempt, errors included.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx

from common.rawio import append_jsonl, iso_utc, sha256, utc_now, write_gzip_atomic

log = logging.getLogger("collector")

STATUS_FEED = "station_status"
SLOW_FEEDS = ("station_information", "system_regions")
SLOW_INTERVAL_S = 3600
MIN_POLL_S = 30
ERROR_RETRY_S = 15


def snapshot_path(gbfs_dir: Path, feed: str, last_updated: int) -> Path:
    day = datetime.fromtimestamp(last_updated, UTC).strftime("%Y-%m-%d")
    return gbfs_dir / feed / f"dt={day}" / f"{last_updated}.json.gz"


def save_snapshot(gbfs_dir: Path, feed: str, url: str, status: int, body: bytes) -> dict:
    """Store one response body and return its fetch-log record. Same last_updated → same file (D14)."""
    doc = json.loads(body)
    last_updated = int(doc["last_updated"])
    path = snapshot_path(gbfs_dir, feed, last_updated)
    outcome = "unchanged" if path.exists() else "new"
    if outcome == "new":
        write_gzip_atomic(path, body)
    return {
        "fetched_at_utc": iso_utc(utc_now()),
        "feed": feed,
        "url": url,
        "http_status": status,
        "outcome": outcome,
        "last_updated": last_updated,
        "ttl": doc.get("ttl"),
        "version": doc.get("version"),
        "bytes": len(body),
        "sha256": sha256(body),
        "file": str(path.relative_to(gbfs_dir)),
        "error": None,
    }


@dataclass
class Collector:
    index_url: str
    gbfs_dir: Path
    client: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=20, follow_redirects=True))
    feed_urls: dict[str, str] = field(default_factory=dict)
    next_due: dict[str, float] = field(default_factory=dict)

    @property
    def log_path(self) -> Path:
        return self.gbfs_dir / "_fetch_log.jsonl"

    def _error(self, feed: str, url: str, status: int | None, exc: Exception) -> None:
        log.warning("fetch %s failed: %s", feed, exc)
        append_jsonl(
            self.log_path,
            {
                "fetched_at_utc": iso_utc(utc_now()),
                "feed": feed,
                "url": url,
                "http_status": status,
                "outcome": "error",
                "last_updated": None,
                "ttl": None,
                "version": None,
                "bytes": None,
                "sha256": None,
                "file": None,
                "error": f"{type(exc).__name__}: {exc}"[:500],
            },
        )

    def fetch(self, feed: str, url: str) -> tuple[dict | None, bytes]:
        status = None
        try:
            resp = self.client.get(url)
            status = resp.status_code
            resp.raise_for_status()
            record = save_snapshot(self.gbfs_dir, feed, url, status, resp.content)
        except Exception as exc:  # noqa: BLE001 — never crash the loop; the error is logged (I1)
            self._error(feed, url, status, exc)
            return None, b""
        append_jsonl(self.log_path, record)
        return record, resp.content

    def discover(self) -> None:
        """Read the gbfs index (saved too) and resolve the English feed URLs."""
        record, body = self.fetch("gbfs", self.index_url)
        if record is None:
            raise RuntimeError("gbfs index unavailable")
        feeds = json.loads(body)["data"]["en"]["feeds"]
        self.feed_urls = {f["name"]: f["url"] for f in feeds}
        log.info("discovered %d feeds", len(self.feed_urls))

    def tick(self) -> float:
        """Fetch every feed that is due; return seconds until the next one."""
        now = time.monotonic()
        for feed in (STATUS_FEED, *SLOW_FEEDS):
            if feed not in self.feed_urls or now < self.next_due.get(feed, 0):
                continue
            record, _ = self.fetch(feed, self.feed_urls[feed])
            if feed == STATUS_FEED:
                interval = max(MIN_POLL_S, int((record or {}).get("ttl") or 60)) if record else ERROR_RETRY_S
            else:
                interval = SLOW_INTERVAL_S if record else ERROR_RETRY_S
            self.next_due[feed] = now + interval
            if record:
                log.info("%s %s last_updated=%s", feed, record["outcome"], record["last_updated"])
        if not self.next_due:  # the index lists none of the polled feeds: retry later instead of crashing
            log.warning("the gbfs index lists none of %s", (STATUS_FEED, *SLOW_FEEDS))
            return float(ERROR_RETRY_S)
        return max(1.0, min(self.next_due.values()) - time.monotonic())

    def run_forever(self) -> None:
        while not self.feed_urls:
            try:
                self.discover()
            except Exception as exc:  # noqa: BLE001
                log.warning("discovery failed (%s), retrying in %ss", exc, ERROR_RETRY_S)
                time.sleep(ERROR_RETRY_S)
        while True:
            time.sleep(self.tick())
