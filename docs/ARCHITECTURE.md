# Architecture

Status: **M0 draft**. Each decision in section 7 is *proposed* until the team agrees, then *confirmed*.
The product definition (KPIs, user stories, acceptance checks) is [PRODUCT.md](PRODUCT.md); this document describes how the platform delivers it.

## 1. Principles

1. **Land raw first (bronze), transform later.** Every source is written to disk as received before any processing. If a transform is wrong, we fix it and rebuild; the raw data is still there.
2. **Every step can run twice.** Loads skip or overwrite what they already did. Rerunning never duplicates rows.
3. **One writer to the warehouse.** Only the scheduler writes to DuckDB. The dashboard reads published Parquet files; a small manifest switches it to a new version only once that version is complete.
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
    WH[(warehouse.duckdb<br/>bronze → silver → gold)]
    SRV[(published/&lt;run_id&gt;/*.parquet<br/>+ current.json)]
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
| **scheduler** | Run the loaders and `dbt build` on a fixed cadence, then publish the gold tables. | Always on, a simple Python loop; never two runs at once | `data/raw/`, GCS, Open-Meteo | `warehouse.duckdb`, `published/`, load log | A failed step is logged and retried at the next tick; other steps still run. |
| **trip loader** | Load each month from the bucket once, as a faithful Parquet copy. | Called by the scheduler at start-up, then daily | GCS | `data/raw/trips/` | A month that fails is retried next time; loaded months are skipped. |
| **weather loader** | Keep hourly weather from Jan 1 to now + 24 h. | Called by the scheduler every hour | Open-Meteo | `data/raw/weather/` | Keeps the last good file; freshness panel shows the delay. |
| **dbt project** | Turn raw data into tested, documented tables. | Called by the scheduler | `warehouse.duckdb` bronze schema | silver and gold schemas | `dbt build` stops on a failed test, so bad data never reaches gold. |
| **dashboard** | Show each mission's answer and the freshness of every source. | Always on | `published/current.json` → that run's Parquet files | nothing | Shows the last complete publication; its age is computed from the current clock, so stale data never looks current. |

## 4. Cadence

| What | How often | Why |
|---|---|---|
| `station_status` | every 60 s | Its `ttl` is 60 s; polling faster gives nothing new. |
| `station_information`, `system_regions` | every hour | Changes rarely. |
| GBFS files → DuckDB, then rebuild **all of today's** live models (snapshots, intervals, live board, lost trips today, pipeline health) | every 60 s (`TRANSFORM_INTERVAL_SECONDS`) | Matches the feed's `ttl`. Rebuilding today from scratch makes reruns and late snapshots correct by construction (D17). |
| Weather | every hour | Recent hours come from the forecast API (`past_days`); older ones from the archive API. |
| Trip months | at start-up, then daily | The bucket changes at most once a month. |
| History models (demand, routes, rain, usage) | after a trip or weather load | Expensive, and their inputs change rarely. |
| Publish `published/<run_id>/` then update `current.json` | after every successful build | The dashboard always reads one complete, consistent version (D13). |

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
└── published/
    ├── <run_id>/*.parquet + run_metadata.json   one complete publication (last few kept)
    └── current.json                             points to the latest complete run, written last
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
| D2 | **Trips link to stations through `silver.station_id_map`:** `short_name` first, then exact name, then nearest live station within 150 m. Match method is stored. | proposed | April test: `short_name` matches 98% of stations and 97.4% of trips. Leftovers are moved or re-coded stations 40–150 m away. Trip IDs must be read as text (`7293.10` ≠ `7293.1`). |
| D3 | **Store UTC; derive New York local; join sources on the UTC hour; group "hour of day" in New York time.** Weather is requested in GMT and converted by us. | proposed | Trips are naive NY time; GBFS is Unix seconds. A UTC join key is never ambiguous at daylight-saving changes. |
| D4 | **Two independent conditions per snapshot.** Rental: `UNKNOWN` → `INACTIVE` → `RENTALS_DISABLED` → `EMPTY` → `AVAILABLE`. Return: `UNKNOWN` → `INACTIVE` → `RETURNS_DISABLED` → `FULL` → `AVAILABLE`. | proposed — replaces the single-state rule | Adopted from [PRODUCT.md](PRODUCT.md) section 8. A station can rent and refuse returns at the same time; one combined state hides that. Live check: 100 stations not renting, 120 empty, 130 full. |
| D5 | **Evidence is `UNKNOWN` when the station report is older than 300 s, the feed older than 300 s, or the collector older than 2 polls.** Intervals use sample-and-hold, capped at 2 polls. State changes are timed with `last_reported`. | proposed — threshold measured | Active stations re-report every 2–4 min (p50 136 s, p99 215 s); only 1 of 2,425 was above 300 s. The 82 "silent" stations seen earlier were mostly decommissioned ones (D18). Replaces the earlier 15-minute rule, which was far too loose. |
| D6 | **Scope = region named "NYC District"**, looked up by name, not by a hard-coded ID. Stations with no region take the region of their nearest station. | proposed | 2,402 NYC, 78 Jersey City, 28 Hoboken, 12 with no region. |
| D7 | **Today's departures are estimated from drops in `num_bikes_available` between consecutive snapshots.** A change of 5 or more bikes in one step counts as rebalancing, not riders. | proposed | Trip history stops in October. This undercounts when a bike leaves and another arrives within the same minute; we present it as an estimate. |
| D8 | **Seasonal baseline = cold months in the history (Jan, Feb, Mar, Oct), same weekday type.** | proposed | No December in the data. Stated openly as a limit. |
| D9 | **Lost trips = Σ over usable empty time of the station's expected departures per hour × seconds / 3600, split at local-hour and New York midnight boundaries.** Shown as "estimated unmet departures"; unscored and unknown time are published next to it. | proposed | Weighs a peak-hour outage far above a night one, as the brief asks. A lower bound, because the historical rate is itself lowered at stations that were often empty. |
| D10 | **Rain effect is measured at the hourly grain.** | proposed | April: daily averages hide the effect (rainy weekdays 140k against dry 137k), yet the two worst days were the rainiest (24.6 mm → 39k trips). |
| D11 | **Trip loads are per month: keep the zip, convert to all-text Parquet, skip a month already loaded with the same GCS object generation.** | proposed | Idempotent; a republished month is reloaded automatically. One month profiled in about 4 s with DuckDB. |
| D12 | **One weather point: Central Park (40.7829, −73.9654).** | proposed | NYC's reference station. Hourly rain is broadly uniform at city scale; per-borough points are a later improvement. |
| D13 | **The dashboard reads Parquet files published under a new `run_id`; `current.json` is written last and points to the latest complete run.** | proposed — replaces the `serving.duckdb` swap | Adopted from [PRODUCT.md](PRODUCT.md) section 11. DuckDB allows one writer per file; reading Parquet never locks, and a failed run leaves the previous publication intact. |
| D14 | **Snapshot files are named by the feed's `last_updated`.** | proposed | Re-fetching the same snapshot overwrites an identical file, so restarts never duplicate data. |
| D15 | **Never derive capacity from the counts; use `capacity` from `station_information`.** | proposed | In 816 of 2,520 stations, bikes + docks (available + disabled) ≠ `capacity`. |
| D16 | **Recent weather (last 7 days + next 24 h) comes from the forecast API; older from the archive API.** The archive wins when both exist. | proposed — archive delay to measure in M2 | The archive API lags behind real time by a few days. |
| D17 | **Each live cycle rebuilds all of today's intervals and estimates from today's clean snapshots.** | proposed | About 3.5M rows a day, seconds in DuckDB. Reruns and late snapshots need no special logic. |
| D18 | **`last_reported` before 2020 counts as missing.** | proposed | 42 decommissioned stations report `86400` (Jan 2, 1970). |

## 8. Security

- The key is read-only and lives in `secrets/`, which git ignores. It is mounted into the scheduler container only; the collector and dashboard never see it.
- The dashboard exposes published gold tables only, never bronze files or credentials.

## 9. Open questions for M2 (spikes)

1. How long, how much disk and how much RAM to convert the largest month (Jun, 1 GB zip) to Parquet?
2. ~~Is the staleness threshold right?~~ Answered: active stations re-report every 2–4 min, so 300 s is right (D5).
3. Does the snapshot-delta estimate (D7) look plausible: a morning peak around 8 am and an evening one around 5–6 pm?
4. How many days does the Open-Meteo archive lag (D16)?
5. Are there trip station IDs that map to two different live stations, or two IDs to one station?
