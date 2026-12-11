"""Customer column mapping onto the canonical incident snapshot contract.

Customers export incidents from different tools (ServiceNow, Jira Service
Management, Freshservice, spreadsheets) with different column names, date
formats and priority/status vocabularies. A `MappingProfile` records, for one
workspace, how a customer's export maps onto the canonical contract below.

`suggest_mapping` proposes a profile from the file's headers and values; the
customer reviews and confirms it before any data is loaded. Nothing is guessed
silently: values that do not match the confirmed profile are quarantined with
a reason, never coerced.
"""

from __future__ import annotations

import re
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field, field_validator, model_validator

State = Literal["New", "Active", "Awaiting", "Resolved", "Closed"]
STATES: tuple[str, ...] = ("New", "Active", "Awaiting", "Resolved", "Closed")
PRIORITY_LABELS = {1: "Critical", 2: "High", 3: "Moderate", 4: "Low"}

# canonical field -> (kind, required)
FIELDS: dict[str, tuple[str, bool]] = {
    "incident_id": ("string", True),
    "opened_at": ("timestamp", True),
    "priority": ("priority", True),
    "state": ("state", True),
    "resolved_at": ("timestamp", False),
    "closed_at": ("timestamp", False),
    "first_response_at": ("timestamp", False),
    "updated_at": ("timestamp", False),
    "assignment_group": ("string", False),
    "assigned_to": ("string", False),
    "category": ("string", False),
    "subcategory": ("string", False),
    "contact_type": ("string", False),
    "closed_code": ("string", False),
    "reassignment_count": ("int", False),
    "reopen_count": ("int", False),
    "sla_met": ("bool", False),
}
REQUIRED = [f for f, (_, req) in FIELDS.items() if req]
TIMESTAMP_FIELDS = [f for f, (k, _) in FIELDS.items() if k == "timestamp"]

TIMESTAMP_FORMATS = [
    "ISO8601",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d.%m.%Y %H:%M",
    "%d/%m/%Y",
    "%m/%d/%Y",
]

DEFAULT_NULLS = ["", "NULL", "null", "None", "N/A", "n/a", "NA", "?", "-"]
TRUE_VALUES = {"true", "yes", "y", "1", "met", "within sla"}
FALSE_VALUES = {"false", "no", "n", "0", "breached", "missed"}


class MappingProfile(BaseModel):
    """How one customer's export maps onto the canonical contract (confirmed by the customer)."""

    columns: dict[str, str] = Field(description="canonical field -> source column name")
    timestamp_format: str = "ISO8601"
    null_tokens: list[str] = Field(default_factory=lambda: list(DEFAULT_NULLS))
    priority_values: dict[str, int] = Field(default_factory=dict, description="source value -> 1..4")
    state_values: dict[str, State] = Field(default_factory=dict, description="source value -> canonical state")

    @field_validator("columns")
    @classmethod
    def _known_fields(cls, v: dict[str, str]) -> dict[str, str]:
        unknown = sorted(set(v) - set(FIELDS))
        if unknown:
            raise ValueError(f"unknown canonical fields: {unknown}")
        missing = [f for f in REQUIRED if not v.get(f)]
        if missing:
            raise ValueError(f"required fields are not mapped: {missing}")
        sources = [s for s in v.values() if s]
        if len(sources) != len(set(sources)):
            raise ValueError("each source column can be mapped to only one field")
        return {k: s for k, s in v.items() if s}

    @field_validator("timestamp_format")
    @classmethod
    def _fmt(cls, v: str) -> str:
        if v not in TIMESTAMP_FORMATS:
            raise ValueError(f"timestamp_format must be one of {TIMESTAMP_FORMATS}")
        return v

    @field_validator("priority_values")
    @classmethod
    def _prio(cls, v: dict[str, int]) -> dict[str, int]:
        bad = {k: p for k, p in v.items() if p not in PRIORITY_LABELS}
        if bad:
            raise ValueError(f"priority codes must be 1-4: {bad}")
        return v

    @model_validator(mode="after")
    def _value_maps(self) -> MappingProfile:
        if not self.priority_values:
            raise ValueError("priority_values must map at least one source value")
        if not self.state_values:
            raise ValueError("state_values must map at least one source value")
        return self


# ---- suggestion ---------------------------------------------------------------------------------

