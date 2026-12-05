# Bike Share Platform: Hackathon Plan

**Challenge day:** today, 6 hours. **Scope:** Citi Bike, NYC only (Jersey City and Hoboken excluded).
**Deliverable:** one GitHub repo plus README that the jury runs on their own machine, and a 10–15 min presentation.

---

## 1. What the jury scores (from the brief)

| Requirement | What it means for us |
|---|---|
| Collect live data all day | Start the collector **in the first 30 min**. Keep the raw JSON exactly as received. |
| Load history and weather, re-runnable | Every load is **idempotent**: running it twice gives the same result, with no duplicates. |
| Link the sources | Station key (GBFS ↔ trips) plus hour key (trips/status ↔ weather). |
| Organize the data | Layered model; we can say what **one row** of each table means. |
| Expose results | A dashboard (and optionally an API) that reads **marts only**, never the raw sources. |
| Run anywhere | `git clone` + `docker compose up` + README. Tested on a clean clone before the demo. |
| Presentation | Architecture, data model, live demo on today's data, trade-offs. |

Guiding rule from the brief: **a few missions done well beat four done halfway.**
Priority order: **M1 Live board → M2 Demand → M3 Lost trips → M4 Usage over time.**

---

## 2. Proposed architecture (to confirm in Milestone 0)

```
 GBFS (HTTP, ~60s ttl) ──► collector (Python, always on) ──► data/raw/gbfs/<feed>/dt=YYYY-MM-DD/<ts>.json.gz   (append-only, as received)
 GCS bucket (zips)     ──► trips loader  (idempotent)    ──► data/raw/trips/<month>/*.csv  →  data/lake/trips/month=YYYY-MM/*.parquet
 Open-Meteo (archive + forecast) ──► weather loader       ──► data/raw/weather/*.json      →  data/lake/weather/*.parquet
                                         │
                                         ▼
                         dbt + DuckDB  (staging → core → marts)   warehouse.duckdb
                                         │  (build, then atomic swap to serving.duckdb)
                                         ▼
                         Streamlit dashboard (read-only)   [+ optional FastAPI]
```

**Why this stack**
- **DuckDB**: a single file with no server, and it reads Parquet/CSV/JSON directly. Tens of millions of trips run fast on a laptop, which matters for "runs on our machines".
- **dbt-duckdb**: SQL models with docs, lineage and tests out of the box. That covers the "Going further" items almost for free.
- **Python collector writes files, not to the DB**: this sidesteps DuckDB's single-writer lock. A dbt run never blocks collection, and the raw files stay the source of truth.
- **Streamlit**: the fastest way to get a map, tables and charts for the ops team.
- **Docker Compose**: one command for the jury. Services: `collector`, `loader` (batch on start plus every N min), `transform` (dbt every ~5 min), `dashboard`.

**Known design risk:** DuckDB allows only one writer and blocks readers from other processes while a write is open.
→ dbt builds `warehouse.duckdb`, then the build is copied and atomically renamed to `serving.duckdb`, which the dashboard opens `read_only`. (Fallback: export marts to Parquet and let the dashboard query those.)

**Secrets:** the GCS service-account key is **never committed**. It is mounted via the `GOOGLE_APPLICATION_CREDENTIALS` path from `.env` (git-ignored). The README explains where the jury puts their own key.

---

## 3. Data model (target)

| Layer | Table | One row = | Feeds missions |
|---|---|---|---|
| raw | files on disk | one GBFS response / one CSV part / one weather response | (lineage) |
| staging | `stg_station_status` | one station × one poll (deduped on `station_id, last_reported`) | 1, 3, 4 |
| staging | `stg_station_information` | one station × one snapshot | all |
| staging | `stg_trips` | one trip (typed, cleaned, flagged) | 2, 3, 4 |
| staging | `stg_weather_hourly` | one hour (America/New_York) | 2, 3 |
| core | `dim_station` | one physical station (GBFS `station_id`, `short_name`, name, lat/lon, capacity, region, NYC flag) | all |
| core | `map_trip_station` | one trip station id ↔ one `dim_station` row, with match method | link |
| core | `fct_trips` | one valid trip, linked to start/end `dim_station` and start-hour weather | 2, 4 |
| core | `fct_station_state_interval` | one continuous **episode** of a station being EMPTY / FULL / OK / OFFLINE (start, end, duration) | 1, 3 |
| core | `dim_weather_hour` | one hour: temp, precipitation, `is_rainy` | 2, 3 |
| mart | `mart_live_board` | one station right now: state, since when, duration, bikes/docks/e-bikes | 1 |
| mart | `mart_demand_profile` | one station × day-of-week × hour: avg departures/arrivals | 2, 3 |
| mart | `mart_top_routes` | one (start, end) station pair: trip count, median duration | 2 |
| mart | `mart_rain_effect` | one hour-of-day × weekday/weekend × rain bucket: avg trips | 2 |
| mart | `mart_lost_trips` | one station × empty episode today: minutes empty, expected lost trips | 3 |
| mart | `mart_monthly_usage` | one month × rideable type × member/casual: trips, e-bike share | 4 |

