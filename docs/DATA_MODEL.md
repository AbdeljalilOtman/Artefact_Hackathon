# Data model

Status: **M0 draft**. Decisions referenced as D1–D16 are in [ARCHITECTURE.md](ARCHITECTURE.md#7-decision-log).

## 1. Conventions

| Rule | Example |
|---|---|
| Layers are DuckDB schemas: `raw` → `staging` → `core` → `marts`. | `core.fct_trip` |
| `dim_` = a thing, `fct_` = an event or measurement, `bridge_` = a mapping, `mart_` = an answer to a mission. | `dim_station`, `fct_station_snapshot` |
| Times are stored twice: `*_utc` (for joins) and `*_ny` (for display and "hour of day"). | `started_at_utc`, `started_at_ny` |
| IDs are always text, never numbers. | `'7293.10'`, `'1862788202397235246'` |
| Every raw row keeps where it came from. | `_source_file`, `_loaded_at` |
| Each table has a primary key that is tested as unique and not null. | |

## 2. How the three sources connect

```mermaid
flowchart LR
  T[fct_trip] -- "start/end trip station ID<br/>via bridge_trip_station (D2)" --> S[dim_station]
  SN[fct_station_snapshot] -- "station_id (same ID, D1)" --> S
  T -- "start hour, UTC (D3)" --> W[dim_weather_hour]
  SN -- "snapshot hour, UTC (D3)" --> W
```

- **Stations** link the trips and the live feed. The live `station_id` is the key. Trip files use a different ID, which equals the live `short_name` for 98% of stations. `bridge_trip_station` maps each trip ID to one live station.
- **Time** links everything to the weather. Every fact carries an hour in UTC, and `dim_weather_hour` has exactly one row per UTC hour.

## 3. Lineage

```mermaid
flowchart LR
  r1[raw.gbfs_station_status] --> s1[stg_station_status] --> f1[fct_station_snapshot] --> f2[fct_station_state_period]
  r2[raw.gbfs_station_information] --> s2[stg_station_information] --> d1[dim_station]
  r3[raw.gbfs_system_regions] --> d1
  r4[raw.trips] --> s4[stg_trips] --> b1[bridge_trip_station]
  d1 --> b1
  s4 --> f3[fct_trip]
  b1 --> f3
  s4 --> q1[dq_trip_rejects]
  r5[raw.weather_hourly] --> s5[stg_weather_hourly] --> d2[dim_weather_hour]
  f1 --> f4[fct_station_flow_hourly]
  f2 --> m1[mart_live_board]
  f3 --> m2[mart_station_demand]
  f3 --> m3[mart_top_routes]
  f3 --> m4[mart_rain_effect]
  d2 --> m4
  f2 --> m5[mart_lost_trips_today]
  m2 --> m5
  f3 --> m6[mart_usage_monthly]
  f4 --> m7[mart_today_vs_usual]
  m2 --> m7
```

## 4. Raw layer — as received

Loaded incrementally: a file already loaded (by `_source_file`) is never loaded again.

| Table | One row = | Key | Source |
|---|---|---|---|
| `raw.gbfs_station_status` | one station inside one `station_status` file | `_source_file`, `station_id` | `data/raw/gbfs/station_status/` |
| `raw.gbfs_station_information` | one station inside one `station_information` file | `_source_file`, `station_id` | `data/raw/gbfs/station_information/` |
| `raw.gbfs_system_regions` | one region inside one `system_regions` file | `_source_file`, `region_id` | `data/raw/gbfs/system_regions/` |
| `raw.trips` | one line of a monthly CSV, all columns as text | `_source_file`, `ride_id` | `data/raw/trips/parquet/` |
| `raw.weather_hourly` | one hour inside one API response | `_source_file`, `time` | `data/raw/weather/` |
| `raw.fetch_log` | one fetch attempt by the collector | `fetched_at`, `feed` | `data/raw/gbfs/_fetch_log.jsonl` |

## 5. Staging — typed and renamed, no business logic (views)

| View | What it does |
|---|---|
| `stg_station_status` | Casts types; adds `snapshot_at_utc` (the file's `last_updated`) and `last_reported_utc`. |
| `stg_station_information` | Keeps the latest version of each station. |
| `stg_trips` | Parses timestamps (NY local → UTC); trims names; keeps IDs as text; computes `duration_min`; flags invalid rows. |
| `stg_weather_hourly` | One row per UTC hour: archive wins over forecast, and the newest fetch wins among forecasts (D16). |

## 6. Core

### `dim_station` — one live station in New York
| Column | Meaning |
|---|---|
| `station_id` **PK** | Live ID (text, D1) |
| `short_name` | The ID used in trip files |
| `name`, `lat`, `lon`, `capacity` | From the latest `station_information` (D15) |
| `region_name`, `is_nyc` | From `system_regions` (D6); marts keep `is_nyc` only |
| `first_seen_utc`, `last_seen_utc` | When our collector first and last saw it |

### `bridge_trip_station` — one station ID seen in the trip files
| Column | Meaning |
|---|---|
| `trip_station_id` **PK** | ID as written in the CSVs |
| `trip_station_name` | Most frequent name for this ID |
| `trip_lat`, `trip_lon` | Median coordinates of its trips |
| `station_id` FK → `dim_station` | Matched live station, null if unmatched |
| `match_method` | `short_name`, `name`, `nearest` or `unmatched` (D2) |
| `match_distance_m` | Distance to the matched live station |
| `n_trips`, `first_trip_ny`, `last_trip_ny` | How much it's used, and when |

Tests: unique `trip_station_id`; at least 97% of trips have a matched `station_id`; `match_distance_m` ≤ 150.

### `fct_trip` — one valid trip
| Column | Meaning |
|---|---|
| `ride_id` **PK** | From the CSV |
| `rideable_type` | `classic_bike` or `electric_bike` |
| `member_casual` | `member` or `casual` |
| `started_at_utc`, `started_at_ny`, `ended_at_utc`, `ended_at_ny` | D3 |
| `start_hour_utc` FK → `dim_weather_hour` | Truncated to the hour |
| `duration_min` | |
| `start_station_id`, `end_station_id` FK → `dim_station` | Through the bridge; null when the trip didn't start or end at a station |
| `is_round_trip` | Start = end station |

Rows that fail validation go to **`dq_trip_rejects`** (same columns + `reject_reason`) instead of being silently dropped. Reasons:

- duplicate `ride_id`
- unparseable timestamp
- `ended_at` before `started_at`
- duration over 24 hours

April 2026 had 766 trips over 24 hours and 0 duplicates.

### `fct_station_snapshot` — one station observed in one feed snapshot
| Column | Meaning |
|---|---|
| `station_id` FK, `snapshot_at_utc` | **PK** together |
| `last_reported_utc`, `report_age_min` | How old the station's own report is |
| `bikes_available`, `ebikes_available`, `classic_available` | `classic` = bikes − e-bikes |
| `docks_available`, `bikes_disabled`, `docks_disabled` | |
| `is_installed`, `is_renting`, `is_returning` | |
| `state` | `out_of_service`, `unknown`, `empty`, `full` or `ok`, in that priority (D4, D5) |

Volume: about 2,400 NYC stations × 1,440 snapshots a day ≈ 3.5M rows a day.

### `fct_station_state_period` — one continuous period a station spent in one state
| Column | Meaning |
|---|---|
| `station_id` FK, `period_start_utc` | **PK** together |
| `state` | Same values as above |
| `period_end_utc` | Null while the period is ongoing |
| `duration_min`, `is_ongoing` | |
| `started_before_collection` | True if the station was already in this state at our first snapshot, so the duration is a minimum |

Built with "gaps and islands" over the snapshots. A collection gap of more than 5 minutes ends the period and opens an `unknown` one (D5).

### `fct_station_flow_hourly` — one station during one hour (live data only)
| Column | Meaning |
|---|---|
| `station_id` FK, `hour_utc` | **PK** together |
| `est_departures` | Sum of drops in `bikes_available` between snapshots (D7) |
| `est_arrivals` | Sum of rises |
| `rebalancing_moves` | Changes of ≥ 5 bikes in one step, excluded from the two above |
| `minutes_observed` | Coverage of the hour, to spot partial hours |

### `dim_weather_hour` — one hour in New York
| Column | Meaning |
|---|---|
| `hour_utc` **PK** | |
| `hour_ny`, `date_ny`, `hour_of_day_ny`, `day_of_week_ny` | |
| `temperature_c`, `precipitation_mm`, `rain_mm`, `snowfall_cm`, `wind_speed_kmh`, `weather_code` | From Open-Meteo, Central Park point (D12) |
| `rain_bucket` | `dry` (0 mm), `light` (< 1 mm), `rain` (≥ 1 mm) |
| `source` | `archive` or `forecast` |

Tests: no missing hour between Jan 1 and now + 24 h.

## 7. Marts — one per mission question

| Mart | One row = | Mission |
|---|---|---|
| `mart_live_board` | one NYC station right now: state, minutes in that state, bikes, docks, capacity | 1 |
| `mart_station_demand` | one station × day of week × hour of day: average departures per hour | 2 (and the rate used in 3) |
| `mart_top_routes` | one start station → end station pair: trips and average duration | 2 |
| `mart_rain_effect` | one weekday type × hour of day × rain bucket: average system trips per hour | 2 |
| `mart_lost_trips_today` | one empty period today: minutes empty × expected rate = lost trips | 3 |
| `mart_usage_monthly` | one month: trips, e-bike share, member share, average duration | 4 |
| `mart_today_vs_usual` | one hour of today: estimated departures against the usual for that weekday and hour | 4 |
| `mart_source_freshness` | one source: last data time, age, status (ok / late / missing) | monitoring |

The exact formulas are in [MISSIONS.md](MISSIONS.md).
