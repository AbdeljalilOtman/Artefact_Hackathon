"""M3: the collector saves each new snapshot byte for byte, once, and logs every attempt (I1)."""

import gzip
import json

import httpx

from collector.gbfs import Collector, save_snapshot, snapshot_path
from common.rawio import read_jsonl

BODY = json.dumps(
    {"last_updated": 1796475810, "ttl": 60, "version": "2.3", "data": {"stations": []}}
).encode()


def test_snapshot_saved_untouched_and_named_by_last_updated(tmp_path):
    rec = save_snapshot(tmp_path, "station_status", "https://x", 200, BODY)
    path = snapshot_path(tmp_path, "station_status", 1796475810)
    assert path.name == "1796475810.json.gz" and path.parent.name == "dt=2026-12-05"
    assert gzip.decompress(path.read_bytes()) == BODY
    assert rec["outcome"] == "new" and rec["ttl"] == 60


def test_same_snapshot_twice_is_unchanged(tmp_path):
    save_snapshot(tmp_path, "station_status", "https://x", 200, BODY)
    rec = save_snapshot(tmp_path, "station_status", "https://x", 200, BODY)
    assert rec["outcome"] == "unchanged"
    assert len(list(tmp_path.rglob("*.json.gz"))) == 1


def test_fetch_error_is_logged_not_raised(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503)))
    col = Collector(index_url="https://x/gbfs.json", gbfs_dir=tmp_path, client=client)
    record, _ = col.fetch("station_status", "https://x/station_status.json")
    assert record is None
    (line,) = read_jsonl(tmp_path / "_fetch_log.jsonl")
    assert line["outcome"] == "error" and line["http_status"] == 503


def test_index_without_the_polled_feeds_waits_instead_of_crashing(tmp_path):
    collector = Collector(index_url="https://x", gbfs_dir=tmp_path, feed_urls={"vehicle_types": "https://y"})
    assert collector.tick() == 15.0
