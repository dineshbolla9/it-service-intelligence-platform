import pandas as pd
import pytest

from itsi.schema import SOURCE_COLUMNS, coerce_types, validate_events

VALID = {
    "number": "INC0000001",
    "incident_state": "New",
    "active": "true",
    "reassignment_count": "0",
    "reopen_count": "0",
    "sys_mod_count": "0",
    "made_sla": "true",
    "caller_id": "Caller 1",
    "opened_by": "Opened by 1",
    "opened_at": "01/03/2016 09:00",
    "sys_created_by": "?",
    "sys_created_at": "?",
    "sys_updated_by": "Updated by 1",
    "sys_updated_at": "01/03/2016 09:05",
    "contact_type": "Phone",
    "location": "Location 1",
    "category": "Category 1",
    "subcategory": "Subcategory 1",
    "u_symptom": "?",
    "cmdb_ci": "?",
    "impact": "2 - Medium",
    "urgency": "2 - Medium",
    "priority": "3 - Moderate",
    "assignment_group": "Group 1",
    "assigned_to": "?",
    "knowledge": "false",
    "u_priority_confirmation": "false",
    "notify": "Do Not Notify",
    "problem_id": "?",
    "rfc": "?",
    "vendor": "?",
    "caused_by": "?",
    "closed_code": "code 1",
    "resolved_by": "?",
    "resolved_at": "01/03/2016 10:00",
    "closed_at": "06/03/2016 10:00",
}


def frame(*overrides: dict) -> pd.DataFrame:
    return pd.DataFrame([{**VALID, **o} for o in overrides]).astype("string")


def run(df: pd.DataFrame) -> pd.Series:
    typed, issues = coerce_types(df)
    return validate_events(typed, issues)


def test_valid_row_has_no_issues():
    assert run(frame({})).map(len).tolist() == [0]


def test_question_mark_is_treated_as_null():
    typed, _ = coerce_types(frame({}))
    assert typed.loc[0, "cmdb_ci"] is None
    assert pd.isna(typed.loc[0, "sys_created_at"])


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"incident_state": "-100"}, "incident_state: value not in allowed set"),
        ({"number": "INC12"}, "number: invalid format"),
        ({"active": "maybe"}, "active: not a boolean"),
        ({"reassignment_count": "two"}, "reassignment_count: not an integer"),
        ({"opened_at": "2016-03-01T09:00"}, "opened_at: unparseable timestamp"),
        ({"priority": "5 - Planning"}, "priority: value not in allowed set"),
        ({"reopen_count": "-1"}, "reopen_count"),
    ],
)
def test_invalid_values_are_reported(override, expected):
    issues = run(frame({}, override))
    assert issues[0] == []
    assert any(expected in msg for msg in issues[1]), issues[1]


def test_resolved_before_opened_is_rejected():
    issues = run(frame({"resolved_at": "28/02/2016 10:00"}))
    assert any("resolved_at before opened_at" in m or "resolved_after_opened" in m for m in issues[0])


def test_missing_column_raises():
    with pytest.raises(ValueError, match="missing required columns"):
        coerce_types(frame({}).drop(columns=["priority"]))


def test_all_source_columns_declared():
    assert len(SOURCE_COLUMNS) == 36 and len(set(SOURCE_COLUMNS)) == 36
