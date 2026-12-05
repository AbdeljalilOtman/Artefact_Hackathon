# collector — GBFS poller

**Owner:** A — Ingestion · **Milestone:** M3 (T+0:00 → 0:30, first thing on the day)

Entry point: `python -m collector` (Compose service `collector`).

Polls `station_status` every `ttl` (60 s), `station_information` and `system_regions` every hour, and saves every new snapshot byte for byte.

- **Writes:** `data/raw/gbfs/…` and `_fetch_log.jsonl`, exactly as in [interface I1](../docs/ARCHITECTURE.md#i1--collector--bronze-gbfs-files).
- **Never** touches DuckDB; never stops on an error (retry with backoff, log, continue).
- **Done when:** 10 consecutive snapshots are on disk; after `docker kill`, it restarts on its own; no gap over 2 minutes in the fetch log.
