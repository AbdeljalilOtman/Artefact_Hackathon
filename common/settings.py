"""Settings shared by every component, read once from the environment (.env).

Every variable is described in docs/ARCHITECTURE.md §8. Defaults match .env.example.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    gcs_bucket: str
    trip_months: tuple[str, ...]
    gbfs_index_url: str
    data_dir: Path
    business_timezone: str
    transform_interval_seconds: int

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def warehouse_path(self) -> Path:
        return self.data_dir / "warehouse.duckdb"

    @property
    def published_dir(self) -> Path:
        return self.data_dir / "published"


def load_settings() -> Settings:
    load_dotenv()
    env = os.environ.get
    return Settings(
        gcs_bucket=env("GCS_BUCKET", "dbtaquila-bikeshare-history"),
        trip_months=tuple(
            m.strip() for m in env("TRIP_MONTHS", "202601,202602,202603,202610").split(",") if m.strip()
        ),
        gbfs_index_url=env("GBFS_INDEX_URL", "https://gbfs.citibikenyc.com/gbfs/2.3/gbfs.json"),
        data_dir=Path(env("DATA_DIR", "data")),
        business_timezone=env("BUSINESS_TIMEZONE", "America/New_York"),
        transform_interval_seconds=int(env("TRANSFORM_INTERVAL_SECONDS", "60")),
    )