SYNONYMS: dict[str, list[str]] = {
    "incident_id": [
        "number",
        "incident id",
        "incident number",
        "ticket id",
        "ticket number",
        "ticket",
        "issue key",
        "key",
        "case number",
        "id",
        "request id",
    ],
    "opened_at": [
        "opened at",
        "opened",
        "created",
        "created at",
        "created date",
        "date created",
        "open date",
        "sys created at",
        "submit date",
        "reported date",
        "logged date",
    ],
    "resolved_at": ["resolved at", "resolved", "resolution date", "resolved date", "solved at", "date resolved"],
    "closed_at": ["closed at", "closed", "closed date", "date closed", "close date"],
    "first_response_at": ["first response at", "first response", "first responded at", "responded at", "first response date"],
    "updated_at": ["updated at", "updated", "sys updated at", "last updated", "modified", "last modified"],
    "priority": ["priority", "severity", "priority level"],
    "state": ["state", "status", "incident state", "ticket status"],
    "assignment_group": ["assignment group", "group", "team", "queue", "assigned group", "support group", "resolver group"],
    "assigned_to": ["assigned to", "assignee", "agent", "owner", "technician"],
    "category": ["category", "type", "incident type", "issue type"],
    "subcategory": ["subcategory", "sub category", "item"],
    "contact_type": ["contact type", "channel", "source", "origin"],
    "closed_code": ["closed code", "close code", "resolution code", "resolution"],
    "reassignment_count": ["reassignment count", "reassignments", "group changes"],
    "reopen_count": ["reopen count", "reopens", "reopened count"],
    "sla_met": ["made sla", "sla met", "within sla", "sla achieved", "resolution sla met"],
}

PRIORITY_WORDS = [
    (1, ("critical", "urgent", "highest", "blocker", "emergency", "p1")),
    (2, ("high", "major", "p2")),
    (3, ("moderate", "medium", "normal", "p3")),
    (4, ("low", "minor", "lowest", "trivial", "planning", "p4")),
]
STATE_WORDS = [
    ("Awaiting", ("awaiting", "on hold", "pending", "waiting", "hold")),
    ("Resolved", ("resolved", "solved", "fixed")),
    ("Closed", ("closed", "cancelled", "canceled", "done", "completed", "complete")),
    ("New", ("new", "open", "logged", "submitted", "registered")),
    ("Active", ("active", "in progress", "assigned", "work in progress", "wip", "investigating")),
]


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def suggest_priority(value: str) -> int | None:
    v = _norm(value)
    m = re.match(r"^(?:p|priority |sev |severity )?([1-4])\b", v)
    if m:
        return int(m.group(1))
    for code, words in PRIORITY_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", v) for w in words):
            return code
    return None


def suggest_state(value: str) -> str | None:
    v = _norm(value)
    for state, words in STATE_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", v) for w in words):
            return state
    return None


def _best_timestamp_format(values: pd.Series) -> tuple[str, float, bool]:
    """Return (format, share parsed, ambiguous). Ambiguous = day/month order cannot be told apart."""
    values = values.dropna().astype(str).str.strip()
    values = values[values != ""].head(2000)
    if values.empty:
        return "ISO8601", 0.0, False
    scores = []
    for fmt in TIMESTAMP_FORMATS:
        parsed = pd.to_datetime(values, format=fmt, errors="coerce")
        scores.append((float(parsed.notna().mean()), fmt))
    best_share = max(s for s, _ in scores)
    winners = [f for s, f in scores if s == best_share]
    best = winners[0]
    swapped = {"%d": "%m", "%m": "%d"}
    mirror = re.sub(r"%[dm]", lambda m: swapped[m.group(0)], best)
    ambiguous = best != mirror and mirror in winners
    return best, best_share, ambiguous


class Suggestion(BaseModel):
    profile_draft: dict
    unmapped_columns: list[str]
    missing_required: list[str]
    timestamp_parse_share: float
    timestamp_format_ambiguous: bool
    priority_values_unmapped: list[str]
    state_values_unmapped: list[str]
    sample_rows: list[dict]


def suggest_mapping(df: pd.DataFrame, max_distinct: int = 50) -> Suggestion:
    """Propose a mapping for the customer to review. Never applied without confirmation."""
    normed = {_norm(c): c for c in df.columns}
    columns: dict[str, str] = {}
    used: set[str] = set()
    for field, names in SYNONYMS.items():
        for name in [field.replace("_", " "), *names]:
            src = normed.get(name)
            if src and src not in used:
                columns[field] = src
                used.add(src)
                break

    def distinct(field: str) -> list[str]:
        if field not in columns:
            return []
        vals = df[columns[field]].astype(str).str.strip()
        vals = vals[~vals.isin(DEFAULT_NULLS)]
        return vals.value_counts().head(max_distinct).index.tolist()

    priority_values = {v: p for v in distinct("priority") if (p := suggest_priority(v)) is not None}
    state_values = {v: s for v in distinct("state") if (s := suggest_state(v)) is not None}
    fmt, share, ambiguous = _best_timestamp_format(df[columns["opened_at"]]) if "opened_at" in columns else ("ISO8601", 0.0, False)
    return Suggestion(
        profile_draft={
            "columns": columns,
            "timestamp_format": fmt,
            "null_tokens": list(DEFAULT_NULLS),
            "priority_values": priority_values,
            "state_values": state_values,
        },
        unmapped_columns=[c for c in df.columns if c not in used],
        missing_required=[f for f in REQUIRED if f not in columns],
        timestamp_parse_share=round(share, 4),
        timestamp_format_ambiguous=ambiguous,
        priority_values_unmapped=[v for v in distinct("priority") if v not in priority_values],
        state_values_unmapped=[v for v in distinct("state") if v not in state_values],
        sample_rows=df.head(5).astype(str).to_dict(orient="records"),
    )


