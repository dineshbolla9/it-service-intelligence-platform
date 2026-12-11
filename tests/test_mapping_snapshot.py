"""Customer export mapping, snapshot ingestion and the dbt snapshot path.

Uses a small synthetic export (written by the test) in a Jira-like layout, so
these tests do not depend on the public research dataset.
"""

from __future__ import annotations

import csv
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from itsi.config import Settings
from itsi.mapping import MappingProfile, apply_mapping, suggest_mapping, suggest_priority, suggest_state
from itsi.pipeline import run_dbt
from itsi.snapshot_ingest import ingest_snapshot_file, read_table_file

HEADER = ["Issue key", "Created", "Resolved", "Priority", "Status", "Team", "Assignee", "Within SLA"]
ROWS = [
    ["SUP-1", "03/02/2026 09:00", "03/02/2026 11:00", "P1 - Critical", "Closed", "Network", "ana", "yes"],
    ["SUP-2", "03/02/2026 10:00", "05/02/2026 10:00", "P2 - High", "Resolved", "Network", "ben", "no"],
    ["SUP-3", "04/02/2026 08:30", "", "P3 - Medium", "In Progress", "Desktop", "", ""],
    ["SUP-4", "05/02/2026 14:00", "06/02/2026 09:00", "P4 - Low", "Done", "Desktop", "cy", "yes"],
    ["SUP-5", "31/02/2026 14:00", "", "P3 - Medium", "Open", "Desktop", "", ""],  # impossible date
    ["SUP-6", "06/02/2026 14:00", "", "Whenever", "Open", "Desktop", "", ""],  # unmapped priority
    ["SUP-7", "07/02/2026 14:00", "06/02/2026 09:00", "P2 - High", "Closed", "Network", "", ""],  # resolved < opened
    ["SUP-8", "07/02/2026 15:00", "", "P2 - High", "Waiting for customer", "Network", "", ""],
    ["", "07/02/2026 16:00", "", "P2 - High", "Open", "Network", "", ""],  # missing id
]


def write_csv(path: Path, rows: list[list[str]]) -> Path:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    return path


@pytest.fixture
def export(tmp_path) -> Path:
    return write_csv(tmp_path / "jira_export.csv", ROWS)


def confirmed_profile(export: Path) -> MappingProfile:
    suggestion = suggest_mapping(read_table_file(export))
    draft = suggestion.profile_draft
    # The customer reviews the draft and maps the values the suggester could not.
    draft["state_values"]["Waiting for customer"] = "Awaiting"
    return MappingProfile(**draft)


def test_suggestion_maps_headers_values_and_flags_unknowns(export):
    s = suggest_mapping(read_table_file(export))
    cols = s.profile_draft["columns"]
    assert cols["incident_id"] == "Issue key"
    assert cols["opened_at"] == "Created"
    assert cols["resolved_at"] == "Resolved"
    assert cols["priority"] == "Priority"
    assert cols["state"] == "Status"
    assert cols["assignment_group"] == "Team"
    assert cols["assigned_to"] == "Assignee"
    assert cols["sla_met"] == "Within SLA"
    assert s.missing_required == []
    assert s.profile_draft["timestamp_format"] == "%d/%m/%Y %H:%M"
    assert s.profile_draft["priority_values"] == {"P2 - High": 2, "P3 - Medium": 3, "P1 - Critical": 1, "P4 - Low": 4}
    assert s.priority_values_unmapped == ["Whenever"]
    assert "Waiting for customer" in s.state_values_unmapped or s.profile_draft["state_values"].get("Waiting for customer") == "Awaiting"


def test_ambiguous_day_month_order_is_flagged():
    df = pd.DataFrame({"number": ["A"], "opened": ["03/02/2026 09:00"], "priority": ["1"], "state": ["New"]})
    s = suggest_mapping(df)
    assert s.timestamp_format_ambiguous is True


@pytest.mark.parametrize(
    ("value", "code"),
    [("1 - Critical", 1), ("P2", 2), ("Sev 3", 3), ("Highest", 1), ("Major", 2), ("Normal", 3), ("Minor", 4), ("whatever", None)],
)
def test_priority_suggestions(value, code):
    assert suggest_priority(value) == code


@pytest.mark.parametrize(
    ("value", "state"),
    [
        ("Open", "New"),
        ("In Progress", "Active"),
        ("On Hold", "Awaiting"),
        ("Solved", "Resolved"),
        ("Cancelled", "Closed"),
        ("Done", "Closed"),
        ("Mystery", None),
    ],
)
def test_state_suggestions(value, state):
    assert suggest_state(value) == state


def test_profile_validation():
    with pytest.raises(ValueError, match="required fields are not mapped"):
        MappingProfile(columns={"incident_id": "a"}, priority_values={"x": 1}, state_values={"y": "New"})
    with pytest.raises(ValueError, match="only one field"):
        MappingProfile(
            columns={"incident_id": "a", "opened_at": "a", "priority": "p", "state": "s"}, priority_values={"x": 1}, state_values={"y": "New"}
        )
    with pytest.raises(ValueError, match="1-4"):
        MappingProfile(
            columns={"incident_id": "a", "opened_at": "o", "priority": "p", "state": "s"}, priority_values={"x": 7}, state_values={"y": "New"}
        )


