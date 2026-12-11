"""KPI reconciliation: dbt marts (SQL) vs an independent pandas implementation."""

from pathlib import Path

import duckdb
import pytest

from itsi.config import Settings
from itsi.pipeline import headline_kpis
from itsi.reference_kpis import compute_reference_kpis

TOLERANCE_HOURS = 0.01  # dbt stores durations rounded to 2 decimal places


def assert_reconciles(db_path: Path, csv_path: Path) -> None:
    ref = compute_reference_kpis(csv_path)
    with duckdb.connect(str(db_path), read_only=True) as con:
        mart = headline_kpis(con)
        monthly = dict(
            con.execute(
                "select strftime(period_start, '%Y-%m'), incidents_opened from marts.mart_kpi_period "
                "where period_type = 'month' and incidents_opened > 0"
            ).fetchall()
        )

    for key in ("total_incidents", "resolved_incidents", "open_incidents"):
        assert int(mart[key]) == ref[key], key
    assert mart["sla_compliance_rate"] == pytest.approx(ref["sla_compliance_rate"], abs=1e-9)
    for key in ("mttr_hours_mean", "mttr_hours_median", "first_response_hours_median"):
        assert mart[key] == pytest.approx(ref[key], abs=TOLERANCE_HOURS), key
    assert monthly == ref["opened_by_month"]


def test_marts_reconcile_with_reference_on_sample(built_settings, fixture_csv):
    assert_reconciles(built_settings.db_path, fixture_csv)


@pytest.mark.full
def test_marts_reconcile_on_full_dataset():
    """Runs against the full warehouse built by `itsi run` (skipped when absent, e.g. in CI)."""
    s = Settings.from_env()
    csv = s.raw_dir / "incident_event_log.csv"
    if not (s.db_path.exists() and csv.exists()):
        pytest.skip("full dataset/warehouse not built; run `itsi run` first")
    assert_reconciles(s.db_path, csv)
