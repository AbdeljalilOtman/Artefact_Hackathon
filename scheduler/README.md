# scheduler — loaders → dbt → publish

**Owner:** A — Ingestion (publication step with B) · **Milestones:** M4, M9

Entry point: `python -m scheduler` (Compose service `scheduler`, the only one with the GCS key).

One Python loop, one run at a time (lock file):

1. every 60 s: load new GBFS files, `dbt build` the live models, publish;
2. every hour: weather loader, then the history models;
3. at start-up and daily: trip loader, then the history models.

Publishes `data/published/<run_id>/` then rewrites `current.json` last. Contract: [I4](../docs/ARCHITECTURE.md#i4--gold--dashboard-publication).
**Done when:** a failed step is logged and retried at the next tick while the last publication stays readable.
