"""Exercise the KPI CSV command without downloads or changes to the warehouse."""

from __future__ import annotations

import csv

import duckdb
import pytest

from itsi.cli import main
from itsi.reference_kpis import compute_reference_kpis


def test_cli_exports_headline_kpis_from_synthetic_mart(tmp_path, monkeypatch):
    db_path = tmp_path / "warehouse.duckdb"
    output = tmp_path / "summary.csv"
    with duckdb.connect(str(db_path)) as con:
        con.execute("CREATE SCHEMA marts")
        con.execute("""
            CREATE TABLE marts.fct_incidents AS
            SELECT true AS is_resolved, false AS is_open, true AS sla_met,
                   6.0 AS resolution_hours, NULL::DOUBLE AS first_response_hours,
                   false AS was_reopened, false AS was_reassigned,
                   TIMESTAMP '2025-01-02 12:00:00' AS data_as_of
            UNION ALL
            SELECT false, true, NULL, NULL, NULL, false, true,
                   TIMESTAMP '2025-01-03 12:00:00'
        """)
    monkeypatch.setenv("ITSI_DB_PATH", str(db_path))
    original = db_path.read_bytes()

    assert main(["export", "--kpi-summary", str(output)]) == 0
    with output.open(encoding="utf-8", newline="") as fp:
        rows = list(csv.DictReader(fp))
    assert rows == [
        {
            "total_incidents": "2",
            "resolved_incidents": "1",
            "open_incidents": "1",
            "sla_compliance_rate": "1.0",
            "mttr_hours_mean": "6.0",
            "mttr_hours_median": "6.0",
            "first_response_hours_median": "",
            "reopen_rate": "0.0",
            "reassignment_rate": "0.5",
            "data_as_of": "2025-01-03 12:00:00",
        }
    ]
    assert db_path.read_bytes() == original
    exported = output.read_bytes()
    assert main(["export", "--kpi-summary", str(output)]) == 1
    assert output.read_bytes() == exported


def test_cli_does_not_create_output_without_built_mart(tmp_path, monkeypatch):
    db_path = tmp_path / "warehouse.duckdb"
    output = tmp_path / "summary.csv"
    with duckdb.connect(str(db_path)) as con:
        con.execute("CREATE SCHEMA marts")
    monkeypatch.setenv("ITSI_DB_PATH", str(db_path))

    assert main(["export", "--kpi-summary", str(output)]) == 1
    assert not output.exists()


def test_cli_kpi_export_reconciles_with_committed_sample(tmp_path, monkeypatch, built_settings, fixture_csv):
    output = tmp_path / "summary.csv"
    monkeypatch.setenv("ITSI_DB_PATH", str(built_settings.db_path))
    assert main(["export", "--kpi-summary", str(output)]) == 0

    with output.open(encoding="utf-8", newline="") as fp:
        rows = list(csv.DictReader(fp))
    assert len(rows) == 1
    row = rows[0]
    reference = compute_reference_kpis(fixture_csv)

    for key in ("total_incidents", "resolved_incidents", "open_incidents"):
        assert int(row[key]) == reference[key], key
    assert float(row["sla_compliance_rate"]) == pytest.approx(reference["sla_compliance_rate"], abs=1e-9)
    for key in ("mttr_hours_mean", "mttr_hours_median", "first_response_hours_median"):
        assert float(row[key]) == pytest.approx(reference[key], abs=0.01), key
