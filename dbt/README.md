# dbt — bronze → silver → gold

**Owner:** B — Modeling · **Milestones:** M5 (silver), M6–M7 (gold)

```
models/bronze/           sources over data/raw/ (I1–I3)
models/silver/staging/   stg_ views: typing and renaming only
models/silver/core/      dim_station, station_id_map, trip, station_snapshot, station_hour, weather_hour
models/gold/             station_interval, demand_profile, live_board, lost_trips_station_day, pipeline_health (+ P1)
```

Every table, its grain and its key: [DATA_MODEL.md](../docs/DATA_MODEL.md). Formulas: [PRODUCT.md](../docs/PRODUCT.md). Acceptance checks from PRODUCT.md §12 become dbt tests.
**Done when (M5):** `dbt build` passes and at least 97% of trips link to a station.
