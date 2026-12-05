"""M1 smoke tests: the stack installs and every component package imports."""

import importlib
from pathlib import Path

import pytest

from common.settings import load_settings


@pytest.mark.parametrize(
    "module", ["common.settings", "collector.gbfs", "loaders.trips", "loaders.weather", "scheduler.pipeline"]
)
def test_component_imports(module):
    importlib.import_module(module)


def test_settings_defaults(monkeypatch):
    for var in ["GCS_BUCKET", "TRIP_MONTHS", "DATA_DIR", "TRANSFORM_INTERVAL_SECONDS"]:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("common.settings.load_dotenv", lambda: None)
    s = load_settings()
    assert s.trip_months == ("202601", "202602", "202603", "202610")
    assert s.warehouse_path == Path("data/warehouse.duckdb")
    assert s.published_dir == Path("data/published")
    assert s.transform_interval_seconds == 60


def test_stack_versions():
    import dbt.version
    import duckdb

    assert duckdb.__version__.startswith("2.")
    assert dbt.version.__version__.startswith("1.")
