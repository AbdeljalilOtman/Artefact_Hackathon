# dashboard — Streamlit

**Owner:** C — Product · **Milestone:** M8 (skeleton from T+0 on sample data)

Entry point: `streamlit run dashboard/app.py` (Compose service `dashboard`, port 8501).

Reads **only** `data/published/current.json` and the Parquet files it points to ([I4](../docs/ARCHITECTURE.md#i4--gold--dashboard-publication)) — never DuckDB or raw files.
Layout and labels: [PRODUCT.md §4](../docs/PRODUCT.md#4-dashboard-composition-and-actions): KPI row, map, action queue, selected station, data-health panel.

- **Status (Dec 5):** Mission 1 is built on the real publication: KPI row, map (with a no-WebGL fallback), action queue, other labels, data-health panel. Mission 3 columns show "estimate unavailable" until M7.
- Data age is computed from the current clock, outside any cache.
- **Done when:** it runs on live data with the collector running, and stopping the collector visibly degrades freshness.
