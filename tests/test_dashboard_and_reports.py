import json
from pathlib import Path

import duckdb
import pytest
from streamlit.testing.v1 import AppTest

from itsi import dashboard_data as q
from itsi.insights import write_insights
from itsi.pipeline import MART_TABLES, export_marts

APP = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"


@pytest.fixture
def con(built_settings):
    with duckdb.connect(str(built_settings.db_path), read_only=True) as c:
        yield c


def test_filters_are_parameterised():
    where, params = q.Filters(priorities=("High", "Critical"), groups=("Group 1'; drop table x;--",)).where()
    assert "drop table" not in where
    assert params == ["High", "Critical", "Group 1'; drop table x;--"]


def test_priority_filters_partition_total(con):
    total = q.kpis(con, q.Filters())["total_incidents"]
    parts = sum(q.kpis(con, q.Filters(priorities=(p,)))["total_incidents"] for p in q.filter_options(con)["priority_label"])
    assert parts == total


def test_query_functions_return_data(con):
    f = q.Filters()
    assert not q.trend(con, f, "week").empty
    assert not q.trend(con, f, "month").empty
    assert q.sla_by(con, f, "priority_label")["sla_compliance"].between(0, 1).all()
    assert q.resolution_distribution(con, f)["incidents"].sum() == q.kpis(con, f)["total_incidents"]
    assert (q.backlog_daily(con, f)["open_backlog"] >= 0).all()
    assert not q.priority_category_matrix(con, f).empty
    assert not q.team_table(con, f, min_incidents=1).empty


def test_unfiltered_backlog_matches_dbt_mart(con):
    ours = q.backlog_daily(con, q.Filters()).set_index("date_day")["open_backlog"]
    mart = con.execute("select date_day, open_backlog from marts.mart_backlog_daily").fetchdf().set_index("date_day")
    assert (ours == mart["open_backlog"].reindex(ours.index)).all()


@pytest.mark.parametrize("bad", ["priority; drop", "week"])
def test_invalid_dimensions_rejected(con, bad):
    with pytest.raises(ValueError):
        q.sla_by(con, q.Filters(), bad)


def test_insights_report_is_generated_from_data(built_settings):
    md = write_insights(built_settings)
    payload = json.loads((built_settings.reports_dir / "insights.json").read_text())
    assert len(payload["findings"]) == 3
    assert all(f["evidence"] and f["recommendation"] for f in payload["findings"])
    text = md.read_text()
    assert "## Recommendations" in text and "## Caveats" in text
    assert f"{int(payload['kpis']['total_incidents']):,}" in text


@pytest.mark.parametrize("fmt", ["parquet", "csv"])
def test_export_for_power_bi(built_settings, fmt):
    files = export_marts(built_settings, fmt)
    assert sorted(p.stem for p in files) == sorted(MART_TABLES)
    assert all(p.stat().st_size > 0 for p in files)


def test_streamlit_app_renders_all_tabs(built_settings, monkeypatch):
    monkeypatch.setenv("ITSI_DB_PATH", str(built_settings.db_path))
    monkeypatch.setenv("ITSI_REPORTS_DIR", str(built_settings.reports_dir))
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]
    assert len(at.tabs) == 7
    labels = [m.label for m in at.metric]
    assert "SLA compliance" in labels


def test_streamlit_app_handles_empty_filter(built_settings, monkeypatch):
    monkeypatch.setenv("ITSI_DB_PATH", str(built_settings.db_path))
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    at.multiselect[0].select("Critical").run()
    assert not at.exception


def test_kpi_summary_csv_matches_headline_kpis(built_settings, tmp_path, monkeypatch):
    """`itsi kpis` writes the same numbers the dashboard shows (issue #2)."""
    import duckdb
    import pandas as pd

    from itsi.cli import main
    from itsi.pipeline import KPI_DESCRIPTIONS, headline_kpis

    out = tmp_path / "kpis.csv"
    monkeypatch.setenv("ITSI_DB_PATH", str(built_settings.db_path))
    assert main(["kpis", "--output", str(out)]) == 0

    csv = pd.read_csv(out, dtype={"value": str}).set_index("metric")
    assert list(csv.columns) == ["value", "description"]
    with duckdb.connect(str(built_settings.db_path), read_only=True) as con:
        expected = headline_kpis(con)
    assert list(csv.index) == list(expected)
    assert set(csv.index) == set(KPI_DESCRIPTIONS)
    assert int(csv.at["total_incidents", "value"]) == int(expected["total_incidents"])
    assert float(csv.at["sla_compliance_rate", "value"]) == pytest.approx(float(expected["sla_compliance_rate"]))
    assert float(csv.at["mttr_hours_median", "value"]) == pytest.approx(float(expected["mttr_hours_median"]))
    assert csv["description"].notna().all()


def test_kpi_summary_default_path(built_settings):
    from itsi.pipeline import write_kpi_summary

    path = write_kpi_summary(built_settings)
    assert path == built_settings.export_dir / "kpi_summary.csv" and path.stat().st_size > 0
