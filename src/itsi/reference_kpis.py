"""Independent pandas implementation of the headline KPIs.

Used only for reconciliation: it reads the source CSV directly, applies the
same documented business definitions, and must agree with the dbt marts.
Two implementations in two languages agreeing is the evidence that the SQL
is correct.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from itsi.schema import INCIDENT_STATES, TIMESTAMP_FORMAT


def compute_reference_kpis(csv_path: Path) -> dict:
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    df = df[df["incident_state"].isin(INCIDENT_STATES)].copy()  # same rows the contract accepts
    for col in ["opened_at", "sys_updated_at", "resolved_at", "closed_at"]:
        df[col] = pd.to_datetime(df[col].replace("?", None), format=TIMESTAMP_FORMAT, errors="coerce")
    df["sys_mod_count"] = df["sys_mod_count"].astype(int)
    df = df.drop_duplicates(subset=["number", "sys_mod_count", "sys_updated_at"], keep="last")

    latest = df.sort_values(["number", "sys_updated_at", "sys_mod_count"]).groupby("number").tail(1)
    resolved = latest["incident_state"].isin(["Resolved", "Closed"])
    resolved_at = latest["resolved_at"].fillna(latest["closed_at"]).where(resolved)
    hours = (resolved_at - latest["opened_at"]).dt.total_seconds() / 3600

    first_response = df[df["incident_state"] != "New"].groupby("number")["sys_updated_at"].min()
    fr_hours = (first_response - latest.set_index("number")["opened_at"]).dt.total_seconds() / 3600

    made_sla = latest["made_sla"].str.lower() == "true"
    monthly = latest["opened_at"].dt.to_period("M").value_counts().sort_index()

    return {
        "total_incidents": len(latest),
        "resolved_incidents": int(resolved.sum()),
        "open_incidents": int((~resolved).sum()),
        "sla_compliance_rate": float(made_sla[resolved].mean()),
        "mttr_hours_mean": float(hours.mean()),
        "mttr_hours_median": float(hours.median()),
        "first_response_hours_median": float(fr_hours.median()),
        "opened_by_month": {str(k): int(v) for k, v in monthly.items()},
    }
