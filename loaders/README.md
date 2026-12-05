# loaders — trips and weather

**Owner:** A — Ingestion · **Milestone:** M4 (T+0:15 → 1:30) · **Status:** built (Dec 5), code in `loaders/trips.py` and `loaders/weather.py`

- **Trip loader:** copies each month in `TRIP_MONTHS` from the bucket and **keeps the zip untouched** (one file per GCS generation, `crc32c` verified), then adds an all-text Parquet copy with the same row count. Contract: [I2](../docs/ARCHITECTURE.md#i2--trip-loader--bronze-trip-files).
- **Weather loader:** archive from Jan 1 + forecast `past_days=7&forecast_days=2`, Central Park, GMT. **Every response is saved as received**, a new file per fetch, with its request in the manifest. Contract: [I3](../docs/ARCHITECTURE.md#i3--weather-loader--bronze-weather-files).
- Run by the `loaders` service (`python -m loaders`), **before and apart from the scheduler** (D22): at start-up, full weather archive + forecast, then every trip month; every hour, recent weather; every day, both again (loaded months are skipped). Each can also run alone: `uv run python -m loaders.trips`, `uv run python -m loaders.weather [--full]`.
- The only service holding the GCS key. Without it, trips are skipped with a warning and everything else runs.
- Raw files are never modified or deleted ([retention rules](../docs/ARCHITECTURE.md#61-raw-data-retention--all-three-sources)).
- **Done when:** checksums match the manifests, Parquet and CSV row counts match, and a second run adds no trip files and no duplicate rows.
