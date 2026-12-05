# Bike Share Platform — Milestone Plan

Event: **December 8, 2026**, 6 hours of build, then a 10–15 minute jury presentation.
Each milestone below has **one clear output** and a **done-when check** that anyone on the team can verify.

## 1. What the jury rewards (from the brief)

| They ask for | What it means for us |
|---|---|
| "A system you can explain and defend" | Few components, each with a reason. Every table has a one-sentence grain. |
| "Works on our machines" | `git clone` + README + `docker compose up`. Tested on a laptop that didn't build it. |
| "A few missions done well beat four done halfway" | Missions 1 → 2 → 3 in order; 4 only if time is left. |
| "Live demo with data collected today" | The collector starts in the first 30 minutes and never stops. |
| "Keep what you receive as you received it" | Raw payloads land on disk untouched, before any processing. |
| "Your loads will run more than once" | Every load is idempotent: running it twice gives the same tables. |
| "Expect things to go wrong" | Retries, a fetch log, auto-restart, and a freshness panel on the dashboard. |

## 2. Ground rules

1. **Confirm with the organizers** whether code written before December 8 is allowed. The brief says the team builds the platform "in 6 hours". Until they confirm, preparation means design, docs, environment and throwaway spikes outside the repo.
2. **The collector starts first, whatever else is late.** Live data lost in the morning can't be recovered.
3. **Code freeze at T+5:15.** The last 45 minutes are for the fresh-clone test and the presentation.
4. **Nothing reads raw sources except the loaders.** The dashboard reads published gold tables only.
5. **The key never enters git.** It stays in `secrets/`, which is ignored.

## 3. Design documents (M0)

| Document | Contents |
|---|---|
| [PRODUCT.md](PRODUCT.md) | **Product contract:** product question, KPIs (LB, LT, DQ, DP, UT) with user stories, P0/P1/P2 scope, dashboard layout, acceptance checks |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, cadence, storage layout, **decision log D1–D18**, open questions for M2 |
| [DATA_MODEL.md](DATA_MODEL.md) | How the three sources connect, lineage, every table with its grain and keys |
| [MISSIONS.md](MISSIONS.md) | Exact formula, output, sanity check and caveats for missions 1–4, plus our own mission 5 |

## 4. Milestones

### Before the event

