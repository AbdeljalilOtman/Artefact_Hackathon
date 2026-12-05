# dbt — bronze → silver → gold

**Owner:** B — Modeling · **Milestones:** M5 (silver), M6–M7 (gold)

```
models/bronze/           sources over data/raw/ (I1–I3)
models/silver/staging/   stg_ views: typing and renaming only
models/silver/core/      dim_station, station_snapshot, weather_hour, station_id_map, trip, trip_rejects, station_hour
models/gold/             station_interval, demand_profile, lost_trips_segment, lost_trips_station_day, live_board, pipeline_health
```

Run from the repo root: `uv run --env-file .env dbt build` (`.env` sets `DBT_PROJECT_DIR` and `DBT_PROFILES_DIR`). Schemas are named exactly `bronze`, `silver`, `gold` (`macros/generate_schema_name.sql`); thresholds are dbt `vars` in `dbt_project.yml`.

Every table, its grain and its key: [DATA_MODEL.md](../docs/DATA_MODEL.md). Formulas: [PRODUCT.md](../docs/PRODUCT.md). Acceptance checks from PRODUCT.md §12 become dbt tests.
Built so far (Dec 5): every bronze model; `stg_station_status`, `stg_station_information`, `stg_trips`, `stg_weather_hourly`; `dim_station`, `station_snapshot`, `weather_hour`, `station_id_map`, `trip`, `trip_rejects`, `station_hour`; gold `station_interval`, `demand_profile`, `lost_trips_segment`, `lost_trips_station_day`, `live_board`, `pipeline_health`. Models tagged `history` (`station_id_map`, `trip`, `trip_rejects`, `station_hour`, `demand_profile`) are rebuilt only when the trip manifest or the dbt `.sql`/`.yml` code changes (D24). P1 models (`top_routes`, `rain_effect`, `usage_monthly`) are not started. The LT acceptance examples are dbt unit tests (`models/gold/_lost_trips_unit_tests.yml`, run by pytest). Trip and weather models are enabled by the `has_trips` / `has_weather` vars, which the scheduler sets (D23); by hand: `uv run --env-file .env dbt build --vars '{"has_trips": true, "has_weather": true}'`.

**Done when (M5):** `dbt build` passes and at least 97% of trips link to a station.
