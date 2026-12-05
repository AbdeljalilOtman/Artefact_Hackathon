# BikeOps — Citi Bike operations platform

[![CI](https://github.com/AbdeljalilOtman/Artifact_Hackathon/actions/workflows/ci.yml/badge.svg)](https://github.com/AbdeljalilOtman/Artifact_Hackathon/actions/workflows/ci.yml)

> **Product question:** with limited trucks and staff, which station problems should Citi Bike address first to help the most riders?

A small data platform for the Artefact Data Engineering hackathon (Dec 8, 2026, 6 hours). It collects Citi Bike's live station feed all day, joins it with the trip history and the weather, and shows the operations team which stations are empty or full right now and how many trips that probably cost today.

**Status (Dec 5):** P0 running end to end — all three sources land in `data/raw` as received, dbt builds bronze → silver → gold, and the dashboard shows **Mission 1 (live board)** and **Mission 3 (estimated lost trips today, action queue)**. Next: P1 (M7b) and the clean-clone test (M9). Progress by milestone: [PLAN.md §3.1](docs/PLAN.md#31-mvp-built-ahead-dec-5).

## Start here

Read in this order (about 30 minutes in total):

| # | Document | Answers | Read it if you… |
|---|---|---|---|
| 1 | this README | What is this, how do I set it up? | are on the team |
| 2 | [docs/PLAN.md](docs/PLAN.md) | Who builds what, when, and what "done" means | are on the team — **your role and first 30 minutes are there** |
| 3 | [docs/PRODUCT.md](docs/PRODUCT.md) | **What** we deliver: KPIs, user stories, formulas, acceptance checks | build gold tables or the dashboard |
| 4 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | **How** it runs: components, interfaces between them, config, decision log, verified source facts | build anything |
| 5 | [docs/DATA_MODEL.md](docs/DATA_MODEL.md) | Every table: what one row is, its key, its columns | write SQL |

Each component folder (`collector/`, `loaders/`, `scheduler/`, `dbt/`, `dashboard/`) has a short README with its owner, contract and done-when.

## What we build

| Priority | Scope | KPIs ([PRODUCT.md](docs/PRODUCT.md)) |
|---|---|---|
| **P0** — first working release | Mission 1 **Live board** (empty / full stations, for how long) and Mission 3 **Lost trips** (estimated unmet departures today, action queue), plus trust indicators | LB-01–03, LT-01–02, DQ-01–04 |
| **P1** — only after P0 passes its checks | Mission 2 **Demand patterns** (usual departures, busiest routes, rain effect) and Mission 4a **monthly usage** | DP-01–03, UT-01 |
| **P2** — if time is left | Today vs usual, next-hour shortage risk | LT-04 |

## Architecture in one picture

```mermaid
flowchart LR
  GBFS[GBFS live feed] --> COL[collector] --> RAW[(data/raw<br/>bronze files as received)]
  GCS[GCS trip zips] --> LOAD[loaders]
  OM[Open-Meteo] --> LOAD
  LOAD --> RAW
  RAW --> SCH[scheduler<br/>dbt build] --> WH[(DuckDB<br/>bronze → silver → gold)]
  SCH --> PUB[(published gold<br/>Parquet)] --> DASH[Streamlit]
```

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.12, managed with uv | The team knows it; good libraries for HTTP, GCS, Parquet |
| Storage and engine | DuckDB + Parquet files | No server, fast on a laptop, reads files directly |
| Transformations | dbt-duckdb | SQL models with tests, docs and lineage built in |
| Dashboard | Streamlit | Map, tables and charts in Python |
| Run anywhere | Docker Compose | One command on the jury's machine |

Details and the reasons behind each choice: [ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Repository layout

| Folder | Content | Owner |
|---|---|---|
| `collector/` | GBFS poller (always-on service) | A — Ingestion |
| `loaders/` | Trip and weather loaders (batch ingestion service) | A — Ingestion |
| `scheduler/` | Loop: dbt build → publish (calls no source) | A — Ingestion |
| `dbt/` | bronze → silver → gold models and tests | B — Modeling |
| `dashboard/` | Streamlit app | C — Product |
| `common/` | Shared settings read from `.env`, raw-file helpers, display formatting shared by the dashboard and `make status` | all |
| `scripts/` | Helpers: `check_sources.py`, `status.py` (for `make status`) | all |
| `tests/` | pytest | all |
| `docs/` | Plan, product contract, architecture, data model | all |
| `Makefile` | The commands below (`make` lists them) | A — Ingestion |
| `.streamlit/` | Dashboard theme (light and dark) | C — Product |
| `.github/` | CI workflow | all |
| `data/`, `secrets/` | Git-ignored: raw files, warehouse, publications; the GCS key | — |

## Setup

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12) and Docker.

```bash
uv sync
cp .env.example .env
mkdir -p secrets && cp /path/to/gcs-key.json secrets/gcs-key.json
uv run python scripts/check_sources.py      # OK for the GCS bucket, the GBFS feed and the weather API
uv run pytest                                # 28 tests: unit + end-to-end acceptance checks (about 20 s)
uv run --env-file .env dbt debug             # dbt connects to data/warehouse.duckdb
```

The same checks inside Docker:

```bash
docker compose build
docker compose run --rm --no-deps loaders python scripts/check_sources.py
```

The service-account key lives in `secrets/`, which git ignores. **Never commit it**, and never paste it in a chat or an issue.

## Run

```bash
make up
```

Then open the dashboard at `http://localhost:8501`. The first publication appears about 1 minute after start-up. The 4 default trip months (1.5 GB) download and convert in about 6 minutes; the next cycle then rebuilds the history tables (about a minute) and the lost-trip estimates appear. `make up` creates `.env` from `.env.example` when it is missing, and says so when `secrets/gcs-key.json` is absent (the live board and weather still work; the trip history is skipped).

| Command | Does |
|---|---|
| `make up` | Build and start the four services, then print the dashboard URL |
| `make status` | Services, latest publication, data age, data-health measures; exits 1 when nothing is published or the data is stale |
| `make logs` | Follow the logs (one service: `make logs s=scheduler`) |
| `make lint` | Ruff lint and format check, as in CI |
| `make test` | Lint, then pytest: CI's lint and test steps (CI also runs `dbt parse`, a gitleaks scan and the Docker build with a smoke test) |
| `make down` | Stop the services, keep the data |
| `make reset` | Delete all data (the `bikeops-data` volume, trips included) after confirmation |

`make` alone lists them. Each is a one-line wrapper: without `make` (Windows), run `docker compose up --build -d`, `docker compose logs -f`, `docker compose down` (`-v` to delete the data), and `docker compose exec dashboard python -m scripts.status`.

| Service | Does | Watch it |
|---|---|---|
| `collector` | Lands every GBFS snapshot in `data/raw/gbfs` (60 s) | `docker compose logs -f collector` |
| `loaders` | Lands trip zips (GCS) and weather (Open-Meteo) in `data/raw` | `docker compose logs -f loaders` |
| `scheduler` | `dbt build` over `data/raw`, then publishes gold (60 s) | `docker compose logs -f scheduler` |
| `dashboard` | Missions 1 and 3 on the latest publication: Map, Action queue, Lost trips, Data health | `http://localhost:8501` |

Without Docker, run each service in its own terminal with `uv run --env-file .env python -m collector` (or `loaders`, `scheduler`), then `uv run streamlit run dashboard/app.py`.

## Working rules

- One branch per milestone or task, merged into `main` through a pull request; keep PRs small.
- **CI must be green before merging** ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)): ruff, pytest with the dbt checks, a gitleaks secret scan of the whole history, and a Docker build with a smoke test. `make test` runs the lint and pytest steps locally.
- A change to a contract (interfaces I1–I4, table names, KPI formulas) updates the matching doc in the same PR.
- Only the collector and the loaders call the sources; the scheduler reads `data/raw` only; the dashboard reads published gold tables only.
