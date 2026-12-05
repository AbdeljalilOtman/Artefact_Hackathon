# loaders — trips and weather

**Owner:** A — Ingestion · **Milestone:** M4 (T+0:15 → 1:30)

- **Trip loader:** copies each month in `TRIP_MONTHS` from the bucket, converts every CSV part to all-text Parquet. Contract: [I2](../docs/ARCHITECTURE.md#i2--trip-loader--bronze-trip-files).
- **Weather loader:** archive from Jan 1 + forecast `past_days=7&forecast_days=2`, Central Park, GMT. Contract: [I3](../docs/ARCHITECTURE.md#i3--weather-loader--bronze-weather-files).
- Called by the scheduler; each can also run alone (`uv run python -m loaders.trips`, `… .weather`).
- **Done when:** running each loader twice gives identical files and row counts.
