# Plan — who builds what, and when

**Status: v1 (Dec 5).** Event: **December 8, 2026**, 6 hours of build, then a 10–15 minute jury presentation.
Every milestone has **one output** and a **done-when check** anyone on the team can verify.

## 1. Team

| Role | Person | Owns | Folders |
|---|---|---|---|
| **A — Ingestion & ops** | *(name)* | collector, loaders, scheduler, publication, Docker, README run section | `collector/`, `loaders/`, `scheduler/` |
| **B — Modeling** | *(name)* | dbt project: silver tables, station linking, gold calculations, dbt tests | `dbt/` |
| **C — Product** | *(name)* | dashboard, sample data, acceptance checks, slides and demo script | `dashboard/`, `scripts/` |

Fill in the names before the day. With a 4th person, split B: silver (B1) and gold (B2).

## 2. Ground rules

1. **Confirm with the organizers** whether code written before December 8 is allowed (the brief says the platform is built "in 6 hours"). Until they confirm, preparation means design, docs, environment and throwaway tests outside the repo.
2. **The collector starts first, whatever else is late.** Live data missed in the morning can't be recovered.
3. **P0 before anything else.** P1 starts only when P0's acceptance checks pass ([PRODUCT.md §12](PRODUCT.md#12-acceptance-checks-and-delivery-order)).
4. **Contracts first.** Interfaces I1–I4 ([ARCHITECTURE.md §7](ARCHITECTURE.md#7-interfaces-between-components)) are fixed, so the three roles work in parallel from T+0 without waiting for each other.
5. **Code freeze at T+5:15.** The last 45 minutes are for the clean-clone test and the presentation.
6. **The key never enters git.**

## 3. Before the event

| ID | When | Output | Done when | Status |
|---|---|---|---|---|
| **M0 — Design frozen** | Dec 5–6 | README, [PRODUCT.md](PRODUCT.md), [ARCHITECTURE.md](ARCHITECTURE.md), [DATA_MODEL.md](DATA_MODEL.md), this plan | Every teammate has read them and can say, without notes, what one row of each P0 table is and how lost trips are computed. | docs written; **team read-through pending** |
| **M1 — Stack and environment** | Dec 5 | Stack pinned and installed (D21): installable Python project with one package per component, shared settings, dbt project with medallion folders, Dockerfile, `docker-compose.yml` (4 services: collector, loaders, scheduler, dashboard), smoke tests | `uv run pytest` passes; `dbt debug` passes locally and in the container; `docker compose build` succeeds; the source check prints 3 × OK **from the loaders container** (`docker compose run --rm --no-deps loaders python scripts/check_sources.py`); the dashboard placeholder answers on port 8501. | **done** (Dec 5) |
| **M2 — Spikes (throwaway, outside the repo)** | Dec 5 | One page of measured numbers: [ARCHITECTURE.md §13](ARCHITECTURE.md#13-m2-spike-results-dec-5) | Questions 1–3 answered; D16 changed, D2 and D11 confirmed. Question 4 (P2 only) needs live hours: on the day. | **done** (Dec 5) |
| **M2b — Names and rehearsal** | Dec 7 | Names in section 1; everyone walks through their first 30 minutes (section 4) | Each person can start without asking anyone. | to do |

### 3.1 MVP built ahead (Dec 5)

To de-risk the day, a minimal version of the critical path was built and verified on Dec 5 (still subject to ground rule 1).

| Milestone | State | What exists | Verified by |
|---|---|---|---|
| **M3 — Live collection** | **done** | `collector/` lands I1 files and the fetch log | `tests/test_collector.py`; in Docker, restarts by itself after a crash (`docker compose exec collector sh -c 'kill -INT 1'`) |
| **M4 — Batch loads** | **done** | `loaders/` service lands the zips (by generation, crc32c), all-text Parquet and weather responses (D22) | `tests/test_loaders.py`; 4 default months: 11.07M rows, CSV = Parquet |
| **M5 — Silver** | **done** | `dim_station`, `station_snapshot`, `weather_hour`, `station_id_map` (D2), `trip`, `trip_rejects`, `station_hour` | dbt tests; **DQ-03 = 99.7%** (short_name 2,459 IDs, name 71, nearest ≤ 145 m 31, unmatched 17) |
| **M6 — P0 Mission 1 + trust** | **done for Mission 1** | `station_interval`, `live_board`, `pipeline_health` (DQ-01, freshness), published via I4 | `tests/test_pipeline.py` (end to end) and dbt tests; the LB checks of §12 that have a test pass (its last column) |
| **M7 — P0 Mission 3** | **done** | `demand_profile` (cold months), `lost_trips_segment`, `lost_trips_station_day`, LT-02 on `live_board`, DQ-02/03/04 and LT-01 in `pipeline_health`; history models rebuilt only when the trip manifest or the dbt code changes (D24) | dbt unit tests for the LT examples (12/h × 10 min = 2; 08:50–09:10 at 12 then 24/h = 6); `tests/test_pipeline.py` (baseline used, "estimate unavailable" without one); weekday demand peaks at 8 am |
| **M7b — P1** | **not started** | Nothing yet: `top_routes`, `rain_effect`, `usage_monthly` and the `demand_profile` heat map are not built | — |
| **M8 — Dashboard** | **P0 done** | Header with a freshness badge; 6 KPI tiles (LB-01, LB-02, LT-02, LT-01, DQ-01, data age); four views: **Map** (default, WebGL and fallback), **Action queue** (ranked by LT-02), **Lost trips** (LT-03, stations ranked, one station's timeline + hour-by-hour calculation), **Data health** | Seen in the browser on live data |
| **M9 — Runs anywhere** | ready to test | `make up` starts the four services (`docker compose up --build` underneath); `make status` reports whether the data is fresh | Clean-clone test still to do |

## 4. On the day

### 4.1 Timeline by role (T = start of the build)

| Time | A — Ingestion & ops | B — Modeling | C — Product |
|---|---|---|---|
| **T+0:00** | Start the collector (**M3**) | dbt project skeleton; bronze sources on the first files | Sample publication with the I4 columns; dashboard skeleton on it |
| **T+0:30** | Trip and weather loaders (**M4**) | `stg_` views, `dim_station`, `station_id_map` (**M5**) | KPI row, map, action queue on sample data (**M8**) |
| **T+1:30** | Scheduler + publication (I4) | `trip`, `station_snapshot`, `station_hour`, `weather_hour` (**M5**) | Turn PRODUCT.md §12 acceptance checks into test cases with B |
| **T+2:30** | `gold.pipeline_health` (DQ, freshness) (**M6**) | `station_interval`, `live_board` (**M6**) | Data-health panel; selected-station view |
| **T+3:15** | All services running together in Docker Compose (set up in M1) | `demand_profile`, `lost_trips_station_day`, action queue (**M7**) | Switch the dashboard to the real publication |
| **T+4:00** | P1 tables if P0 passed (**M7b**) | Fix failing checks; help with P1 | Slides and demo script (**M10**) |
| **T+4:45** | Clean-clone test on C's laptop (**M9**) | Clean-clone test | Clean-clone test, backup screenshots |
| **T+5:15** | **Code freeze** — rehearsal | Rehearsal | Rehearsal |

**Sync points:** T+1:00, T+2:30, T+4:00, T+5:00. Five minutes each: what's done, what's blocked, what to cut.

### 4.2 Milestones

| ID | Owner | Output | Done when |
|---|---|---|---|
| **M3 — Live collection** | A | Collector in Docker writing [I1](ARCHITECTURE.md#i1--collector--bronze-gbfs-files) files and the fetch log | 10 consecutive snapshots on disk; after a crash (simulate one with `docker compose exec collector sh -c 'kill -INT 1'`; the image has no `kill` binary, so `docker compose exec collector kill -INT 1` fails; `docker kill` counts as a manual stop and is never restarted) it restarts on its own; no gap over 2 minutes. |
| **M4 — Batch loads** | A | Trip loader ([I2](ARCHITECTURE.md#i2--trip-loader--bronze-trip-files)) and weather loader ([I3](ARCHITECTURE.md#i3--weather-loader--bronze-weather-files)), run by the `loaders` service before and apart from the scheduler (D22) | The original zips and every weather response are on disk as received, and their checksums match the manifests; each Parquet month has as many rows as its CSVs; running each loader twice adds no files for trips and no duplicate rows. |
| **M5 — Silver** | B | dbt bronze sources and silver tables with tests | `dbt build` passes; at least 97% of trips link to a station (DQ-03). |
| **M6 — P0: Mission 1 + trust** | B (live board), A (health) | `gold.live_board`, `gold.pipeline_health`, published via [I4](ARCHITECTURE.md#i4--gold--dashboard-publication) | LB and DQ acceptance checks pass: a closed or stale station is never "empty"; stopping the collector lowers freshness coverage; a station empty at the first poll says "start unknown". |
| **M7 — P0: Mission 3** | B | `gold.demand_profile`, `gold.lost_trips_station_day`, action queue | LT acceptance checks pass: 10 empty minutes at 12/h = 2; an interval crossing an hour uses both rates; reloading changes nothing; a station with no baseline shows "estimate unavailable". |
| **M7b — P1** | whoever is free first | `gold.top_routes`, `gold.rain_effect`, `gold.usage_monthly`; heat map from `demand_profile` | Started only after M6 and M7 pass; each passes its sanity check ([PRODUCT.md §14](PRODUCT.md#14-p1-and-p2-definitions-sanity-checks-and-talking-points)). |
| **M8 — Dashboard** | C | Streamlit per [PRODUCT.md §4](PRODUCT.md#4-dashboard-composition-and-actions) | Runs on live data with the collector running; reads published gold only; stopping the collector visibly degrades freshness. |
| **M9 — Runs anywhere** | A | README run section; `make up` starts everything | Someone who didn't build it clones the repo on their own laptop, runs `make up`, then `make status` reports fresh data and the dashboard shows it. |
| **M10 — Presentation** | C, everyone | 6–8 slides, demo script, backup screenshots | One timed rehearsal of 12 minutes or less. |

**Critical path:** M3 → M5 → M6 → M7 → M8 → M9, which is the P0 release.

### 4.3 If we fall behind — cut in this order

1. P2 (today vs usual, next-hour risk).
2. P1. The `demand_profile` heat map is the cheapest P1 item: its table is already built, the heat map is not.
3. Wet/dry weather groups in the baseline: use station × weekday × hour only.
4. Station linking by name and distance: keep `short_name` only (97.4% of trips).
5. Dashboard extras: keep the KPI row, map, action queue and health panel.

**Never cut:** the collector, the live board, freshness indicators, the clean-clone test.

### 4.4 Stretch goals (only after M9 passes)

- **Monitoring:** gaps in collection; an alert when a station stays empty too long.
- **CI:** ~~GitHub Actions running pytest and `dbt build` on sample data at each push.~~ **Done (Dec 5):** `.github/workflows/ci.yml` runs ruff, `dbt parse`, pytest (end-to-end pipeline and lost-trips unit tests on synthetic data), a gitleaks scan of the whole history, and a Docker build with a smoke test, on every push and every PR to `main`.
- **Access control:** who can read what in the dashboard.

## 5. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Collector stops (crash, laptop sleeps, Wi-Fi drops) | Holes in today's data | Docker `restart: unless-stopped`; disable sleep; fetch log shows gaps; run a second collector on another laptop as a backup |
| GBFS slow or down | Missing snapshots | Timeouts and retries; never crash the loop; the gap becomes `UNKNOWN`, never "empty" |
| A 1 GB month doesn't fit in RAM | Load fails | DuckDB streams CSV to Parquet month by month; never load trips into pandas |
| Dashboard reads during a build | Errors mid-demo | It reads published Parquet, never DuckDB (D13) |
| Time zone mistakes | Wrong hourly joins | D3, plus a test: weekday trips peak at 8 am and 5–6 pm New York time |
| Jury machine differs | Demo fails | Everything in Docker; clean-clone test in M9 |
| Key leaked | Access revoked | `.gitignore`, and check every commit for `private_key` |

## 6. Presentation (M10)

The brief asks for four parts; each maps to a document.

1. **Architecture:** the overview diagram and the reason for each component ([ARCHITECTURE.md](ARCHITECTURE.md)).
2. **Data model:** what one row of each main table is; how stations and time link the three sources ([DATA_MODEL.md §2](DATA_MODEL.md#2-how-the-three-sources-connect)).
3. **Live demo:** the live board on today's data; one station's shortage timeline and its lost-trips calculation; reload the same data and show nothing changes.
4. **Trade-offs:**
   - **With one more week:** object storage instead of a local disk; an orchestrator (Dagster) with backfills; a weather- and season-adjusted demand model; real departures from a trip feed instead of snapshot drops.
   - **What breaks first in production:** one collector on one machine; local disk growth; the single DuckDB writer; the lost-trips estimate is a lower bound at stations that are often empty.

Talking points (station A vs B example, caveats): [PRODUCT.md §14.5](PRODUCT.md#145-talking-points-for-the-jury).