def test_apply_mapping_quarantines_with_reasons(export):
    typed, issues = apply_mapping(read_table_file(export), confirmed_profile(export))
    reasons = dict(zip(read_table_file(export)["Issue key"], issues, strict=True))
    assert reasons["SUP-1"] == [] and reasons["SUP-8"] == []
    assert any("unparseable timestamp" in r for r in reasons["SUP-5"])
    assert reasons["SUP-6"] == ["priority: value is not in the confirmed priority mapping"]
    assert reasons["SUP-7"] == ["resolved_at before opened_at"]
    assert reasons[""] == ["incident_id: missing required value"]
    ok = typed[issues.map(len) == 0].set_index("incident_id")
    assert ok.loc["SUP-1", "priority_label"] == "Critical"
    assert ok.loc["SUP-4", "state"] == "Closed"
    assert ok.loc["SUP-8", "state"] == "Awaiting"
    assert bool(ok.loc["SUP-2", "sla_met"]) is False
    assert pd.isna(ok.loc["SUP-3", "sla_met"])


def test_duplicate_ids_in_one_file_are_quarantined(tmp_path, export):
    dup = write_csv(tmp_path / "dup.csv", [ROWS[0], ROWS[0]])
    _, issues = apply_mapping(read_table_file(dup), confirmed_profile(export))
    assert all("appears more than once" in i[0] for i in issues)


def test_missing_mapped_column_fails_the_whole_file(tmp_path, export):
    df = read_table_file(export).drop(columns=["Priority"])
    with pytest.raises(ValueError, match="missing mapped columns"):
        apply_mapping(df, confirmed_profile(export))


def test_excel_export_reads_like_csv(tmp_path, export):
    xlsx = tmp_path / "export.xlsx"
    pd.read_csv(export, dtype=str, keep_default_na=False).to_excel(xlsx, index=False)
    typed_csv, issues_csv = apply_mapping(read_table_file(export), confirmed_profile(export))
    typed_x, issues_x = apply_mapping(read_table_file(xlsx), confirmed_profile(export))
    assert list(issues_csv) == list(issues_x)
    pd.testing.assert_frame_equal(typed_csv, typed_x)


def test_snapshot_ingestion_and_dbt_snapshot_mode(tmp_path, export):
    db = tmp_path / "warehouse.duckdb"
    profile = confirmed_profile(export)
    with duckdb.connect(str(db)) as con:
        r1 = ingest_snapshot_file(con, export, profile)
        assert (r1.status, r1.rows_read, r1.rows_loaded, r1.rows_quarantined) == ("success", 9, 5, 4)
        again = ingest_snapshot_file(con, export, profile)
        assert again.status == "skipped"
        # A later export updates SUP-3 (now resolved) - the newest row must win in staging.
        update = write_csv(
            tmp_path / "jira_export_2.csv", [["SUP-3", "04/02/2026 08:30", "04/02/2026 20:30", "P3 - Medium", "Resolved", "Desktop", "di", ""]]
        )
        assert ingest_snapshot_file(con, update, profile).rows_loaded == 1
        q = con.execute("select count(*) from raw.quarantine_snapshots").fetchall()[0][0]
        assert q == 4

    settings = Settings.from_env().__class__(**{**Settings.from_env().__dict__, "db_path": db})
    run_dbt(
        settings,
        dbt_vars={"source_format": "snapshot", "sla_mode": "targets", "sla_targets_hours": {"1": 4, "2": 24, "3": 24}},
        work_dir=tmp_path / "dbt",
    )
    with duckdb.connect(str(db), read_only=True) as con:
        fct = (
            con.execute(
                "select incident_id, final_state, is_resolved, resolution_hours, sla_met, assignment_group "
                "from marts.fct_incidents order by incident_id"
            )
            .fetchdf()
            .set_index("incident_id")
        )
        assert list(fct.index) == ["SUP-1", "SUP-2", "SUP-3", "SUP-4", "SUP-8"]
        assert fct.loc["SUP-1", "resolution_hours"] == 2.0 and bool(fct.loc["SUP-1", "sla_met"]) is True
        assert fct.loc["SUP-2", "resolution_hours"] == 48.0 and bool(fct.loc["SUP-2", "sla_met"]) is False
        assert fct.loc["SUP-3", "resolution_hours"] == 12.0 and bool(fct.loc["SUP-3", "sla_met"]) is True
        assert pd.isna(fct.loc["SUP-4", "sla_met"])  # P4 has no target: unknown, not assumed
        assert bool(fct.loc["SUP-8", "is_resolved"]) is False
        teams = con.execute("select assignment_group, incidents from marts.mart_team_performance order by 1").fetchall()
        assert teams == [("Desktop", 2), ("Network", 3)]
