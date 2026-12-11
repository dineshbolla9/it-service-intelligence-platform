"""Ingestion of customer incident exports (one row per incident) through a confirmed `MappingProfile`.

Guarantees match the event-log loader (`ingest.py`):
* files are fingerprinted (SHA-256) and a file already loaded is skipped;
* each file loads all-or-nothing inside one transaction;
* rows that break the contract go to `raw.quarantine_snapshots` with reasons, never to the main table;
* every loaded row carries lineage (file, hash, source line, run id, load time) and `meta.load_log`
  records each run.

`raw.incident_snapshots` is append-only: re-uploading a newer export adds rows, and the staging model
keeps the latest row per incident, so the history of what was loaded is never overwritten.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd

from itsi.download import sha256_of
from itsi.ingest import LoadResult, _already_loaded, _write_log, ensure_schema, run_sql
from itsi.mapping import CANONICAL_COLUMNS, MappingProfile, apply_mapping

log = logging.getLogger(__name__)

SNAPSHOT_SUFFIXES = {".csv", ".xlsx", ".parquet", ".json", ".jsonl"}

SNAPSHOT_DDL = """
CREATE SCHEMA IF NOT EXISTS raw;
CREATE TABLE IF NOT EXISTS raw.incident_snapshots (
    incident_id VARCHAR NOT NULL,
    state VARCHAR NOT NULL,
    opened_at TIMESTAMP NOT NULL,
    resolved_at TIMESTAMP,
    closed_at TIMESTAMP,
    first_response_at TIMESTAMP,
    updated_at TIMESTAMP,
    priority_code INTEGER NOT NULL,
    priority_label VARCHAR NOT NULL,
    assignment_group VARCHAR,
    assigned_to VARCHAR,
    category VARCHAR,
    subcategory VARCHAR,
    contact_type VARCHAR,
    closed_code VARCHAR,
    reassignment_count INTEGER,
    reopen_count INTEGER,
    sla_met BOOLEAN,
    _source_file VARCHAR NOT NULL,
    _source_sha256 VARCHAR NOT NULL,
    _source_row BIGINT NOT NULL,
    _run_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMP NOT NULL
);
CREATE TABLE IF NOT EXISTS raw.quarantine_snapshots (
    _source_file VARCHAR NOT NULL,
    _source_sha256 VARCHAR NOT NULL,
    _source_row BIGINT NOT NULL,
    _run_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMP NOT NULL,
    reasons VARCHAR NOT NULL,
    record_json VARCHAR NOT NULL
);
"""


def ensure_snapshot_schema(con: duckdb.DuckDBPyConnection) -> None:
    ensure_schema(con)  # meta.load_log and the event tables
    for statement in filter(str.strip, SNAPSHOT_DDL.split(";")):
        run_sql(con, statement)


def read_table_file(path: Path, timestamp_format: str = "ISO8601") -> pd.DataFrame:
    """Read CSV, Excel, Parquet or JSON as strings, preserving every value as written."""
    suffix = path.suffix.lower()
    if suffix not in SNAPSHOT_SUFFIXES:
        raise ValueError(f"unsupported file type {suffix!r}; expected one of {sorted(SNAPSHOT_SUFFIXES)}")
    if suffix == ".csv":
        df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding_errors="strict")
    elif suffix == ".xlsx":
        df = pd.read_excel(path, dtype=object, sheet_name=0)
    elif suffix == ".parquet":
        df = pd.read_parquet(path)
    else:
        df = pd.read_json(path, lines=suffix == ".jsonl", dtype=False)
    out_fmt = "%Y-%m-%dT%H:%M:%S" if timestamp_format == "ISO8601" else timestamp_format
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = df[col].dt.strftime(out_fmt)
        elif df[col].dtype == object:
            df[col] = df[col].map(lambda v: v.strftime(out_fmt) if isinstance(v, datetime) else v)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.astype("string").fillna("")
    df.index = pd.RangeIndex(len(df))
    return df


def ingest_snapshot_file(
    con: duckdb.DuckDBPyConnection,
    path: Path,
    profile: MappingProfile,
    force: bool = False,
    display_name: str | None = None,
) -> LoadResult:
    path = Path(path)
    ensure_snapshot_schema(con)
    sha = sha256_of(path)
    name = display_name or path.name
    run_id = uuid.uuid4().hex[:12]
    started = datetime.now(UTC).replace(tzinfo=None)
    result = LoadResult(run_id=run_id, source_file=name, source_sha256=sha, status="running")

    if not force and _already_loaded(con, sha):
        result.status = "skipped"
        result.detail = "file already loaded (same SHA-256)"
        _write_log(con, result, started)
        return result

    run_sql(con, "BEGIN TRANSACTION")
    try:
        raw = read_table_file(path, profile.timestamp_format)
        result.rows_read = len(raw)
        typed, issues = apply_mapping(raw, profile)
        invalid = issues.map(len) > 0
        loaded_at = datetime.now(UTC).replace(tzinfo=None)
        lineage = {"_source_file": name, "_source_sha256": sha, "_run_id": run_id, "_loaded_at": loaded_at}
        header_offset = 0 if path.suffix.lower() in {".parquet", ".json", ".jsonl"} else 2
        source_row = pd.Series(raw.index + header_offset, index=raw.index)

        if invalid.any():
            bad = raw.loc[invalid]
            quarantine = pd.DataFrame(
                {
                    **{k: [v] * len(bad) for k, v in lineage.items()},
                    "_source_row": source_row[invalid].to_numpy(),
                    "reasons": issues[invalid].map("; ".join).to_numpy(),
                    "record_json": [json.dumps(r, default=str) for r in bad.to_dict(orient="records")],
                }
            )
            con.register("q_df", quarantine)
            run_sql(
                con,
                "INSERT INTO raw.quarantine_snapshots "
                "SELECT _source_file, _source_sha256, _source_row, _run_id, _loaded_at, reasons, record_json FROM q_df",
            )
            con.unregister("q_df")
            result.rows_quarantined = int(invalid.sum())

        good = typed.loc[~invalid].copy()
        good["_source_row"] = source_row[~invalid]
        for k, v in lineage.items():
            good[k] = v
        cols = ", ".join([*CANONICAL_COLUMNS, "_source_file", "_source_sha256", "_source_row", "_run_id", "_loaded_at"])
        con.register("good_df", good)
        run_sql(con, f"INSERT INTO raw.incident_snapshots ({cols}) SELECT {cols} FROM good_df")  # noqa: S608
        con.unregister("good_df")
        result.rows_loaded = len(good)
        result.status = "success"
        _write_log(con, result, started)
        run_sql(con, "COMMIT")
        log.info("snapshot file ingested", extra=asdict(result))
    except Exception as exc:
        run_sql(con, "ROLLBACK")
        result.status = "failed"
        result.detail = f"{type(exc).__name__}: {exc}"
        _write_log(con, result, started)
        raise
    return result
