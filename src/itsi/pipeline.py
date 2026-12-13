"""Orchestration: transform with dbt, export marts, and read KPIs from the warehouse."""

from __future__ import annotations

import csv
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pandas as pd

from itsi.config import Settings

log = logging.getLogger(__name__)

MART_TABLES = [
    "fct_incidents",
    "dim_date",
    "mart_kpi_period",
    "mart_backlog_daily",
    "mart_team_performance",
    "mart_priority_category",
]


def _dbt_executable() -> str:
    candidate = Path(sys.executable).parent / "dbt"
    found = str(candidate) if candidate.exists() else shutil.which("dbt")
    if not found:
        raise FileNotFoundError("dbt executable not found; install requirements.txt")
    return found


def run_dbt(settings: Settings, command: str = "build", extra_args: list[str] | None = None) -> None:
    """Run a dbt command in a subprocess against the configured DuckDB file.

    A subprocess (rather than dbt's in-process runner) guarantees dbt's DuckDB
    connection is closed when it finishes, so readers can open the file.
    """
    args = [
        _dbt_executable(),
        command,
        "--no-use-colors",
        "--project-dir",
        str(settings.dbt_dir),
        "--profiles-dir",
        str(settings.dbt_dir),
        *(extra_args or []),
    ]
    env = {**os.environ, "ITSI_DB_PATH": str(settings.db_path)}
    log.info("running dbt", extra={"dbt_args": args[1:]})
    completed = subprocess.run(args, env=env, capture_output=True, text=True, check=False)  # noqa: S603 - fixed argv
    if completed.returncode != 0:
        tail = "\n".join(completed.stdout.splitlines()[-25:])
        raise RuntimeError(f"dbt {command} failed (exit {completed.returncode}):\n{tail}")
    summary = next((ln for ln in reversed(completed.stdout.splitlines()) if "Done." in ln), "")
    log.info("dbt finished", extra={"command": command, "summary": summary.strip()})


def export_marts(settings: Settings, fmt: str = "parquet") -> list[Path]:
    """Export mart tables (e.g. for Power BI) as Parquet or CSV files."""
    if fmt not in {"parquet", "csv"}:
        raise ValueError("fmt must be 'parquet' or 'csv'")
    settings.export_dir.mkdir(parents=True, exist_ok=True)
    written = []
    with duckdb.connect(str(settings.db_path), read_only=True) as con:
        for table in MART_TABLES:
            target = settings.export_dir / f"{table}.{fmt}"
            options = "(FORMAT parquet)" if fmt == "parquet" else "(HEADER, DELIMITER ',')"
            con.execute(f"COPY marts.{table} TO '{target}' {options}").fetchall()
            written.append(target)
    log.info("marts exported", extra={"format": fmt, "files": len(written), "dir": str(settings.export_dir)})
    return written


def headline_kpis(con: duckdb.DuckDBPyConnection, where: str = "true", params: list | None = None) -> dict:
    """Headline KPIs over fct_incidents, optionally filtered by a parameterised WHERE clause."""
    sql = f"""
        select
            count(*)                                                       as total_incidents,
            count(*) filter (where is_resolved)                            as resolved_incidents,
            count(*) filter (where is_open)                                as open_incidents,
            avg(case when is_resolved then cast(sla_met as integer) end)   as sla_compliance_rate,
            avg(resolution_hours)                                          as mttr_hours_mean,
            median(resolution_hours)                                       as mttr_hours_median,
            median(first_response_hours)                                   as first_response_hours_median,
            avg(cast(was_reopened as integer))                             as reopen_rate,
            avg(cast(was_reassigned as integer))                           as reassignment_rate,
            max(data_as_of)                                                as data_as_of
        from marts.fct_incidents
        where {where}
    """
    row = con.execute(sql, params or []).fetchdf().iloc[0]
    return row.to_dict()


def export_headline_kpis(settings: Settings, target: Path) -> Path:
    """Write one dashboard KPI summary row without modifying the warehouse."""
    with duckdb.connect(str(settings.db_path), read_only=True) as con:
        values = headline_kpis(con)
    with target.open("x", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(values))
        writer.writeheader()
        writer.writerow({key: "" if pd.isna(value) else value for key, value in values.items()})
    return target


def read_table(con: duckdb.DuckDBPyConnection, table: str) -> pd.DataFrame:
    if table not in MART_TABLES:
        raise ValueError(f"unknown mart table {table!r}")
    return con.execute(f"select * from marts.{table}").fetchdf()
