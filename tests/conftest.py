"""Shared fixtures: a warehouse built from the committed real-data sample.

`tests/fixtures/sample_incident_events.csv` holds every event of 423 incidents
taken from the UCI #498 extract (CC BY 4.0), deliberately including the
incidents with invalid states and duplicate keys.
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from itsi.config import Settings
from itsi.ingest import ingest_paths
from itsi.pipeline import run_dbt

FIXTURE = Path(__file__).parent / "fixtures" / "sample_incident_events.csv"


def make_settings(tmp: Path) -> Settings:
    base = Settings.from_env()
    return replace(
        base,
        db_path=tmp / "warehouse.duckdb",
        export_dir=tmp / "exports",
        reports_dir=tmp / "reports",
        batch_dir=tmp / "batches",
    )


@pytest.fixture(scope="session")
def built_settings(tmp_path_factory) -> Settings:
    tmp = tmp_path_factory.mktemp("warehouse")
    settings = make_settings(tmp)
    ingest_paths(settings.db_path, [FIXTURE])
    run_dbt(settings, "build")
    yield settings
    os.environ.pop("ITSI_DB_PATH", None)


@pytest.fixture
def fixture_csv() -> Path:
    return FIXTURE
