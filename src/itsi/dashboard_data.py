"""Filterable, parameterised queries used by the Streamlit dashboard.

Kept separate from the UI so that the queries are unit-tested. Filter values
are always passed as bound parameters, never interpolated into SQL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import duckdb
import pandas as pd

from itsi.pipeline import headline_kpis


@dataclass(frozen=True)
class Filters:
    start: date | None = None
    end: date | None = None
    priorities: tuple[str, ...] = field(default_factory=tuple)
    categories: tuple[str, ...] = field(default_factory=tuple)
    groups: tuple[str, ...] = field(default_factory=tuple)
    contact_types: tuple[str, ...] = field(default_factory=tuple)

    def where(self, alias: str = "") -> tuple[str, list]:
        p = f"{alias}." if alias else ""
        clauses, params = ["true"], []
        if self.start:
            clauses.append(f"{p}opened_date >= ?")
            params.append(self.start)
        if self.end:
            clauses.append(f"{p}opened_date <= ?")
            params.append(self.end)
        for column, values in (
            ("priority_label", self.priorities),
            ("category", self.categories),
            ("assignment_group", self.groups),
            ("contact_type", self.contact_types),
        ):
            if values:
                clauses.append(f"{p}{column} in ({', '.join('?' * len(values))})")
                params.extend(values)
        return " and ".join(clauses), params


def _df(con: duckdb.DuckDBPyConnection, sql: str, params: list) -> pd.DataFrame:
    return con.execute(sql, params).fetchdf()


def filter_options(con: duckdb.DuckDBPyConnection) -> dict:
    opts = {}
    for col in ("priority_label", "category", "assignment_group", "contact_type"):
        opts[col] = [r[0] for r in con.execute(f"select {col} from marts.fct_incidents group by 1 order by count(*) desc").fetchall()]
    lo, hi = con.execute("select min(opened_date), max(opened_date) from marts.fct_incidents").fetchone()
    opts["date_range"] = (lo, hi)
    return opts


def kpis(con: duckdb.DuckDBPyConnection, f: Filters) -> dict:
    where, params = f.where()
    return headline_kpis(con, where, params)


def trend(con: duckdb.DuckDBPyConnection, f: Filters, grain: str = "week") -> pd.DataFrame:
    if grain not in {"week", "month"}:
        raise ValueError("grain must be week or month")
    where, params = f.where()
    return _df(
        con,
        f"""
        with o as (
            select cast(date_trunc('{grain}', opened_at) as date) as period, count(*) as opened
            from marts.fct_incidents where {where} group by 1),
        r as (
            select cast(date_trunc('{grain}', resolved_at) as date) as period, count(*) as resolved,
                   avg(cast(sla_met as integer)) as sla_compliance, median(resolution_hours) as mttr_median
            from marts.fct_incidents where is_resolved and {where} group by 1)
        select period, coalesce(opened, 0) as opened, coalesce(resolved, 0) as resolved, sla_compliance, mttr_median
        from o full join r using (period) order by period
    """,
        params + params,
    )


def sla_by(con: duckdb.DuckDBPyConnection, f: Filters, dimension: str) -> pd.DataFrame:
    allowed = {"priority_label", "category", "assignment_group", "contact_type", "reassignment_bucket"}
    if dimension not in allowed:
        raise ValueError(f"dimension must be one of {sorted(allowed)}")
    expr = (
        "case when reassignment_count >= 5 then '5+' else cast(reassignment_count as varchar) end"
        if dimension == "reassignment_bucket"
        else dimension
    )
    where, params = f.where()
    return _df(
        con,
        f"""
        select {expr} as segment, count(*) as incidents,
               avg(cast(sla_met as integer)) as sla_compliance,
               count(*) filter (where not sla_met) as sla_breaches,
               median(resolution_hours) as mttr_median
        from marts.fct_incidents where is_resolved and {where}
        group by 1 order by incidents desc
    """,
        params,
    )


def resolution_distribution(con: duckdb.DuckDBPyConnection, f: Filters) -> pd.DataFrame:
    where, params = f.where()
    return _df(
        con,
        f"""
        select resolution_band, count(*) as incidents
        from marts.fct_incidents where {where} group by 1 order by 1
    """,
        params,
    )


def backlog_daily(con: duckdb.DuckDBPyConnection, f: Filters) -> pd.DataFrame:
    where, params = f.where("i")
    return _df(
        con,
        f"""
        select d.date_day,
               count(i.incident_id) as open_backlog,
               count(i.incident_id) filter (where date_diff('day', i.opened_at, d.date_day + 1) > 30) as aged_over_30_days
        from marts.dim_date d
        left join marts.fct_incidents i
          on i.opened_at < d.date_day + interval 1 day
         and (i.resolved_at is null or i.resolved_at >= d.date_day + interval 1 day)
         and {where}
        group by 1 order by 1
    """,
        params,
    )


def priority_category_matrix(con: duckdb.DuckDBPyConnection, f: Filters, top_n: int = 12) -> pd.DataFrame:
    where, params = f.where()
    return _df(
        con,
        f"""
        with top as (
            select category from marts.fct_incidents where {where}
            group by 1 order by count(*) desc limit {int(top_n)})
        select priority_code, priority_label, category, count(*) as incidents,
               avg(cast(sla_met as integer)) as sla_compliance
        from marts.fct_incidents
        where {where} and category in (select category from top)
        group by 1, 2, 3
    """,
        params + params,
    )


def team_table(con: duckdb.DuckDBPyConnection, f: Filters, min_incidents: int = 50) -> pd.DataFrame:
    where, params = f.where()
    return _df(
        con,
        f"""
        select assignment_group as team, count(*) as incidents,
               avg(cast(sla_met as integer)) as sla_compliance,
               median(resolution_hours) as mttr_median_hours,
               median(first_response_hours) as first_response_median_hours,
               avg(reassignment_count) as avg_reassignments,
               avg(cast(was_reopened as integer)) as reopen_rate
        from marts.fct_incidents where {where}
        group by 1 having count(*) >= ?
        order by incidents desc
    """,
        [*params, min_incidents],
    )


def pipeline_health(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, pd.DataFrame]:
    loads = con.execute("""
        select run_id, source_file, status, rows_read, rows_loaded, rows_quarantined, rows_duplicate,
               started_at, finished_at
        from meta.load_log order by started_at desc limit 50
    """).fetchdf()
    quarantine = con.execute("""
        select reasons, count(*) as rows, min(_source_row) as first_source_row, any_value(_source_file) as source_file
        from raw.quarantine_events group by 1 order by rows desc
    """).fetchdf()
    return loads, quarantine