**Linking keys**
- **Station:** trip `start_station_id` / `end_station_id` (e.g. `"5788.13"`) ↔ GBFS `short_name` (hypothesis, verify in M0). Fallbacks: exact name match, then nearest station within ~50 m by lat/lon. Report the **match rate** as a data-quality metric.
- **NYC filter:** GBFS `region_id` joined to `system_regions` (drop JC/Hoboken).
- **Time:** everything in `America/New_York`, truncated to the hour (`hour_ts`) for weather joins. GBFS timestamps are Unix UTC, so convert them explicitly. Trips are already local time.

**Key business definitions** (write down, defend in Q&A)
- EMPTY = `is_installed AND is_renting AND num_bikes_available = 0`
- FULL = `is_installed AND is_returning AND num_docks_available = 0`
- OFFLINE = not installed / not renting, kept separate from EMPTY (it is an outage, not a demand issue)
- Duration for stations already in a state at our first poll is **left-censored**, so the board shows "≥ X min".

---

## 4. Milestones

Times are relative to the 6h start (T+0). Tracks can run in parallel across team members.

### M0: Recon and decisions (before the day, plus T+0 → T+0:20)
**Goal:** no surprises at T+0. No pipeline code yet.
- Explore the GBFS index: list feeds, check `ttl`, look at `system_regions` for the NYC region ids.
- Verify the bucket: list objects with the service account, note file names and sizes, peek at one CSV header and a few rows.
- Verify the station-link hypothesis on a sample (trip ids vs GBFS `short_name`).
- Call Open-Meteo archive and forecast once each with `timezone=America/New_York`, and pick the coordinates (NYC centroid, or one point per borough).
- Decide the stack, the repo layout, who owns which track, and `.gitignore` for keys/data.

**Output:** `docs/decisions.md` (stack and why, definitions above, station-link evidence), repo skeleton, `.env.example`, team track assignment.
**Done when:** everyone can name the first thing they build at T+0.

---

### M1: Live collector running (T+0:20 → T+0:50) 🔴 highest priority
- Poll `station_status` honoring `ttl` (~60 s). Poll `station_information` and `system_regions` every ~1 h.
- Save the **raw response untouched** (gzipped JSON, partitioned by date), with fetch timestamp in the filename.
- Retry with backoff, never crash on a bad response, log every poll, write a heartbeat file.
- Run it under compose with `restart: unless-stopped`, **and start it on our machine immediately** so we have all day's data for the demo.

**Output:** `collector/` service; files landing in `data/raw/gbfs/...` every minute.
**Done when:** it has run 10+ minutes unattended, and a killed container restarts and keeps writing.

---

### M2: Batch ingestion, trips and weather (T+0:30 → T+1:45)
- **Trips:** download zips from GCS, extract the CSV parts, convert to Parquet partitioned by month. Skip a month if the object's md5/generation is unchanged (idempotent). Config `TRIP_MONTHS` lets the jury load a subset fast.
- **Weather:** archive API for Jan 1, 2026 → yesterday, forecast API for today plus the next hours. Upsert by `hour_ts`.
- Record each load (source, file, rows, checksum, loaded_at) in a `load_log` table.

**Output:** `loader/` service, `data/lake/trips/`, `data/lake/weather/`, `load_log`.
**Done when:** running the loader twice gives identical row counts, and a second run takes seconds because nothing changed.

---

### M3: Core data model and station linking (T+1:15 → T+2:45)
- dbt project: staging models for the 4 sources (typing, dedup, NYC filter, trip cleaning: null stations, duration < 1 min or > 24 h, duplicates).
- `dim_station`, `map_trip_station` (with match method and rate), `fct_trips`, `dim_weather_hour`.
- `fct_station_state_interval`: gaps-and-islands over status snapshots. Handle collector gaps by breaking an episode when the gap exceeds ~5 min.
- dbt tests: unique/not_null keys, accepted values, relationship tests (trip → station).

**Output:** `dbt/` project, `dbt build` green, an ERD in `docs/`, a "one row =" description for every model in `schema.yml`.
**Done when:** the station match rate is known (target > 95% of trips), and every core table has tests passing.

---

