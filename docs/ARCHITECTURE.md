# Architecture

Status: **M0 draft**. Each decision in section 7 is *proposed* until the team agrees, then *confirmed*.

## 1. Principles

1. **Land raw first, transform later.** Every source is written to disk as received before any processing. If a transform is wrong, we fix it and rebuild; the raw data is still there.
2. **Every step can run twice.** Loads skip or overwrite what they already did. Rerunning never duplicates rows.
3. **One writer to the warehouse.** Only the scheduler writes to DuckDB. The dashboard reads a separate copy that is swapped in atomically.
4. **Failures are visible, not silent.** Every fetch is logged. Gaps in collection appear as "unknown" in the data, never as "empty".
5. **Few moving parts.** Each component must be explainable in one sentence.

## 2. Overview

```mermaid
flowchart LR
  subgraph Sources
    GBFS[GBFS live feed<br/>every 60 s]
    GCS[GCS bucket<br/>10 monthly zips]
    OM[Open-Meteo<br/>archive + forecast]
  end
  subgraph Ingestion
    COL[collector<br/>always on]
    SCH[scheduler<br/>loaders + dbt]
  end
  subgraph Storage
    RAW[(data/raw<br/>files as received)]
    WH[(warehouse.duckdb<br/>raw → staging → core → marts)]
    SRV[(serving.duckdb<br/>marts copy, read-only)]
  end
  DASH[Streamlit dashboard]

  GBFS --> COL --> RAW
  GCS --> SCH
  OM --> SCH
  SCH --> RAW
  RAW --> SCH --> WH --> SCH --> SRV --> DASH
```

## 3. Components

| Component | Responsibility (one sentence) | Runs | Reads | Writes | On failure |
|---|---|---|---|---|---|
| **collector** | Fetch the live GBFS feeds at their `ttl` and save every new snapshot untouched. | Always on, Docker `restart: unless-stopped` | GBFS HTTP | `data/raw/gbfs/`, fetch log | Retries with backoff, logs the error, keeps looping. Never touches DuckDB, so nothing downstream can stop it. |
| **scheduler** | Run the loaders and `dbt build` on a fixed cadence, then publish the marts. | Always on, a simple Python loop | `data/raw/`, GCS, Open-Meteo | `warehouse.duckdb`, `serving.duckdb`, load log | A failed step is logged and retried at the next tick; other steps still run. |
| **trip loader** | Load each month from the bucket once, as a faithful Parquet copy. | Called by the scheduler at start-up, then daily | GCS | `data/raw/trips/` | A month that fails is retried next time; loaded months are skipped. |
| **weather loader** | Keep hourly weather from Jan 1 to now + 24 h. | Called by the scheduler every hour | Open-Meteo | `data/raw/weather/` | Keeps the last good file; freshness panel shows the delay. |
| **dbt project** | Turn raw data into tested, documented tables. | Called by the scheduler | `warehouse.duckdb` raw schema | staging, core, marts schemas | `dbt build` stops on a failed test, so bad data doesn't reach the marts. |
| **dashboard** | Show each mission's answer and the freshness of every source. | Always on | `serving.duckdb` (read-only) | nothing | Shows the last published data plus its age. |

## 4. Cadence

| What | How often | Why |
|---|---|---|
| `station_status` | every 60 s | Its `ttl` is 60 s; polling faster gives nothing new. |
| `station_information`, `system_regions` | every hour | Changes rarely. |
| GBFS files → DuckDB + live models (snapshots, state periods, live board, lost trips today, freshness) | every 5 min | Live board stays at most about 6 minutes old. |
| Weather | every hour | Recent hours come from the forecast API (`past_days`); older ones from the archive API. |
| Trip months | at start-up, then daily | The bucket changes at most once a month. |
| History models (demand, routes, rain, usage) | after a trip or weather load | Expensive, and their inputs change rarely. |
| Publish `serving.duckdb` | after every successful build | The dashboard always sees a complete, consistent version. |

## 5. Storage layout

```
data/                                     (git-ignored, rebuilt by the pipelines)
├── raw/
│   ├── gbfs/<feed>/dt=YYYY-MM-DD/<last_updated>.json.gz   one file per new snapshot, bytes as received
│   ├── gbfs/_fetch_log.jsonl                              one line per fetch attempt (ok / unchanged / error)
│   ├── trips/zip/YYYYMM-citibike-tripdata.zip             exact copy of the bucket object
│   ├── trips/parquet/month=YYYYMM/part-*.parquet          all columns as text, same rows as the CSVs
│   └── weather/<archive|forecast>/<fetched_at>.json       API responses as received
├── warehouse.duckdb                      written by the scheduler only
└── serving.duckdb                        marts copy, replaced atomically, read by the dashboard
```

Sizes:

- **GBFS:** about 1 file per minute, roughly 1.4k files a day.
- **Trip zips:** 6.6 GB in total.
- **Parquet:** smaller than the CSVs. The unzipped CSVs, about 0.75–4 GB per month, are deleted after conversion.