| ID | When | Output | Done when |
|---|---|---|---|
| **M0 — Design frozen** | Dec 5–6 | `docs/PRODUCT.md` (KPIs, scope, acceptance checks), `docs/ARCHITECTURE.md` (diagram + decision log D1–D18), `docs/DATA_MODEL.md` (every table, grain, source, keys), `docs/MISSIONS.md` (each metric's exact formula and its caveats) | Every teammate can say, without notes, what one row of each silver and gold table is and how lost trips are computed. |
| **M1 — Environment on every laptop** | Dec 6–7 | Each teammate has the repo, `uv sync`, the key in `secrets/`, and Docker working | `uv run python ingestion/check_sources.py` shows 3 × OK on every laptop. |
| **M2 — Spikes (throwaway, outside the repo)** | Dec 7 | One page of measured numbers: time and size to convert the largest month (Jun, 1 GB zip) to Parquet; snapshot size per minute; RAM peak | Open questions 1–5 in ARCHITECTURE.md answered with numbers; decisions D5, D7, D11 and D16 confirmed or changed. |
| **M2b — Roles and rehearsal** | Dec 7 | Named owner per day-of milestone, plus a written 6-hour timeline | Everyone knows their first 30 minutes on the day by heart. |

### On the day (T = start of the build)

| ID | When | Owner | Output | Done when |
|---|---|---|---|---|
| **M3 — Live collection running** | T+0:00 → 0:30 | Ingestion | Collector in Docker, raw GBFS files every minute, fetch log (time, feed, status, delay) | 10 consecutive snapshots on disk; `docker kill` on it → it restarts on its own; no gap over 2 minutes. |
| **M4 — Batch loads** | T+0:15 → 1:30 | Ingestion | Trip loader (all 10 months, or 3 first and the rest in the background) and weather loader (hourly, Jan 1 → today + forecast) | Running each loader twice gives identical row counts. |
| **M5 — Silver model** | T+1:00 → 2:30 | Modeling | dbt bronze sources + silver tables with tests (unique, not null, accepted values, relationships) | `dbt build` passes; link rate trips → stations ≥ 97% is shown as a test result. |
| **M6 — P0: Mission 1 + trust KPIs** | T+2:00 → 3:15 | Analytics | `gold.live_board` (LB-01–03), `gold.pipeline_health` (DQ-01–04) | PRODUCT.md acceptance checks for LB and DQ pass as tests: a closed or stale station is never "empty"; stopping the collector lowers freshness coverage; a station already empty at the first poll is labelled "start unknown". |
| **M7 — P0: Mission 3 (showpiece)** | T+2:45 → 4:00 | Analytics | `gold.demand_profile` (baseline), `gold.lost_trips_station_day` (LT-01), action queue (LT-02) | LT acceptance checks pass as tests: 10 empty minutes at 12/h = 2; an interval crossing an hour uses both rates; reloading the same inputs changes nothing; a station with no baseline shows "estimate unavailable". |
| **M7b — P1: Missions 2 and 4a** | T+4:00 → 4:45 | Analytics | `gold.top_routes`, `gold.rain_effect` (hourly), `gold.usage_monthly`; the baseline doubles as the Mission 2 heat map | Only started once M6 and M7 pass. Each gold table answers its question in one query and passes its sanity check. |
| **M8 — Dashboard** | T+3:30 → 4:45 | Dashboard | Streamlit: one page per mission + a data-freshness panel (age of each source) | Runs against live data while the collector is running; reads published gold tables only. |
| **M9 — Runs anywhere** | T+4:45 → 5:15 | Ingestion | README quickstart; `docker compose up` brings up everything | A teammate who didn't build it clones the repo on their laptop and sees the dashboard. |
| **M10 — Presentation** | T+5:15 → 6:00 | Everyone | 6–8 slides: architecture, data model, demo script, trade-offs | One timed rehearsal at 12 minutes or less. |

The milestones overlap on purpose so that 3–4 people work in parallel. The critical path is **M3 → M5 → M6 → M7 → M8 → M9**: the P0 release (Missions 1 and 3 with trust KPIs). M7b and the stretch goals only add to it.

### Stretch goals (only after M9 passes)

- **Data quality:** dbt tests that fail loudly on missing stations, impossible durations and duplicates.
- **Monitoring:** gaps in collection; an alert when a station stays empty for more than X minutes.
- **CI:** GitHub Actions running `dbt build` on sample data at each push.

## 5. Suggested roles

| Role | Owns | Milestones |
|---|---|---|
| Ingestion & ops | collector, loaders, Docker, README | M3, M4, M9 |
| Modeling | dbt project, station link, tests | M5 |
| Analytics | metric definitions, gold tables | M6, M7 |
| Dashboard & story | Streamlit, slides, demo script | M8, M10 |

With 3 people, merge Analytics with Dashboard.

## 6. Risks and how we handle them

| Risk | Impact | Mitigation |
|---|---|---|
| Collector stops (crash, laptop sleeps, Wi-Fi drops) | Holes in today's data | Docker `restart: unless-stopped`; disable sleep; fetch log shows gaps; collect on two laptops as a backup |
| GBFS slow or down | Missing snapshots | Timeouts + retries; never crash the loop; mark the gap as "unknown", not "empty" |
| A 1 GB month doesn't fit in RAM | Load fails | DuckDB streams the CSV to Parquet month by month; never load into pandas |
| DuckDB file locked | Dashboard errors during the demo | One writer only; the dashboard opens read-only with a retry |
| Time zone mistakes | Wrong hourly joins | Decision D3 + a test: trip hours peak at 8 am and 5–6 pm NY time |
| Jury machine differs | Demo fails | Everything in Docker; fresh-clone test in M9 |
| Key leaked | Access revoked, bad impression | `.gitignore` + a pre-commit check for `private_key` |

## 7. Trade-offs to prepare for the jury (draft)

- **With one more week:** object storage instead of a local disk; an orchestrator (Dagster) with backfills; a weather-adjusted demand model; real departures from the trip feed instead of snapshot deltas.
- **What breaks first in production:** the single DuckDB file with one writer; one collector on one machine with no redundancy; a lost-trips estimate that underestimates demand at stations that are often empty.