# ---- application --------------------------------------------------------------------------------

CANONICAL_COLUMNS = [
    "incident_id",
    "state",
    "opened_at",
    "resolved_at",
    "closed_at",
    "first_response_at",
    "updated_at",
    "priority_code",
    "priority_label",
    "assignment_group",
    "assigned_to",
    "category",
    "subcategory",
    "contact_type",
    "closed_code",
    "reassignment_count",
    "reopen_count",
    "sla_met",
]


def apply_mapping(raw: pd.DataFrame, profile: MappingProfile) -> tuple[pd.DataFrame, pd.Series]:
    """Map and type a raw (all-string) frame. Returns (canonical frame, per-row list of issues)."""
    missing = [src for src in profile.columns.values() if src not in raw.columns]
    if missing:
        raise ValueError(f"the file is missing mapped columns: {missing}")

    nulls = set(profile.null_tokens)
    problems: dict[int, list[str]] = {}

    def flag(mask: pd.Series, message: str) -> None:
        for idx in mask[mask].index:
            problems.setdefault(idx, []).append(message)

    def source(field: str) -> pd.Series:
        if field not in profile.columns:
            return pd.Series(pd.NA, index=raw.index, dtype="string")
        s = raw[profile.columns[field]].astype("string").str.strip()
        return s.mask(s.isin(nulls))

    out = pd.DataFrame(index=raw.index)
    for field in REQUIRED:
        flag(source(field).isna(), f"{field}: missing required value")

    out["incident_id"] = source("incident_id")
    fmt = profile.timestamp_format
    for field in TIMESTAMP_FIELDS:
        s = source(field)
        parsed = pd.to_datetime(s, format=fmt, errors="coerce")
        if getattr(parsed.dt, "tz", None) is not None:
            parsed = parsed.dt.tz_convert("UTC").dt.tz_localize(None)
        flag(s.notna() & parsed.isna(), f"{field}: unparseable timestamp (expected {fmt})")
        out[field] = parsed.astype("datetime64[us]")

    prio = source("priority")
    code = prio.map(profile.priority_values)
    flag(prio.notna() & code.isna(), "priority: value is not in the confirmed priority mapping")
    out["priority_code"] = code.astype("Int64")
    out["priority_label"] = out["priority_code"].map(PRIORITY_LABELS).astype("string")

    state = source("state")
    mapped_state = state.map(profile.state_values)
    flag(state.notna() & mapped_state.isna(), "state: value is not in the confirmed state mapping")
    out["state"] = mapped_state.astype("string")

    for field in ("assignment_group", "assigned_to", "category", "subcategory", "contact_type", "closed_code"):
        out[field] = source(field)

    for field in ("reassignment_count", "reopen_count"):
        s = source(field)
        n = pd.to_numeric(s, errors="coerce")
        flag(s.notna() & (n.isna() | (n < 0) | (n % 1 != 0)), f"{field}: not a non-negative integer")
        out[field] = n.where(n >= 0).astype("Int64")

    s = source("sla_met").str.lower()
    b = s.map(lambda v: True if v in TRUE_VALUES else (False if v in FALSE_VALUES else pd.NA))
    flag(s.notna() & b.isna(), "sla_met: not a recognised yes/no value")
    out["sla_met"] = b.astype("boolean")

    flag(out["resolved_at"].notna() & out["opened_at"].notna() & (out["resolved_at"] < out["opened_at"]), "resolved_at before opened_at")
    flag(out["closed_at"].notna() & out["opened_at"].notna() & (out["closed_at"] < out["opened_at"]), "closed_at before opened_at")
    dup = out["incident_id"].notna() & out["incident_id"].duplicated(keep=False)
    flag(dup, "incident_id: appears more than once in this file")

    for col in (
        "incident_id",
        "state",
        "priority_label",
        "assignment_group",
        "assigned_to",
        "category",
        "subcategory",
        "contact_type",
        "closed_code",
    ):
        out[col] = out[col].astype(object).where(out[col].notna(), None)

    issues = pd.Series([sorted(set(problems.get(i, []))) for i in raw.index], index=raw.index, dtype=object)
    return out[CANONICAL_COLUMNS], issues
