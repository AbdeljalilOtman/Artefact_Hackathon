# Data model

**Status: v1, frozen for implementation (Dec 5).** Owner: B — Modeling. Decisions D1–D24 are in [ARCHITECTURE.md §12](ARCHITECTURE.md#12-decision-log); KPI IDs (LB-, LT-, DQ-, DP-, UT-) and their formulas are in [PRODUCT.md](PRODUCT.md).

**Layers (medallion).** Each layer is a DuckDB schema; table names match [PRODUCT.md](PRODUCT.md).

| Layer | Content | Rule | dbt folder |
|---|---|---|---|
| **bronze** | Source data as received, plus where it came from | Never modified, only appended | `models/bronze/` (sources over `data/raw/`) |
| **silver** | Typed, cleaned, deduplicated; stations and time linked | No mission-specific logic | `models/silver/staging/` (`stg_` views: typing only) and `models/silver/core/` (clean tables) |
| **gold** | Business calculations and one table per dashboard question | Only gold is published to the dashboard | `models/gold/` |

## 1. Conventions

| Rule | Example |
|---|---|
| Tables are always written with their layer: `bronze.`, `silver.`, `gold.`. | `silver.trip`, `gold.live_board` |
| Names say what one row is, in the singular; `dim_` only for shared lookup tables, `stg_` only for silver typing views. | `silver.dim_station`, `silver.station_snapshot` |
| Times are stored twice: `*_utc` (for joins) and `*_ny` (for display and "hour of day"). | `started_at_utc`, `started_at_ny` |
| IDs are always text, never numbers. | `'7293.10'`, `'1862788202397235246'` |
| Every bronze row read from a raw data file keeps where it came from; `_loaded_at` (naive UTC) exists only on `bronze.gbfs_station_status`. | `_source_file`, `_loaded_at` |
| Keys are tested in the `_*.yml` files: unique + not null on `dim_station.station_id`, `station_id_map.trip_station_id`, `trip.ride_id`, `weather_hour.hour_utc`, `live_board.station_id`, `lost_trips_station_day.station_id`, `pipeline_health.measure_id`; a unique combination on `station_snapshot`, `station_hour`, `station_interval`, `demand_profile`, `lost_trips_segment`. Bronze and staging keys are not tested. | |

## 2. How the three sources connect

```mermaid
flowchart LR
  T[silver.trip] -- "start/end trip station ID<br/>via silver.station_id_map (D2)" --> S[silver.dim_station]
  SN[silver.station_snapshot] -- "station_id (same ID, D1)" --> S
  T -- "start hour, UTC (D3)" --> W[silver.weather_hour]
  SN -- "snapshot hour, UTC (D3)" --> W
```

- **Stations** link the trips and the live feed. The live `station_id` is the key. Trip files use a different ID, which equals the live `short_name` for 98% of stations. `silver.station_id_map` maps each trip ID to one live station.
- **Time** links everything to the weather. Every fact carries an hour in UTC, and `silver.weather_hour` has at most one row per UTC hour (tested unique). No model joins the weather yet: the weather groups and the rain effect are P1.

## 3. Lineage

Edges are the `ref()` calls of the models as built.

```mermaid
flowchart LR
  r1[bronze.gbfs_station_status] --> s1[silver.stg_station_status] --> f1[silver.station_snapshot] --> f2[gold.station_interval]
  s1 --> d1
  r2[bronze.gbfs_station_information] --> s2[silver.stg_station_information] --> d1[silver.dim_station]
  r3[bronze.gbfs_system_regions] --> d1
  d1 --> f2
  r4[bronze.trips] --> s4[silver.stg_trips] --> b1[silver.station_id_map]
  d1 --> b1
  s4 --> f3[silver.trip]
  b1 --> f3
  s4 --> q1[silver.trip_rejects]
  r5[bronze.weather_hourly] --> s5[silver.stg_weather_hourly] --> d2[silver.weather_hour]
  f3 --> h1[silver.station_hour] --> m2[gold.demand_profile]
  f2 --> sg[gold.lost_trips_segment] --> m5[gold.lost_trips_station_day]
  m2 --> sg
  f2 --> m5
  m2 --> m5
  d1 --> m5
  f1 --> m5
  f1 --> m1[gold.live_board]
  f2 --> m1
  d1 --> m1
  m5 --> m1
  m2 --> m1
  l1[bronze.fetch_log] --> m1
  l1 --> ph[gold.pipeline_health]
  m1 --> ph
  m5 --> ph
  f1 --> ph
  f3 --> ph
  l2[bronze.trip_load_log] --> ph
  l3[bronze.weather_fetch_log] --> ph
```

`silver.weather_hour` feeds no model yet. Not built: `silver.station_flow_hour`, `gold.today_vs_usual` (P2), `gold.top_routes`, `gold.rain_effect`, `gold.usage_monthly` (P1).

## 4. Bronze — as received

Bronze tables are read from the raw files of all three sources, which are kept as received ([ARCHITECTURE.md §6.1](ARCHITECTURE.md#61-raw-data-retention--all-three-sources)). `bronze.gbfs_station_status` is an incremental table: a file already loaded (by `_source_file`) is never loaded again, and after the first build only the last two `dt=` partitions are scanned. The other bronze tables are views over their files. Trip and weather models are enabled once their files have landed (D23). The three log tables read their `.jsonl` with `ignore_errors`, so a line cut by a crash is skipped.

| Table | One row = | Key | Source |
|---|---|---|---|
| `bronze.gbfs_station_status` | one station inside one `station_status` file | `_source_file`, `station_id` | `data/raw/gbfs/station_status/` |
| `bronze.gbfs_station_information` | one station inside one `station_information` file | `_source_file`, `station_id` | `data/raw/gbfs/station_information/` |
| `bronze.gbfs_system_regions` | one region inside one `system_regions` file | `_source_file`, `region_id` | `data/raw/gbfs/system_regions/` |
| `bronze.trips` | one line of a monthly CSV, all columns as text | `_source_file`, `ride_id` | `data/raw/trips/parquet/` (lossless copy of the zip in `trips/zip/`) |
| `bronze.trip_load_log` | one month and GCS generation loaded: checksums, CSV and Parquet row counts | `month`, `generation` | `data/raw/trips/_manifest.jsonl` |
| `bronze.weather_hourly` | one hour inside one API response (every response kept, provisional ones included) | `_source_file`, `time` | `data/raw/weather/` |
| `bronze.weather_fetch_log` | one request to Open-Meteo, errors included | `fetched_at_utc`, `api` | `data/raw/weather/_manifest.jsonl` |
| `bronze.fetch_log` | one fetch attempt by the collector | `fetched_at_utc`, `feed` | `data/raw/gbfs/_fetch_log.jsonl` |

## 5. Silver staging — typed and renamed, no business logic (views)

| View | What it does |
|---|---|
| `silver.stg_station_status` | Casts types; adds `snapshot_at_utc` (the file's `last_updated`) and `last_reported_utc`. |
| `silver.stg_station_information` | Keeps only the stations of the **newest** `station_information` file: a station removed from the feed leaves `dim_station`, the board and the lost-trip tables. |
| `silver.stg_trips` | Parses timestamps (NY local → UTC); trims names; keeps IDs as text; computes `duration_min` and the reject checks from the UTC times (correct across DST); flags invalid rows in `reject_reason`. |
| `silver.stg_weather_hourly` | Typed hourly rows from every response, labelled `archive` or `forecast`, with the fetch time. |

## 6. Silver core — cleaned and linked

### `silver.dim_station` — one live station in New York

Only the stations of the newest `station_information` file, every region (`is_nyc` marks the scope).

| Column | Meaning |
|---|---|
| `station_id` **PK** | Live ID (text, D1) |
| `short_name` | The ID used in trip files |
| `name`, `lat`, `lon`, `capacity` | From the newest `station_information` file (D15) |
| `region_id`, `region_name`, `is_nyc` | `region_name` from `system_regions`; `is_nyc` follows the rule in D6. Gold keeps `is_nyc` stations only |
| `first_seen_utc`, `last_seen_utc` | When our collector first and last saw it |

### `silver.station_id_map` — one station ID seen in the trip files
| Column | Meaning |
|---|---|
| `trip_station_id` **PK** | ID as written in the CSVs |
| `trip_station_name` | Most frequent name for this ID |
| `trip_lat`, `trip_lon` | Median coordinates of its trips |
| `station_id` FK → `silver.dim_station` | Matched live station, null if unmatched |
| `match_method` | `short_name`, `name`, `nearest` or `unmatched` (D2) |
| `match_distance_m` | Distance to the matched live station |
| `n_trips`, `first_trip_ny`, `last_trip_ny` | How much it's used, and when |

Tests: `trip_station_id` unique and not null; `match_method` accepted values; `match_distance_m` ≤ `link_max_distance_m` (150, a warning only). On `silver.trip`: at least `min_trip_link_coverage` (97%) of trips start at a linked station (`assert_trip_start_link_coverage`).

### `silver.trip` — one valid trip
| Column | Meaning |
|---|---|
| `ride_id` **PK** | From the CSV |
| `rideable_type` | `classic_bike` or `electric_bike` |
| `member_casual` | `member` or `casual` |
| `started_at_utc`, `started_at_ny`, `ended_at_utc`, `ended_at_ny` | D3 |
| `start_hour_utc` | Truncated to the hour; the weather key (not joined yet) |
| `duration_min` | From the UTC times, rounded to 0.01 |
| `start_station_id`, `end_station_id` FK → `silver.dim_station` | Through the bridge; null when the trip didn't start or end at a linked station |
| `start_trip_station_id`, `end_trip_station_id` | The IDs as written in the CSVs |
| `is_round_trip` | Start = end station |
| `month` | Loaded trip month (`YYYYMM`) |

Rows that fail validation go to **`silver.trip_rejects`** (the `stg_trips` columns + `reject_reason`) instead of being silently dropped. Reasons, as written in the column:

- `unparseable timestamp`
- `ended before started`
- `duration over 24 hours`
- `missing ride_id`
- `duplicate ride_id` (the first row by file stays in `silver.trip`; the extra copies land here)

April 2026 had 766 trips over 24 hours and 0 duplicates.

### `silver.station_snapshot` — one station observed in one feed snapshot
| Column | Meaning |
|---|---|
| `station_id` FK, `snapshot_at_utc` | **PK** together |
| `last_reported_utc`, `report_age_s` | The station's own report time (null before 2020, D18) and its age in seconds at the snapshot |
| `bikes_available`, `ebikes_available`, `classic_available` | `classic` = bikes − e-bikes |
| `docks_available`, `bikes_disabled`, `docks_disabled` | |
| `is_installed`, `is_renting`, `is_returning` | |
| `rental_state` | `UNKNOWN`, `INACTIVE`, `RENTALS_DISABLED`, `EMPTY` or `AVAILABLE`, first match wins (D4, D5) |
| `return_state` | `UNKNOWN`, `INACTIVE`, `RETURNS_DISABLED`, `FULL` or `AVAILABLE` |
| `is_report_fresh` | `last_reported` within `max_station_report_age_seconds` (300 s) of the snapshot and not before 2020 (D5, D18) |

Not filtered to NYC: every station of the feed. Volume: about 2,500 stations × 1,440 snapshots a day ≈ 3.6M rows a day. Rebuilt every cycle from the live window: the `live_window_hours` (24) before the calculation time.

### `silver.station_flow_hour` — one station during one hour (live data only; P2, not built)
| Column | Meaning |
|---|---|
| `station_id` FK, `hour_utc` | **PK** together |
| `est_departures` | Sum of drops in `bikes_available` between snapshots (D7) |
| `est_arrivals` | Sum of rises |
| `rebalancing_moves` | Changes of ≥ 5 bikes in one step, excluded from the two above |
| `minutes_observed` | Coverage of the hour, to spot partial hours |

### `silver.station_hour` — one station during one historical hour
| Column | Meaning |
|---|---|
| `station_id` FK, `hour_utc` | **PK** together |
| `departures`, `arrivals` | Trips starting / ending at the station in that hour; **0 when none**, for every hour of each loaded month in which the station had at least one trip (no zeros before a station existed) |
| `month` | Loaded trip month (`YYYYMM`) the hour belongs to |
| `date_ny`, `hour_of_day_ny`, `day_of_week_ny` | Local calendar context |
| `weather_hour_utc` | The weather key for that hour (= `hour_utc`); not joined yet (P1) |

Zero-trip hours are written explicitly, so averages in `gold.demand_profile` aren't inflated by counting only busy hours.

### `silver.weather_hour` — one hour in New York
| Column | Meaning |
|---|---|
| `hour_utc` **PK** | |
| `hour_ny`, `date_ny`, `hour_of_day_ny`, `day_of_week_ny` | |
| `temperature_c`, `precipitation_mm`, `rain_mm`, `snowfall_cm`, `wind_speed_kmh`, `weather_code` | From Open-Meteo, Central Park point (D12) |
| `is_wet` | `precipitation_mm ≥ wet_hour_threshold_mm` (0.1 mm, D10) |
| `source`, `fetched_at_utc` | Before the current UTC hour, the latest `archive` fetch; from the current hour on, the latest `forecast` (D16) |

Tests: `hour_utc` unique and not null. Built, but no gold model uses it yet (weather groups and rain effect are P1); only FRESH-weather in `gold.pipeline_health` uses weather, from `bronze.weather_fetch_log`.

## 7. Gold — business calculations and dashboard tables

### `gold.station_interval` — one continuous period a NYC station spent in one rental or return state
| Column | Meaning |
|---|---|
| `station_id` FK, `condition`, `period_start_utc` | **PK** together; `condition` is `rental` or `return` |
| `state` | The rental or return state values above |
| `period_end_utc` | Null while the period is ongoing |
| `duration_min`, `is_ongoing` | |
| `start_unknown` | True if the station was already in this state at our first snapshot, or the period starts after a gap longer than `max_hold_seconds`, so the duration is a minimum ("observed since …") |
| `n_snapshots`, `first_obs_utc`, `last_obs_utc` | The snapshots that observed the period |

Built with "gaps and islands" over the snapshots of NYC stations, rebuilt every cycle over the live window (24 h, D17). Changes are timed with `last_reported`; each observation is held for at most `max_hold_seconds` (120 s, 2 polls), and evidence older than the freshness limits becomes `UNKNOWN` (D5).

### Dashboard tables (published)

Published tables are listed with their exact columns in [ARCHITECTURE.md §7 (I4)](ARCHITECTURE.md#i4--gold--dashboard-publication).

| Table | Priority | One row = | KPIs |
|---|---|---|---|
| `gold.live_board` | P0 | one monitored NYC station at one publication: rental and return states, observed durations, bikes, docks, expected departures per hour now, action label | LB-01–03, LT-02 |
| `gold.demand_profile` | P0 | one station × day of week × hour of day: average departures and arrivals per hour, sample hours, `is_usable` (≥ `baseline_min_sample_hours`, 4), baseline version (cold months, D8). Wet/dry weather groups are not used yet (cut list item 3) | used by LT-01/02; DP-01 |
| `gold.lost_trips_segment` | P0 | one piece of an empty rental period today, cut at each New York hour: empty seconds, that hour's expected rate, `is_scored`, estimate | LT-01 detail ("interval-by-interval loss calculation") |
| `gold.lost_trips_station_day` | P0 | one NYC station on today's New York date: estimated unmet departures within the observed window (from max(midnight, collection start) to now), with scored, unscored, unknown, covered and expected seconds and an `estimate_status` | LT-01, DQ-02 |
| `gold.pipeline_health` | P0 | one quality or freshness measure at one publication: numerator, denominator, value | DQ-01–04, LT-01, FRESH-gbfs, FRESH-collector, COLLECTION-start, FRESH-weather, FRESH-trips |
| `gold.top_routes` | P1, not built | one start station → end station pair: trips and average duration | DP-02 |
| `gold.rain_effect` | P1, not built | one weekday type × hour of day × wet/dry: average system trips per hour | DP-03 |
| `gold.usage_monthly` | P1, not built | one month: trips, trips per day, e-bike share, member share, average duration | UT-01 |
| `gold.today_vs_usual` | P2, not built | one hour of today: estimated departures against the usual for that weekday and hour | Mission 4b |

Formulas for every KPI are in [PRODUCT.md](PRODUCT.md) (§3 and §9 for P0, §14 for P1/P2).
