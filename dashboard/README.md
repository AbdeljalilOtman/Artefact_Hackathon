# dashboard — Streamlit

**Owner:** C — Product · **Milestone:** M8 (skeleton from T+0 on sample data)

Entry point: `streamlit run dashboard/app.py` (Compose service `dashboard`, port 8501).

Reads **only** `data/published/current.json` and the Parquet files it points to ([I4](../docs/ARCHITECTURE.md#i4--gold--dashboard-publication)) — never DuckDB or raw files.
Layout and labels: [PRODUCT.md §4](../docs/PRODUCT.md#4-dashboard-composition-and-actions): header, KPI row, then four views (map, action queue, lost trips with the selected station, data health).

- **Status (Dec 5):** Missions 1 and 3 are built on the real publication.
  - **Header:** freshness badge (Live / Stale, icon + label) and a warning when the data is stale.
  - **6 KPI tiles:** Empty · LB-01, Full · LB-02, Unmet now · LT-02, Lost today · LT-01 (tagged "partial" when some empty time has no baseline), Coverage · DQ-01, Data age. LB-03 has no tile: each station's duration is in the action queue ("For (min)") and the map hover.
  - **Four views** (segmented control): **Map** (full width, the default; state filter pills; street-map toggle with a no-WebGL fallback; per-state counts), **Action queue** (empty stations first, ranked by usual departures/h (LT-02) then duration, full stations after; columns action, station, usual dep./h, for (min), since (NY), lost today, bikes, docks; an expander lists maintenance, restricted and verify-data stations), **Lost trips** (tiles: top-5 share LT-03, "n/a" when today's total is 0, stations with lost trips, station-time observed DQ-02; top-15 ranked bar chart with a table view; one station's tiles, rental-state timeline and hour-by-hour calculation table) and **Data health** (`pipeline_health` with ✓ OK / ⚠ Check where a limit is set, informational otherwise; publication metadata).
  - Limits and formatting come from `common/display.py` (shared with `make status`); the limits are read from the run's `run_metadata.json`, with defaults. Cached run data keeps the last 2 runs.
- **Design:** the theme is in [`.streamlit/config.toml`](../.streamlit/config.toml): light and dark, system font, recessive chrome. The viewer picks light or dark in the app menu. Chart colors live in `LIGHT` / `DARK` in `app.py`, and the map's state colors pass the palette checks (color-blind and normal vision) in both modes. Red always means *empty* and comes with a label. Every chart except the map has a table: the ranked bar chart has a table view, and the station timeline comes with the hour-by-hour table.
- Data age is computed from the current clock, outside any cache.
- **Done when:** it runs on live data with the collector running, and stopping the collector visibly degrades freshness.
