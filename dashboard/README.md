# dashboard — Streamlit

**Owner:** C — Product · **Milestone:** M8 (skeleton from T+0 on sample data)

Entry point: `streamlit run dashboard/app.py` (Compose service `dashboard`, port 8501).

Reads **only** `data/published/current.json` and the Parquet files it points to ([I4](../docs/ARCHITECTURE.md#i4--gold--dashboard-publication)) — never DuckDB or raw files.
Layout and labels: [PRODUCT.md §4](../docs/PRODUCT.md#4-dashboard-composition-and-actions): KPI row, map, action queue, selected station, data-health panel.

- **Status (Dec 5):** Missions 1 and 3 are built on the real publication. A header with a freshness badge and a KPI row sit above four views: **Map** (full width, the default, with a no-WebGL fallback), **Action queue** (ranked incidents, other labels), **Lost trips** (top stations, one station's hour-by-hour calculation) and **Data health** (measures with a status where a limit is documented, publication metadata).
- **Design:** the theme is in [`.streamlit/config.toml`](../.streamlit/config.toml): light and dark, system font, recessive chrome. The viewer picks light or dark in the app menu. Chart colors live in `LIGHT` / `DARK` in `app.py`, and the map's state colors pass the palette checks (color-blind and normal vision) in both modes. Red always means *empty* and comes with a label. Every chart has a table next to it.
- Data age is computed from the current clock, outside any cache.
- **Done when:** it runs on live data with the collector running, and stopping the collector visibly degrades freshness.
