# Architecture

**Status: v1, frozen for implementation (Dec 5).** Change it through a pull request that updates the decision log.
What we deliver is in [PRODUCT.md](PRODUCT.md); the tables are in [DATA_MODEL.md](DATA_MODEL.md); who builds what and when is in [PLAN.md](PLAN.md).

## 1. Principles

1. **Land raw first (bronze), transform later.** **All three sources** — the live feed, the trip bucket and the weather API — are written to disk exactly as received, before any processing, and the platform never modifies or deletes them (section 6.1). If a transform is wrong, we fix it and rebuild from the raw files.
2. **Every step can run twice.** Loads skip or overwrite what they already did. Rerunning never duplicates rows.
3. **Ingestion and transformation are separate services.** The collector and the loaders land raw files; only the scheduler writes to DuckDB, and it never calls a source (D22). The dashboard reads published Parquet files.
4. **Failures are visible, not silent.** Every fetch is logged. Gaps in collection appear as `UNKNOWN`, never as "empty".
5. **Few moving parts.** Each component can be explained in one sentence.

## 2. Overview

```mermaid
flowchart LR
  subgraph Sources
    GBFS[GBFS live feed<br/>every 60 s]
    GCS[GCS bucket<br/>10 monthly zips]
    OM[Open-Meteo<br/>archive + forecast]
  end
  COL[collector<br/>always on]
  LOAD[loaders<br/>start-up, hourly, daily]
  SCH[scheduler<br/>dbt build → publish]
  RAW[(data/raw<br/>bronze files as received)]
  WH[(warehouse.duckdb<br/>bronze → silver → gold)]
  PUB[(data/published<br/>gold Parquet + current.json)]
  DASH[Streamlit dashboard]

  GBFS --> COL --> RAW
  GCS --> LOAD
  OM --> LOAD
  LOAD --> RAW
  RAW --> SCH --> WH
  SCH --> PUB --> DASH
```

## 3. Components

