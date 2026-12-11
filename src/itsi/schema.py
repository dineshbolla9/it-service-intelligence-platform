"""Source contract for incident audit-log events.

The contract has two layers:

1. Type coercion (`coerce_types`): raw strings are converted to typed columns;
   any value that is present but cannot be parsed is recorded as a violation.
2. A Pandera schema (`EVENT_SCHEMA`) with value-level rules, run lazily so that
   every failing row and rule is reported, not just the first.

Rows with any violation are quarantined rather than loaded.
"""

from __future__ import annotations

import pandas as pd
import pandera.pandas as pa

NULL_TOKENS = ["?", ""]
TIMESTAMP_FORMAT = "%d/%m/%Y %H:%M"

STRING_COLUMNS = [
    "number",
    "incident_state",
    "caller_id",
    "opened_by",
    "sys_created_by",
    "sys_updated_by",
    "contact_type",
    "location",
    "category",
    "subcategory",
    "u_symptom",
    "cmdb_ci",
    "impact",
    "urgency",
    "priority",
    "assignment_group",
    "assigned_to",
    "notify",
    "problem_id",
    "rfc",
    "vendor",
    "caused_by",
    "closed_code",
    "resolved_by",
]
BOOL_COLUMNS = ["active", "made_sla", "knowledge", "u_priority_confirmation"]
INT_COLUMNS = ["reassignment_count", "reopen_count", "sys_mod_count"]
TIMESTAMP_COLUMNS = ["opened_at", "sys_created_at", "sys_updated_at", "resolved_at", "closed_at"]
SOURCE_COLUMNS = [
    "number",
    "incident_state",
    "active",
    "reassignment_count",
    "reopen_count",
    "sys_mod_count",
    "made_sla",
    "caller_id",
    "opened_by",
    "opened_at",
    "sys_created_by",
    "sys_created_at",
    "sys_updated_by",
    "sys_updated_at",
    "contact_type",
    "location",
    "category",
    "subcategory",
    "u_symptom",
    "cmdb_ci",
    "impact",
    "urgency",
    "priority",
    "assignment_group",
    "assigned_to",
    "knowledge",
    "u_priority_confirmation",
    "notify",
    "problem_id",
    "rfc",
    "vendor",
    "caused_by",
    "closed_code",
    "resolved_by",
    "resolved_at",
    "closed_at",
]

INCIDENT_STATES = [
    "New",
    "Active",
    "Awaiting User Info",
    "Awaiting Vendor",
    "Awaiting Problem",
    "Awaiting Evidence",
    "Resolved",
    "Closed",
]
PRIORITIES = ["1 - Critical", "2 - High", "3 - Moderate", "4 - Low"]
IMPACT_URGENCY = ["1 - High", "2 - Medium", "3 - Low"]

_BOOL_MAP = {"true": True, "false": False, "1": True, "0": False}


def coerce_types(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Convert raw string columns to typed columns.

    Returns the typed frame and a Series (same index) of lists of violation
    messages for values that were present but unparseable.
    """
    missing = [c for c in SOURCE_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"source is missing required columns: {missing}")

    df = raw[SOURCE_COLUMNS].copy()
    for col in SOURCE_COLUMNS:
        df[col] = df[col].astype("string").str.strip().replace(NULL_TOKENS, pd.NA)

    problems: dict[int, list[str]] = {}

    def flag(mask: pd.Series, message: str) -> None:
        for idx in mask[mask].index:
            problems.setdefault(idx, []).append(message)

    for col in BOOL_COLUMNS:
        mapped = df[col].str.lower().map(_BOOL_MAP)
        flag(df[col].notna() & mapped.isna(), f"{col}: not a boolean")
        df[col] = mapped.astype("boolean")

    for col in INT_COLUMNS:
        parsed = pd.to_numeric(df[col], errors="coerce")
        flag(df[col].notna() & parsed.isna(), f"{col}: not an integer")
        df[col] = parsed.astype("Int64")

    for col in TIMESTAMP_COLUMNS:
        parsed = pd.to_datetime(df[col], format=TIMESTAMP_FORMAT, errors="coerce")
        flag(df[col].notna() & parsed.isna(), f"{col}: unparseable timestamp")
        df[col] = parsed.astype("datetime64[us]")

    for col in STRING_COLUMNS:
        df[col] = df[col].astype(object).where(df[col].notna(), None)

    issues = pd.Series([problems.get(i, []) for i in df.index], index=df.index, dtype=object)
    return df, issues


EVENT_SCHEMA = pa.DataFrameSchema(
    {
        "number": pa.Column(str, pa.Check.str_matches(r"^INC\d{7}$"), nullable=False),
        "incident_state": pa.Column(str, pa.Check.isin(INCIDENT_STATES), nullable=False),
        "active": pa.Column("boolean", nullable=False),
        "reassignment_count": pa.Column("Int64", pa.Check.ge(0), nullable=False),
        "reopen_count": pa.Column("Int64", pa.Check.ge(0), nullable=False),
        "sys_mod_count": pa.Column("Int64", pa.Check.ge(0), nullable=False),
        "made_sla": pa.Column("boolean", nullable=False),
        "opened_at": pa.Column("datetime64[us]", nullable=False),
        "sys_updated_at": pa.Column("datetime64[us]", nullable=False),
        "priority": pa.Column(str, pa.Check.isin(PRIORITIES), nullable=False),
        "impact": pa.Column(str, pa.Check.isin(IMPACT_URGENCY), nullable=False),
        "urgency": pa.Column(str, pa.Check.isin(IMPACT_URGENCY), nullable=False),
    },
    checks=[
        pa.Check(
            lambda d: d["resolved_at"].isna() | (d["resolved_at"] >= d["opened_at"]),
            element_wise=False,
            error="resolved_at before opened_at",
            name="resolved_after_opened",
        ),
    ],
    strict=False,
    coerce=False,
)


def validate_events(typed: pd.DataFrame, issues: pd.Series) -> pd.Series:
    """Run the Pandera contract lazily and merge failures into `issues`."""
    issues = issues.copy()
    try:
        EVENT_SCHEMA.validate(typed, lazy=True)
    except pa.errors.SchemaErrors as exc:
        failures = exc.failure_cases
        failures = failures[failures["index"].notna()]
        for _, row in failures.iterrows():
            idx = int(row["index"])
            column = row["column"] if isinstance(row["column"], str) else "row"
            check = str(row["check"])
            if check.startswith("isin"):
                check = "value not in allowed set"
            elif check.startswith("str_matches"):
                check = "invalid format"
            elif check.startswith("not_nullable"):
                check = "missing required value"
            issues.at[idx] = [*issues.at[idx], f"{column}: {check}"]
    return issues.map(lambda v: sorted(set(v)))
