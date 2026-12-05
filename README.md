# Citi Bike data platform (hackathon)

## Setup

Requires [uv](https://docs.astral.sh/uv/) (Python 3.12 is installed automatically).

```bash
uv sync
cp .env.example .env            # then set GCS_BUCKET
mkdir -p secrets && cp /path/to/gcs-key.json secrets/gcs-key.json
uv run python ingestion/check_sources.py
```

The service-account key lives in `secrets/`, which is git-ignored. Never commit it.

## Layout

| Folder        | Purpose                                      |
|---------------|----------------------------------------------|
| `ingestion/`  | Collectors: GBFS poller, trip loader, weather |
| `transform/`  | dbt project (DuckDB) — staging → marts       |
| `dashboard/`  | Streamlit app for the operations team        |
| `data/raw/`   | Raw payloads as received (git-ignored)       |
| `tests/`      | pytest                                       |

## Design docs

- [Milestone plan](docs/PLAN.md)
- [Architecture and decision log](docs/ARCHITECTURE.md)
- [Data model](docs/DATA_MODEL.md)
- [Mission definitions](docs/MISSIONS.md)
