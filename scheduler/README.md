# scheduler — dbt build → publish

**Owner:** A — Ingestion (publication step with B) · **Milestones:** M4, M9

Entry point: `python -m scheduler` (Compose service `scheduler`); one cycle only: `python -m scheduler --once`.

Every `TRANSFORM_INTERVAL_SECONDS` (60 s), one run at a time (lock file):

1. check what has landed in `data/raw` — it **never calls a source** (D22); it waits for the collector's first GBFS files;
2. `dbt build`, with trip and weather models enabled once their files exist (D23);
3. if every test passes, publish `data/published/<run_id>/` and rewrite `current.json` last (last 10 runs kept).

Contract: [I4](../docs/ARCHITECTURE.md#i4--gold--dashboard-publication). Code: `scheduler/pipeline.py`.
**Done when:** a failed step is logged and retried at the next tick while the last publication stays readable.