| Component | Folder | Responsibility (one sentence) | Runs | Writes | On failure |
|---|---|---|---|---|---|
| **collector** | `collector/` | Fetch the live GBFS feeds at their `ttl` and save every new snapshot untouched. | Always on, Docker `restart: unless-stopped` | `data/raw/gbfs/`, fetch log ([I1](#i1--collector--bronze-gbfs-files)) | Logs the error, retries after a fixed 15 s (no backoff), keeps looping. Never touches DuckDB. |
| **trip loader** | `loaders/` | Copy each selected month from the bucket once, keep the original zip untouched, and add an all-text Parquet copy for querying. | `loaders` service: at start-up, then daily | `data/raw/trips/` ([I2](#i2--trip-loader--bronze-trip-files)) | A failed month is retried next time; loaded months are skipped. |
| **weather loader** | `loaders/` | Save every archive and forecast response as received, covering Jan 1 to now + 48 h. | `loaders` service: at start-up, then every hour (full archive daily) | `data/raw/weather/` ([I3](#i3--weather-loader--bronze-weather-files)) | Keeps the last good files; health panel shows the delay. |
| **dbt project** | `dbt/` | Turn bronze into tested silver and gold tables. | Called by the scheduler | `warehouse.duckdb` | A failed test fails the build, so its tables are never published. |
| **scheduler** | `scheduler/` | Run `dbt build` over what has landed in `data/raw`, then publish gold, on a fixed cadence. It calls no source. | Always on; one run at a time (lock file `data/.scheduler.lock`) | `data/published/` ([I4](#i4--gold--dashboard-publication)) | A failed step is logged and retried next tick; the last publication stays live. |
| **dashboard** | `dashboard/` | Show each KPI and the trust panel to the operations team. | Always on | nothing | Shows the last complete publication with its true age. |

## 4. Cadence

| What | How often | Why |
|---|---|---|
| `station_status` | every 60 s | Its `ttl` is 60 s; polling faster gives nothing new. |
| `station_information`, `system_regions` | every hour, and at start-up | Changes rarely. |
| Live cycle: load new GBFS files, rebuild the live tables from scratch over the **live window** (24 h; the lost-trip tables cover today's New York date), publish | every 60 s (`TRANSFORM_INTERVAL_SECONDS`) | Rebuilding from scratch makes reruns and late snapshots correct by construction (D17). |
| Weather | every hour | Recent hours from the forecast API, older ones from the archive (D16). |
| Trip months | at start-up, then daily | The bucket changes at most once a month. |
| History tables (dbt tag `history`: `silver.station_id_map`, `trip`, `trip_rejects`, `station_hour`, `gold.demand_profile`) | when the trip manifest or the dbt `.sql`/`.yml` code changes (D24) | About a minute (≈50–80 s) over 11M trips; their inputs change rarely. A normal cycle takes 6–9 s. |

## 5. Repository layout

```
collector/         GBFS poller (service)                         owner: A — Ingestion
loaders/           trip + weather loaders (service `loaders`)    owner: A — Ingestion
scheduler/         loop: dbt build → publish                     owner: A — Ingestion
dbt/               dbt project (DuckDB)                          owner: B — Modeling
  models/bronze/           sources over data/raw/
  models/silver/staging/   stg_ views: typing only
  models/silver/core/      clean, linked tables
  models/gold/             business tables + published tables
dashboard/         Streamlit app                                 owner: C — Product
common/            shared settings (settings.py reads .env), raw-file helpers (rawio.py), display (display.py)    all
scripts/           helpers (check_sources.py, status.py for `make status`)
tests/             pytest for Python code; dbt tests live in dbt/
docs/              this documentation
data/              git-ignored: raw files, warehouse, publications, .scheduler.lock, .history_state.json
secrets/           git-ignored: gcs-key.json
.github/           CI workflow (ci.yml)
.streamlit/        dashboard theme (config.toml)
Makefile, docker-compose.yml, Dockerfile, .dockerignore, pyproject.toml, uv.lock, .env.example
```

## 6. Storage layout

```
data/
├── raw/                                                   (bronze files)
│   ├── gbfs/<feed>/dt=YYYY-MM-DD/<last_updated>.json.gz   one file per new snapshot, bytes as received
│   ├── gbfs/_fetch_log.jsonl                              one line per fetch attempt
│   ├── trips/zip/YYYYMM/<generation>.zip                  bucket object byte for byte, one file per GCS generation
│   ├── trips/parquet/month=YYYYMM/part-0.parquet          lossless all-text copy of the latest generation (one file), for querying
│   ├── trips/_manifest.jsonl                              one line per loaded month and generation
│   ├── weather/<api>/dt=YYYY-MM-DD/<YYYYMMDDTHHMMSSffffff>Z.json.gz   every API response body as received, gzip
│   └── weather/_manifest.jsonl                            one line per request (URL, parameters, status, checksum)
├── warehouse.duckdb                                       written by the scheduler only
├── .scheduler.lock                                        one scheduler at a time (service and `--once`)
├── .history_state.json                                    hash of the trip manifest + dbt code at the last history rebuild (D24)
└── published/
    ├── <run_id>/<table>.parquet + run_metadata.json       one complete publication (last 10 kept)
    └── current.json                                       written last; points to the latest complete run
```

Sizes: about 1,440 GBFS files a day; trip zips 6.6 GB for all 10 months (1.5 GB for the 4 default months); Parquet is about 6× smaller than the CSVs (June: 168 MB); weather responses are well under 1 MB each.

### 6.1 Raw data retention — all three sources

Raw files are the platform's record of what each source sent. They are the input to every rebuild: deleting `warehouse.duckdb` and rebuilding from `data/raw/` gives the same tables.

| Source | Kept exactly as received | Derived copy (may be rebuilt) | Metadata kept | Integrity check | Ever rewritten or deleted? |
|---|---|---|---|---|---|
| **GBFS live feed** | Every new snapshot body of `station_status`, `station_information`, `system_regions`, and the `gbfs` index | — | Fetch log, one line per attempt, errors included (I1) | `sha256` in the fetch log | **Never.** Re-fetching the same `last_updated` writes nothing: the file exists, and the fetch is logged `unchanged` (D14). |
| **GCS trip history** | Each month's zip, byte for byte, one file per GCS `generation` | All-text Parquet of the latest generation, for querying | Trip manifest: object, generation, crc32c, size, CSV parts, CSV rows, Parquet rows (I2) | `crc32c` compared with the bucket after download; CSV rows = Parquet rows, or the load fails | **Never.** A republished month is stored next to the old zip, not over it. |
| **Open-Meteo weather** | Every archive and forecast response body, including provisional values later superseded | — | Weather manifest: fetch time, API, full URL with parameters, HTTP status, checksum (I3) | `sha256` in the manifest | **Never.** Each fetch is a new file; silver picks which value counts for each hour (D16). |

The only files the platform deletes are temporary or derived: the unzipped CSVs after conversion, a corrupt zip download or a failed Parquet `*.tmp`, the `.<run_id>.tmp` folder of a failed publication, and publications older than the last 10. A `*.tmp` file left by a crash is not cleaned up: the next attempt overwrites it.

## 7. Interfaces between components

These contracts let the three owners work in parallel from T+0. Change one only together with its consumer.

### I1 — collector → bronze GBFS files
- **File:** `data/raw/gbfs/<feed>/dt=<UTC date of last_updated>/<last_updated>.json.gz`, the response body **byte for byte**, gzip-compressed. Written to a temporary name, then renamed, so readers never see half a file.
- **Feeds:** `station_status`, `station_information`, `system_regions` (+ `gbfs` index at start-up).
- **Fetch log:** `data/raw/gbfs/_fetch_log.jsonl`, one JSON line per attempt:

```json
{"fetched_at_utc": "2026-12-08T14:03:01Z", "feed": "station_status", "url": "https://…",
 "http_status": 200, "outcome": "new | unchanged | error", "last_updated": 1796387803,
 "ttl": 60, "version": "2.3", "bytes": 512331, "sha256": "…", "file": "station_status/dt=…/1796387803.json.gz",
 "error": null}
```

### I2 — trip loader → bronze trip files
- **Inputs:** `GCS_BUCKET`, `TRIP_MONTHS` (D20).
- **Original:** the zip is saved byte for byte as `trips/zip/YYYYMM/<generation>.zip`, and its `crc32c` is compared with the bucket's after download. A mismatch fails the load; only the corrupt temporary download is deleted.
- **Parquet copy:** **every `.csv` inside the zip, whatever its name** (April uses `…-part1.csv`, June `…_1.csv`), converted to one Parquet file, `trips/parquet/month=YYYYMM/part-0.parquet`, **with every column as text** (no type inference: `7293.10` must stay `7293.10`), plus a `_source_file` column. Unzip to a temporary folder, convert with one DuckDB `COPY … TO … (FORMAT parquet)`, check that the Parquet has as many rows as the CSVs, then delete the CSVs. A row mismatch fails the load loudly.
- **Manifest:** `data/raw/trips/_manifest.jsonl`, one line per month and generation loaded: `month`, `object`, `generation`, `crc32c`, `size`, `zip_file`, `parts`, `csv_rows`, `parquet_rows`, `loaded_at_utc`. A month is skipped when the same `generation` is already in the manifest (D11). Don't rely on `md5`: it is empty for some objects (June).

### I3 — weather loader → bronze weather files
- **Point:** Central Park, 40.7829, −73.9654 (D12). **Time zone requested:** GMT (D3).
- **Variables:** `temperature_2m, precipitation, rain, snowfall, wind_speed_10m, weather_code`.
- **Calls:** the full archive range, 2026-01-01 to **today at most** (a later `end_date` is rejected with an error; on HTTP 400 the request is retried once with `end_date` one day earlier), at start-up and then daily; every hour, the archive's last 7 days (its recent values are provisional, D16) and the forecast with `past_days=7&forecast_days=2`.
- **Files:** `data/raw/weather/<api>/dt=<UTC date>/<YYYYMMDDTHHMMSSffffff>Z.json.gz` (`<api>` = `archive` or `forecast`, name = fetch time in UTC), the response body **byte for byte** (never parsed and re-serialized), gzip-compressed, written to a temporary name then renamed. Each fetch is a new file.
- **Manifest:** `data/raw/weather/_manifest.jsonl`, one JSON line per request, errors included: `fetched_at_utc`, `api` (`archive` or `forecast`), `url` with every parameter, `http_status`, `bytes`, `sha256`, `file`, `error`.

### I4 — gold → dashboard publication
After each successful build, the scheduler writes `data/published/<run_id>/` (one Parquet file per table below + `run_metadata.json`), checks it, then replaces `data/published/current.json`:

```json
{"run_id": "20261208T140301Z", "published_at_utc": "2026-12-08T14:03:09Z",
 "tables": ["live_board", "pipeline_health", "lost_trips_station_day", "lost_trips_segment",
            "station_interval", "demand_profile"]}
```

`demand_profile` is published only once trips have landed. The check before `current.json` is rewritten: `live_board` exists and is not empty. A publication that fails half-way removes its `.<run_id>.tmp` folder.

`run_metadata.json` keys: `run_id`, `calculated_at_utc`, `tables`, `rows`, `latest_snapshot_utc`, `collection_start_utc`, `trip_months_loaded`, `trip_months_requested`, `sources`, `baseline_version`, `config`. `config` holds `business_timezone`, `transform_interval_seconds` and the dbt vars the dashboard and `make status` use as limits: `max_station_report_age_seconds`, `max_feed_age_seconds`, `max_collection_age_seconds`, `max_weather_age_seconds`, `min_trip_link_coverage`.

**P0 published tables and columns** (the dashboard is built against these from T+0, on sample data):

| Table | Columns |
|---|---|
| `live_board` | `station_id, name, lat, lon, capacity, bikes_available, ebikes_available, docks_available, bikes_disabled, docks_disabled, rental_state, return_state, empty_since_utc, full_since_utc, empty_minutes, full_minutes, start_unknown, expected_departures_per_hour, baseline_available, baseline_sample_hours, estimated_lost_trips_today, lost_trips_estimate_status, action_label, last_reported_utc, report_age_s, snapshot_at_utc, run_id` |
| `lost_trips_station_day` | `station_id, name, date_ny, estimated_unmet_departures, scored_empty_seconds, unscored_empty_seconds, unknown_seconds, covered_seconds, expected_seconds, estimate_status, baseline_version, run_id`; `estimate_status` is `complete`, `partial`, `unavailable` or `no empty time observed` |
| `lost_trips_segment` | `station_id, date_ny, period_start_utc, piece_start_utc, piece_end_utc, empty_seconds, day_of_week_ny, hour_of_day_ny, start_unknown, expected_departures_per_hour, is_scored, estimated_unmet_departures, baseline_sample_hours, run_id`: the hour-by-hour calculation shown for a selected station |
| `station_interval` | `station_id, condition, period_start_utc, state, period_end_utc, duration_min, is_ongoing, start_unknown, n_snapshots, first_obs_utc, last_obs_utc`: the selected station's timeline |
| `demand_profile` | `station_id, day_of_week_ny, hour_of_day_ny, avg_departures_per_hour, avg_arrivals_per_hour, sample_hours, total_departures, is_usable, baseline_version` |
| `pipeline_health` | `measure_id, label, numerator, denominator, value, source_time_utc, run_id`, with `measure_id` among `DQ-01`…`DQ-04`, `LT-01`, `FRESH-gbfs`, `FRESH-collector`, `FRESH-weather`, `FRESH-trips` and `COLLECTION-start` |

P1 tables (`top_routes`, `rain_effect`, `usage_monthly`) are not built yet (M7b not started); once built they join the same publication, with columns per [DATA_MODEL.md](DATA_MODEL.md).

## 8. Configuration (`.env`)

| Variable | Default | Used by |
|---|---|---|
| `GOOGLE_APPLICATION_CREDENTIALS` | `secrets/gcs-key.json` in `.env.example`; Compose sets `/app/secrets/gcs-key.json` in `loaders` only | trip loader (`loaders` service) |
| `GCS_BUCKET` | `dbtaquila-bikeshare-history` | trip loader |
| `TRIP_MONTHS` | `202601,202602,202603,202610` (D20) | trip loader |
| `GBFS_INDEX_URL` | `https://gbfs.citibikenyc.com/gbfs/2.3/gbfs.json` | collector |
| `DATA_DIR` | `data` | all |
| `BUSINESS_TIMEZONE` | `America/New_York` | scheduler (passed to dbt as the var `business_timezone`), dashboard and `make status` (display) |
| `TRANSFORM_INTERVAL_SECONDS` | `60` | scheduler |
| `DBT_PROJECT_DIR`, `DBT_PROFILES_DIR` | `dbt` | dbt, run from the repo root |
| `DUCKDB_MEMORY_LIMIT` | `3GB` | dbt (DuckDB spills to disk beyond it; the history rebuild peaks near 3 GB) |

Business thresholds are dbt vars in `dbt/dbt_project.yml` (`max_station_report_age_seconds`, `max_hold_seconds`, `baseline_min_sample_hours`, …), not `.env` variables; values and reasons are in [PRODUCT.md §10](PRODUCT.md#10-proposed-configuration). The limits listed under I4 `config` are copied into every `run_metadata.json`.

## 9. Running anywhere

- `docker compose up --build` starts four services from **one image** (`Dockerfile`, dependencies installed exactly from `uv.lock`): `collector` and `loaders` land raw data, `scheduler` transforms and publishes, `dashboard` shows it. The only manual step is placing the key in `secrets/gcs-key.json`; it is mounted read-only into `loaders` only, and `.dockerignore` keeps it, `.env` and `data/` out of the image.
- Start-up order needs no coordination: the scheduler waits for the first GBFS files, and each build includes trips and weather as soon as their files have landed (D23). First publication: about 1 minute after start; the 4 default trip months download and convert in about 6 minutes, then the next cycle rebuilds the history (about a minute).
- All data lives in the Docker volume `bikeops-data` (mounted at `/app/data`; read-only for the dashboard). A named volume avoids file-permission problems on any OS. Inspect it with `docker compose exec collector ls data/raw`; reset it with `docker compose down -v`.
- Outside Docker (development and tests), the same code runs with `uv run`, using `./data`.
- Default `TRIP_MONTHS` downloads 1.5 GB: about 6 minutes in Docker, download and conversion included. All 10 months: 6.6 GB (at least 11 minutes at the 10.5 MB/s measured in M2).
- Without the key, the platform still runs: live board, weather and health work; history-based KPIs show "estimate unavailable".

## 10. Security

- The key is read-only and lives in `secrets/`, which git ignores. It is mounted into the `loaders` container only.
- The dashboard reads published gold tables only, never bronze files or credentials.

## 11. Verified source facts

Checked on Dec 5, 2026; re-check at T+0 with `scripts/check_sources.py`.

**GBFS**
- Index `gbfs.citibikenyc.com/gbfs/2.3/gbfs.json` points to feeds under `gbfs.lyft.com/gbfs/2.3/bkn/en/`. `version` = 2.3; `ttl` = 60 s on `station_status` and `station_information`.
- 2,520 stations; every `station_status` row joins `station_information` on `station_id`. IDs mix UUIDs and long numbers (712 numeric), so they're text.
- `short_name` looks like `6560.01`, the same format as the trip files' station IDs.
- `vehicle_types`: `1` = classic, `2` = e-bike. `num_bikes_available` already includes e-bikes.
- Active stations re-report every 2–4 min: `last_reported` age p50 136 s, p95 207 s, p99 215 s.
- **42 stations report `last_reported = 86400`** (Jan 2, 1970): decommissioned; treated as missing (D18).
- In 816 stations, available + disabled bikes and docks ≠ `capacity` (D15).
- Regions: `71` NYC District (2,402 stations), `70` JC District (78), `311` Hoboken District (28), and some with 0 stations today (`185` Bronx, `8D`, `IC HQ`, `testzone`). **12 stations have no region:** 9 in NYC, 3 in Hoboken (`short_name` `HB…`).
- At one check: 120 empty, 130 full, 100 not renting.

**Trips (GCS)**
- Bucket `dbtaquila-bikeshare-history`: `202601`…`202610-citibike-tripdata.zip`, 165 MB to 1,051 MB each, 6.6 GB in total. The key can read objects but can't list buckets.
- April: 4 CSV parts, 3.86M rows, columns exactly as in the brief, every day of the month present.
- Quality (April): 0 duplicate `ride_id`; 1,939 trips with no start station and 10,498 with no end station; 766 over 24 h; 0 negative and 0 under 1 min.
- Link: start station ID = live `short_name` for 98% of stations, 97.4% of trips. The 44 others are moved or re-coded stations 40–150 m from a live one (e.g. `5561.06` → `5561.08`, same name).
- April: 72% of trips on e-bikes, 84% by members.
- June (largest month): 6 CSV parts, 5.38M rows, 0 duplicate `ride_id`; the zip is barely compressed (1,003 MB for 1,051 MB of CSV). Station link by `short_name`: 98.46% of trips.
- Across April and June: no trip station ID changes name, and none moves more than 150 m. 5 IDs carry a suffix variant (`5303.06_`, `3184.07_OLD`) for the same station; they are 0.01% of trips and fall to the name match in D2.

**Weather (Open-Meteo)**
- Archive `archive-api.open-meteo.com/v1/archive` and forecast `api.open-meteo.com/v1/forecast` both answer without a key.
- The archive **does not lag**: it returns every hour up to the end of today, including hours still in the future, filled with model values. It rejects an `end_date` after today. For the last 8 days, archive and forecast differ by up to 2.6 °C, so recent archive values are provisional.
- April's two quietest days were its rainiest (24.6 mm → 39k trips; 6.9 mm → 52k), yet the daily averages for wet and dry weekdays barely differ: the effect shows only at the hourly grain (D10).

## 12. Decision log

All decisions are **adopted** for v1. A change needs a PR that edits this table.

| # | Decision | Why / evidence |
|---|---|---|
| D1 | **Station key = live `station_id`, stored as text.** | IDs mix UUIDs and numbers; all status rows join station information. |
| D2 | **Trips link to stations through `silver.station_id_map`:** `short_name` first, then exact name, then the nearest live station within 150 m. The method is stored; ambiguous IDs stay unresolved. | `short_name` covers 97.4% (April) and 98.5% (June) of trips; leftovers are relocated stations. IDs are stable across months (M2). |
| D3 | **Store UTC; derive New York local time; join sources on the UTC hour; group "hour of day" in New York time.** Weather is requested in GMT. | Trips are naive NY time, GBFS is Unix seconds. A UTC key is never ambiguous at daylight-saving changes. |
| D4 | **Two independent conditions per snapshot.** Rental: `UNKNOWN` → `INACTIVE` → `RENTALS_DISABLED` → `EMPTY` → `AVAILABLE`. Return: `UNKNOWN` → `INACTIVE` → `RETURNS_DISABLED` → `FULL` → `AVAILABLE`. | A station can rent while refusing returns. From PRODUCT.md §8. |
| D5 | **Evidence is `UNKNOWN` when the station report or the feed is older than 300 s, or the collector is 2 polls late.** Intervals use sample-and-hold, capped at 2 polls; changes are timed with `last_reported`. | Active stations report every 2–4 min (p99 215 s). |
| D6 | **NYC scope:** exclude stations in the regions named `JC District`, `Hoboken District`, `testzone` and `IC HQ` (looked up by name); a station with no region is excluded if its `short_name` starts with `HB` or `JC`. Everything else is NYC. | 9 of the 12 stations without a region are in NYC. |
| D7 | **Today's departures (P2 only) are estimated from drops in `num_bikes_available`;** a change of ≥ 5 bikes in one step is rebalancing. | No trip history for today. Undercounts; presented as an estimate. |
| D8 | **The demand baseline uses the cold months (Jan, Feb, Mar, Oct) for December estimates.** | No December in the data; said openly. |
| D9 | **Estimated unmet departures = Σ expected departures per hour × usable empty seconds / 3600, split at local hours and New York midnight.** Unscored and unknown time published next to it. | A peak-hour outage weighs more than a night one, as the brief asks. A lower bound. |
| D10 | **Rain effect is measured at the hourly grain; wet hour = precipitation ≥ 0.1 mm.** | Daily totals hide the effect. |
| D11 | **Trip loads are per month: keep every zip version untouched (one file per GCS generation), verify it, convert to all-text Parquet, skip a month whose generation is already loaded.** | Idempotent; a republished month is reloaded without losing the original (section 6.1). |
| D12 | **One weather point: Central Park (40.7829, −73.9654).** | NYC's reference weather station; rain is broadly uniform at city scale. Chosen over Times Square. |
| D13 | **The dashboard reads Parquet published under a new `run_id`; `current.json` is written last.** | Reading Parquet never locks DuckDB; a failed run leaves the previous publication intact. |
| D14 | **Snapshot files are named by the feed's `last_updated`.** | Re-fetching the same snapshot writes nothing (logged `unchanged`): no duplicates after a restart. |
| D15 | **Capacity comes from `station_information`, never from the counts.** | Counts don't add up to capacity in 816 stations. |
| D16 | **Weather per UTC hour: hours before the current hour take the latest archive fetch; the current hour and later take the latest forecast.** Each row keeps its `source`. | Changed after M2: the archive doesn't lag, it fills recent and even future hours with model values, so "archive when it exists" would label forecasts as observations. Recent archive values are provisional, hence the 7-day re-fetch (I3). |
| D17 | **Each live cycle rebuilds the live tables from the clean snapshots of the live window (24 h); the lost-trip tables cover today's New York date.** | About 3.5M rows a day: seconds in DuckDB. No late-data logic needed. |
| D18 | **`last_reported` before 2020 counts as missing.** | 42 decommissioned stations report `86400`. |
| D19 | **Repository layout by component** (section 5), dbt folders by medallion layer. | Each owner works in their own folders. |
| D20 | **Default `TRIP_MONTHS` = Jan, Feb, Mar, Oct** (1.5 GB); all 10 months on the demo machine. | Exactly the months the baseline needs (D8), fast for the jury. Monthly trend (P1) needs all 10. |
| D21 | **Stack, pinned in `uv.lock`:** Python 3.12 (uv 0.11), DuckDB 2.0.1, dbt-core 1.12.8 + dbt-duckdb 1.11.1, Streamlit 1.68, google-cloud-storage 3.17, httpx 0.29, pandas 3.1, pyarrow 26, tenacity 9.2, plotly 7.2; dev: pytest, ruff. One Docker image (`ghcr.io/astral-sh/uv:python3.12-bookworm-slim` + git), four Compose services (since D22), one named data volume. | Chosen in M0 (no server, fast on a laptop, tests and lineage in dbt, one-command start); set up and verified in M1: `docker compose build`, `dbt debug` and the source check pass in the container. |
| D22 | **Raw data lands before, and independently of, the scheduler.** The `collector` (GBFS) and `loaders` (GCS trips, Open-Meteo) services write `data/raw`; the `scheduler` only reads it, runs dbt and publishes. | Every source is in bronze as received before any transform; a slow 1.5 GB download never delays the live board; the key sits in one container. Changed on Dec 5 (the loaders were first steps inside the scheduler). |
| D23 | **dbt models of an optional source are enabled only once it has landed** (`has_trips`, `has_weather` vars set by the scheduler from `data/raw`). | The platform runs, and its tests pass, with the live feed alone; trips and weather join the next build after they land. |
| D24 | **History models are rebuilt only when the trip manifest or the dbt code changes.** The scheduler hashes both; other cycles run `dbt build --exclude test_type:unit tag:history` and the live models read the last history tables. | A full rebuild over 11M trips takes about a minute (≈50–80 s), too long for a 60 s cycle; a new month or a model change still rebuilds them automatically. |

## 13. M2 spike results (Dec 5)

Measured outside the repo; only the numbers are kept here.

| # | Question | Answer | Effect |
|---|---|---|---|
| 1 | Time, disk and RAM to load the largest month (June, 1 GB zip)? | Download 100 s (10.5 MB/s). Unzip 5 s → 1 GB of CSV. DuckDB `COPY` to all-text Parquet: **4 s, 1.3 GB peak RAM** with a 2 GB cap → 168 MB. | D11 confirmed; no streaming tricks needed. Download is the only slow step. |
| 2 | How many days does the Open-Meteo archive lag? | **None**: it serves hours up to the end of today, the recent ones being provisional model values. A future `end_date` is an error. | D16 changed; I3 caps `end_date` and re-fetches 7 days. |
| 3 | Do trip station IDs map ambiguously? | No ID with two names; no ID moved over 150 m (April vs June); no duplicate live `short_name`. 5 suffix variants (`_`, `_OLD`) = 0.01% of trips. | D2 confirmed as is. |
| 4 | P2: do snapshot drops (D7) peak at 8 am and 5–6 pm? | Not measured: needs hours of live collection. | Check on the day if P2 is reached. |

Loader details found on the way: CSV part names differ between months, and `md5` can be empty in GCS (I2 updated).
