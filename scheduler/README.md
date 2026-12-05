# scheduler — dbt build → publish

**Owner:** A — Ingestion (publication step with B) · **Milestones:** M6 (publication, I4), M9

Entry point: `python -m scheduler` (Compose service `scheduler`); one cycle only: `python -m scheduler --once`, which takes the same lock as the service (`data/.scheduler.lock`) and waits while it is mid-cycle.

Every `TRANSFORM_INTERVAL_SECONDS` (60 s), one run at a time (lock file):

1. check what has landed in `data/raw` — it **never calls a source** (D22); it waits for the collector's first GBFS files;
2. `dbt build --exclude test_type:unit` (unit tests run in pytest), with trip and weather models enabled once their files exist (D23) and `business_timezone` passed as a dbt var. The `history` models are rebuilt only when the trip manifest or the dbt `.sql`/`.yml` code changed (D24; the hash is kept in `data/.history_state.json`); other cycles also exclude `tag:history`. A hung build is stopped after 30 minutes;
3. if every test passes, publish `data/published/<run_id>/` (the I4 tables + `run_metadata.json`, which carries the limits used) and rewrite `current.json` last (last 10 runs kept). A publication that fails half-way removes its `.<run_id>.tmp` folder.

Contract: [I4](../docs/ARCHITECTURE.md#i4--gold--dashboard-publication). Code: `scheduler/pipeline.py`.
**Done when:** a failed step is logged and retried at the next tick while the last publication stays readable.
