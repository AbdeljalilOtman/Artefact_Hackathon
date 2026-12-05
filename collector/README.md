# collector — GBFS poller

**Owner:** A — Ingestion · **Milestone:** M3 (T+0:00 → 0:30, first thing on the day) · **Status:** built (Dec 5), code in `collector/gbfs.py`

Entry point: `python -m collector` (Compose service `collector`).

Polls `station_status` every `ttl` (60 s), `station_information` and `system_regions` every hour, and saves every new snapshot byte for byte.

- **Writes:** `data/raw/gbfs/…` and `_fetch_log.jsonl`, exactly as in [interface I1](../docs/ARCHITECTURE.md#i1--collector--bronze-gbfs-files).
- **Never** touches DuckDB; never stops on an error: it logs the failed fetch and retries it after a fixed 15 s (no backoff). Re-fetching the same `last_updated` writes nothing (logged `unchanged`). If the index lists none of the polled feeds, it waits 15 s and retries.
- **Done when:** 10 consecutive snapshots are on disk; after a crash it restarts on its own (simulate one with `docker compose exec collector sh -c 'kill -INT 1'`; the image has no `kill` binary. Docker never restarts a container stopped with `docker kill`); no gap over 2 minutes in the fetch log.
