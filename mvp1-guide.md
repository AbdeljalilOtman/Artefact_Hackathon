# BikeOps MVP 1 guide

The live board shows which NYC Citi Bike stations are empty or full and how long each shortage has been observed. The **Lost trips** view (Mission 3) estimates the trips probably lost today; the estimate needs the trip history, so a Google Cloud key.

## Start the live board

1. Open Docker Desktop and wait for the Docker engine to start.
2. In a terminal at the project root, run:

   ```powershell
   docker compose up --build -d collector scheduler dashboard
   ```

   With `make` installed, `make up` does the same for all four services (`docker compose up --build -d`) and prints the dashboard URL.

3. Open [http://localhost:8501](http://localhost:8501). After the first image build finishes, allow about 1 minute for the first publication.

These three services use the public Citi Bike feed. Default settings work without a `.env` file or a Google Cloud key.

## Check that it works

```powershell
docker compose ps
docker compose logs -f collector scheduler
```

The collector should log `station_status new` as snapshots arrive. The scheduler should log `published` once dbt finishes and the output is ready. Press `Ctrl+C` to leave the log view. The services keep running in the background.

On the dashboard, check the **Empty · LB-01** and **Full · LB-02** tiles. The **Action queue** shows the station, its bike and dock counts, and the duration under **For (min)**. Check that the **Data age** tile in the KPI row at the top stays low and, in **Data health**, that the publication ID advances. If the board stays on “No publication yet,” check the collector and scheduler logs above.

## Stop and start again

```powershell
docker compose down
```

This stops and removes the app containers and keeps the collected data. To start again, rerun the command in [Start the live board](#start-the-live-board). Closing the browser leaves the services running. Any time the collector is stopped creates a gap in the live observations.

## Where the data is stored

Docker keeps the data in a named volume declared as `bikeops-data` in [docker-compose.yml](docker-compose.yml). Each service sees it at `/app/data` inside its container.

| Path inside the container | What it contains |
| --- | --- |
| `/app/data/raw/gbfs/` | Original Citi Bike snapshots as compressed JSON and the `_fetch_log.jsonl` fetch log. |
| `/app/data/raw/trips/` and `/app/data/raw/weather/` | Trip ZIPs and their Parquet copies, plus weather responses, when the batch loaders run. |
| `/app/data/warehouse.duckdb` | The local database where dbt organizes the raw data and builds the live board. |
| `/app/data/published/` | Results for Streamlit. `current.json` points to the latest completed run, which includes `live_board`, `pipeline_health`, `lost_trips_station_day`, `lost_trips_segment` and `station_interval` (`.parquet`), plus `demand_profile` once trips have loaded. |

To see which run the dashboard is reading, run this while the app is up:

```powershell
docker compose exec dashboard cat /app/data/published/current.json
```

## What runs the app

| Service | Where to look | What it does |
| --- | --- | --- |
| `collector` | [collector/gbfs.py](collector/gbfs.py) | Polls the Citi Bike feed about once a minute and saves the snapshots. Compose runs `python -m collector`. |
| `scheduler` | [scheduler/pipeline.py](scheduler/pipeline.py) and [dbt/models/](dbt/models/) | Reads the saved snapshots, runs `dbt build`, and publishes the live board. Compose runs `python -m scheduler`. |
| `dashboard` | [dashboard/app.py](dashboard/app.py) | Reads the published results and displays them in Streamlit. |
| `loaders` | [loaders/](loaders/) | Downloads weather and, with a Google Cloud key, historical trips. Compose runs `python -m loaders`. |

To start all four services, run `docker compose up --build -d`. For historical trips, put the team’s key at `secrets/gcs-key.json` and keep it out of Git. [scripts/check_sources.py](scripts/check_sources.py) is a separate connectivity check for Citi Bike, weather, and the trips bucket. See [README.md](README.md#setup) for how to run it.