## 6. Running anywhere

- `docker compose up` starts the collector, the scheduler and the dashboard. The only manual step is placing the key in `secrets/gcs-key.json`.
- `TRIP_MONTHS` in `.env` limits the history to a few months for a quick start. Downloading all 10 months took about 11 minutes at the speed we measured (157 MB in 16 s).
- Without the key, the platform still runs: live board and weather work; history-based missions show "no trip data".

## 7. Decision log

| # | Decision | Status | Why / evidence |
|---|---|---|---|
| D1 | **Station key = live `station_id`, stored as text.** | proposed | Live IDs mix UUIDs and long numbers (712 of 2,520 are numeric), so never cast them. All 2,520 status rows join to `station_information`. |
| D2 | **Trips link to stations through `bridge_trip_station`:** `short_name` first, then exact name, then nearest live station within 150 m. Match method is stored. | proposed | April test: `short_name` matches 98% of stations and 97.4% of trips. Leftovers are moved or re-coded stations 40–150 m away. Trip IDs must be read as text (`7293.10` ≠ `7293.1`). |
| D3 | **Store UTC; derive New York local; join sources on the UTC hour; group "hour of day" in New York time.** Weather is requested in GMT and converted by us. | proposed | Trips are naive NY time; GBFS is Unix seconds. A UTC join key is never ambiguous at daylight-saving changes. |
| D4 | **Station state per snapshot, in priority order:** `out_of_service` (not installed or not renting) → `unknown` (report too old, D5) → `empty` (no bike available) → `full` (no dock available) → `ok`. | proposed | Live check: 100 stations not renting, 120 empty, 130 full. A station that isn't renting isn't "empty" for operations. |
| D5 | **A station's state is `unknown` if its `last_reported` is more than 15 minutes old, or if the collector missed more than 5 minutes.** | proposed — threshold to check in M2 | Median report age is 2.9 min, but 82 stations haven't reported for over an hour. |
| D6 | **Scope = region named "NYC District"**, looked up by name, not by a hard-coded ID. Stations with no region take the region of their nearest station. | proposed | 2,402 NYC, 78 Jersey City, 28 Hoboken, 12 with no region. |
| D7 | **Today's departures are estimated from drops in `num_bikes_available` between consecutive snapshots.** A change of 5 or more bikes in one step counts as rebalancing, not riders. | proposed | Trip history stops in October. This undercounts when a bike leaves and another arrives within the same minute; we present it as an estimate. |
| D8 | **Seasonal baseline = cold months in the history (Jan, Feb, Mar, Oct), same weekday type.** | proposed | No December in the data. Stated openly as a limit. |
| D9 | **Lost trips = Σ over each empty minute of the station's expected departure rate for that weekday and hour.** | proposed | Weighs a peak-hour outage far above a night one, as the brief asks. A lower bound, because the historical rate is itself lowered at stations that were often empty. |
| D10 | **Rain effect is measured at the hourly grain.** | proposed | April: daily averages hide the effect (rainy weekdays 140k against dry 137k), yet the two worst days were the rainiest (24.6 mm → 39k trips). |
| D11 | **Trip loads are per month: keep the zip, convert to all-text Parquet, skip a month already loaded with the same GCS object generation.** | proposed | Idempotent; a republished month is reloaded automatically. One month profiled in about 4 s with DuckDB. |
| D12 | **One weather point: Central Park (40.7829, −73.9654).** | proposed | NYC's reference station. Hourly rain is broadly uniform at city scale; per-borough points are a later improvement. |
| D13 | **The dashboard reads `serving.duckdb`, replaced atomically after each build.** | proposed | DuckDB allows one writer per file; this way the dashboard is never locked out mid-demo. |
| D14 | **Snapshot files are named by the feed's `last_updated`.** | proposed | Re-fetching the same snapshot overwrites an identical file, so restarts never duplicate data. |
| D15 | **Never derive capacity from the counts; use `capacity` from `station_information`.** | proposed | In 816 of 2,520 stations, bikes + docks (available + disabled) ≠ `capacity`. |
| D16 | **Recent weather (last 7 days + next 24 h) comes from the forecast API; older from the archive API.** The archive wins when both exist. | proposed — archive delay to measure in M2 | The archive API lags behind real time by a few days. |

## 8. Security

- The key is read-only and lives in `secrets/`, which git ignores. It is mounted into the scheduler container only; the collector and dashboard never see it.
- The dashboard exposes marts only, never raw files or credentials.

## 9. Open questions for M2 (spikes)

1. How long, how much disk and how much RAM to convert the largest month (Jun, 1 GB zip) to Parquet?
2. Is the 15-minute staleness threshold (D5) right? Look at the distribution of report ages over an hour of snapshots.
3. Does the snapshot-delta estimate (D7) look plausible: a morning peak around 8 am and an evening one around 5–6 pm?
4. How many days does the Open-Meteo archive lag (D16)?
5. Are there trip station IDs that map to two different live stations, or two IDs to one station?