### M4: Mission marts, live board, demand, usage (T+2:15 → T+3:45)
- `mart_live_board`: latest state per station, plus since-when and duration from the interval table.
- `mart_demand_profile`: avg departures per station × dow × hour (divide by the number of such days, not a raw count).
- `mart_top_routes`.
- `mart_rain_effect`: **controlled** comparison (same hour-of-day and day type, rainy vs dry), not a naive average.
- `mart_monthly_usage`: monthly trips, e-bike share, member/casual.
- "Today vs usual": estimate today's departures from live data (sum of drops in `num_bikes_available` per poll; a known underestimate, since rebalancing trucks add noise) vs the historical profile for the same weekday.

**Output:** mart models plus one SQL query per mission question that returns the answer.
**Done when:** each question in Missions 1, 2 and 4 has a number we can say out loud.

---

### M5: Lost trips (T+3:15 → T+4:30)
- For each EMPTY episode today: `expected_lost = Σ over overlapped hours (baseline departures for station×dow×hour × minutes_empty_in_hour / 60)`.
- Optional rain adjustment from `mart_rain_effect`.
- Rank stations by expected lost trips. This captures "40 min at peak > all night empty" by construction.
- State the caveat: the historical baseline is itself suppressed by past emptiness (censored demand), so the estimate is a lower bound.

**Output:** `mart_lost_trips`, total lost trips today, top 10 stations.
**Done when:** the numbers look plausible (spot-check one station by hand).

---

### M6: Expose, the ops dashboard (T+3:30 → T+5:00)
Streamlit pages, each reading marts only:
1. **Live board:** map coloured by state, table sorted by duration, data freshness indicator.
2. **Demand:** station picker → hour × dow heatmap; top routes; rain effect chart.
3. **Lost trips:** today's total, ranked stations, map.
4. **Usage over time:** monthly trend, e-bike share, today vs usual.
5. **Data health:** last poll time per feed, collection gaps, load_log, station match rate.

**Output:** `dashboard/` service on `localhost:8501`.
**Done when:** every page loads in a few seconds on today's data.

---

### M7: Run anywhere and harden (T+4:45 → T+5:30)
- **Fresh clone test** on another machine/dir: follow the README literally → `docker compose up` → dashboard works.
- README: prerequisites, where to put the key, one command, what each service does, how to load fewer months.
- Data-quality checks fail loudly (dbt tests in the transform loop); freshness alert if there is no poll for > 5 min.
- Optional: GitHub Actions running `dbt build` on a tiny fixture dataset.

**Output:** a README the jury can follow, plus a passing clean-clone run.
**Done when:** a teammate who did not write the code starts it from scratch using only the README.

---

### M8: Presentation (T+5:30 → T+6:00)
- 5–6 slides: architecture diagram, data model / ERD with "one row =", per-mission answers, trade-offs.
- A rehearsed demo script on today's live data, plus a backup screenshot of each page.
- Trade-offs to prepare: what breaks first in production (single-machine collector, DuckDB single writer, local disk, no backfill of missed polls, censored demand), and the "one more week" list (cloud object storage, an orchestrator such as Dagster/Airflow, a streaming collector, a forecasting model for rebalancing, access control on the API).

**Output:** `docs/presentation.pdf` (or slides link) and a demo checklist.

---

## 5. Cut list (if behind schedule)
Drop in this order: FastAPI → CI → rain adjustment in lost trips → "today vs usual" → top routes.
**Never drop:** the collector, idempotent loads, the clean-clone test, the live board.

## 6. Team split (3 people)

| Person | Track | Milestones owned | First deliverable |
|---|---|---|---|
| **A: Ingestion** | Collector + loaders + Docker | M1, M2, M7 | Collector live by T+0:50 |
| **B: Modeling** | dbt project, station linking, marts | M3, M4, M5 | `dim_station` + match rate by T+2:45 |
| **C: Product** | Dashboard, docs, presentation | M6, M8 (+ README with A) | Dashboard skeleton on fake/sample marts by T+2:00 |

- **T+0 → T+0:20 (M0), all three together:** lock the stack and check the sources.
- **Contracts first:** B publishes the mart column lists by T+1:00 so C can build pages against them before real data exists.
- **Sync points:** T+1:00, T+2:30, T+4:00, T+5:00 (5 min each: what's done, what's blocked, what to cut).
- From T+4:45 everyone helps with the clean-clone test and the presentation.

## 7. Decisions taken
1. Team = 3 people (split above).
2. Code is written during the 6 hours; the collector starts first.
3. Weather: **one point (central Manhattan)** for v1. Per-borough is a "going further" item.
4. Trip months: `TRIP_MONTHS` config. Default for the jury = **last 3 months (Aug–Oct 2026)** for a fast setup; we load **all 10 months** on our machine for the demo (monthly trend needs them). README explains how to load all.
