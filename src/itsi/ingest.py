"""Validated, incremental, idempotent ingestion of incident events into DuckDB.

Design:
* Each source file is fingerprinted (SHA-256). A file that was already loaded
  successfully is skipped, so re-running the pipeline is safe.
* Rows are typed and validated against the source contract (`schema.py`).
  Invalid rows go to `raw.quarantine_events` with the reasons, never to the
  main table.
* Event-level de-duplication on (number, sys_mod_count, sys_updated_at) both
  within a file and against previously loaded data, so overlapping extracts
  (e.g. daily feeds that repeat yesterday's tail) load each event once.
* Every loaded row carries lineage columns: source file, file hash, source line
  number, run id and load timestamp. `meta.load_log` records each run.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd

from itsi.download import sha256_of
from itsi.schema import SOURCE_COLUMNS, TIMESTAMP_FORMAT, coerce_types, validate_events

log = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".csv", ".parquet", ".json", ".jsonl"}
EVENT_KEY = ["number", "sys_mod_count", "sys_updated_at"]

DDL = """
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS meta;
CREATE TABLE IF NOT EXISTS raw.incident_events (
    number VARCHAR NOT NULL,
    incident_state VARCHAR NOT NULL,
    active BOOLEAN,
    reassignment_count INTEGER,
    reopen_count INTEGER,
    sys_mod_count INTEGER NOT NULL,
    made_sla BOOLEAN,
    caller_id VARCHAR,
    opened_by VARCHAR,
    opened_at TIMESTAMP NOT NULL,
    sys_created_by VARCHAR,
    sys_created_at TIMESTAMP,
    sys_updated_by VARCHAR,
    sys_updated_at TIMESTAMP NOT NULL,
    contact_type VARCHAR,
    location VARCHAR,
    category VARCHAR,
    subcategory VARCHAR,
    u_symptom VARCHAR,
    cmdb_ci VARCHAR,
    impact VARCHAR,
    urgency VARCHAR,
    priority VARCHAR,
    assignment_group VARCHAR,
    assigned_to VARCHAR,
    knowledge BOOLEAN,
    u_priority_confirmation BOOLEAN,
    notify VARCHAR,
    problem_id VARCHAR,
    rfc VARCHAR,
    vendor VARCHAR,
    caused_by VARCHAR,
    closed_code VARCHAR,
    resolved_by VARCHAR,
    resolved_at TIMESTAMP,
    closed_at TIMESTAMP,
    _source_file VARCHAR NOT NULL,
    _source_sha256 VARCHAR NOT NULL,
    _source_row BIGINT NOT NULL,
    _run_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (number, sys_mod_count, sys_updated_at)
);
CREATE TABLE IF NOT EXISTS raw.quarantine_events (
    _source_file VARCHAR NOT NULL,
    _source_sha256 VARCHAR NOT NULL,
    _source_row BIGINT NOT NULL,
    _run_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMP NOT NULL,
    reasons VARCHAR NOT NULL,
    record_json VARCHAR NOT NULL
);
CREATE TABLE IF NOT EXISTS meta.load_log (
    run_id VARCHAR NOT NULL,
    source_file VARCHAR NOT NULL,
    source_sha256 VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    rows_read BIGINT,
    rows_loaded BIGINT,
    rows_quarantined BIGINT,
    rows_duplicate BIGINT,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    detail VARCHAR
);
"""


@dataclass
class LoadResult:
    run_id: str
    source_file: str
    source_sha256: str
    status: str
    rows_read: int = 0
    rows_loaded: int = 0
    rows_quarantined: int = 0
    rows_duplicate: int = 0
    detail: str = ""


def connect(db_path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    if not read_only:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path), read_only=read_only)


def run_sql(con: duckdb.DuckDBPyConnection, sql: str, params: list | None = None) -> list[tuple]:
    """Execute a statement and fully consume its result (required by DuckDB >= 2.0)."""
    return con.execute(sql, params or []).fetchall()


def ensure_schema(con: duckdb.DuckDBPyConnection) -> None:
    for statement in filter(str.strip, DDL.split(";")):
        run_sql(con, statement)


def read_source(path: Path) -> pd.DataFrame:
    """Read a CSV, Parquet or JSON/JSONL extract as raw strings."""
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"unsupported file type {suffix!r}; expected one of {sorted(SUPPORTED_SUFFIXES)}")
    if suffix == ".csv":
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
    elif suffix == ".parquet":
        df = pd.read_parquet(path)
    else:
        df = pd.read_json(path, lines=suffix == ".jsonl", dtype=False)
    # Parquet/JSON may carry typed values; normalise timestamps to the source text format
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = df[col].dt.strftime(TIMESTAMP_FORMAT)
    df = df.astype("string").fillna("")
    df.index = pd.RangeIndex(len(df))
    return df


def _already_loaded(con: duckdb.DuckDBPyConnection, sha: str) -> bool:
    rows = run_sql(con, "SELECT count(*) FROM meta.load_log WHERE source_sha256 = ? AND status = 'success'", [sha])
    return bool(rows[0][0])


def ingest_file(con: duckdb.DuckDBPyConnection, path: Path, force: bool = False) -> LoadResult:
    """Load one source file. Safe to call repeatedly for the same file."""
    path = Path(path)
    ensure_schema(con)
    sha = sha256_of(path)
    run_id = uuid.uuid4().hex[:12]
    started = datetime.now(UTC).replace(tzinfo=None)
    result = LoadResult(run_id=run_id, source_file=path.name, source_sha256=sha, status="running")

    if not force and _already_loaded(con, sha):
        result.status = "skipped"
        result.detail = "file already loaded (same SHA-256)"
        log.info("skip already-loaded file", extra=asdict(result))
        _write_log(con, result, started)
        return result

    run_sql(con, "BEGIN TRANSACTION")
    try:
        raw = read_source(path)
        result.rows_read = len(raw)
        typed, issues = coerce_types(raw)
        issues = validate_events(typed, issues)
        invalid = issues.map(len) > 0

        loaded_at = datetime.now(UTC).replace(tzinfo=None)
        lineage = {
            "_source_file": path.name,
            "_source_sha256": sha,
            "_run_id": run_id,
            "_loaded_at": loaded_at,
        }
        # Source line number: header is line 1, so data row i is line i + 2 (CSV).
        source_row = pd.Series(raw.index + 2, index=raw.index)

        if invalid.any():
            bad = raw.loc[invalid, SOURCE_COLUMNS]
            quarantine = pd.DataFrame(
                {
                    **{k: [v] * len(bad) for k, v in lineage.items()},
                    "_source_row": source_row[invalid].to_numpy(),
                    "reasons": issues[invalid].map("; ".join).to_numpy(),
                    "record_json": [json.dumps(r) for r in bad.to_dict(orient="records")],
                }
            )
            con.register("q_df", quarantine)
            run_sql(
                con,
                "INSERT INTO raw.quarantine_events "
                "SELECT _source_file, _source_sha256, _source_row, _run_id, _loaded_at, reasons, record_json FROM q_df",
            )
            con.unregister("q_df")
            result.rows_quarantined = int(invalid.sum())

        good = typed.loc[~invalid].copy()
        good["_source_row"] = source_row[~invalid]
        before_dedupe = len(good)
        good = good.drop_duplicates(subset=EVENT_KEY, keep="last")
        for k, v in lineage.items():
            good[k] = v

        con.register("good_df", good)
        run_sql(con, "CREATE OR REPLACE TEMP TABLE staged AS SELECT * FROM good_df")
        con.unregister("good_df")
        new_rows = run_sql(
            con,
            """
            SELECT count(*) FROM staged s
            WHERE NOT EXISTS (
                SELECT 1 FROM raw.incident_events e
                WHERE e.number = s.number AND e.sys_mod_count = s.sys_mod_count
                  AND e.sys_updated_at = s.sys_updated_at)
            """,
        )[0][0]
        cols = ", ".join([*SOURCE_COLUMNS, "_source_file", "_source_sha256", "_source_row", "_run_id", "_loaded_at"])
        run_sql(
            con,
            f"""
            INSERT INTO raw.incident_events ({cols})
            SELECT {cols} FROM staged s
            WHERE NOT EXISTS (
                SELECT 1 FROM raw.incident_events e
                WHERE e.number = s.number AND e.sys_mod_count = s.sys_mod_count
                  AND e.sys_updated_at = s.sys_updated_at)
            """,  # noqa: S608 - column list is a fixed constant
        )
        run_sql(con, "DROP TABLE staged")
        result.rows_loaded = int(new_rows)
        result.rows_duplicate = before_dedupe - int(new_rows)
        result.status = "success"
        _write_log(con, result, started)
        run_sql(con, "COMMIT")
        log.info("file ingested", extra=asdict(result))
    except Exception as exc:
        run_sql(con, "ROLLBACK")  # all-or-nothing per file: no partial loads
        result.status = "failed"
        result.detail = f"{type(exc).__name__}: {exc}"
        log.exception("ingestion failed", extra={"source_file": path.name, "run_id": run_id})
        _write_log(con, result, started)
        raise
    return result


def _write_log(con: duckdb.DuckDBPyConnection, r: LoadResult, started: datetime) -> None:
    run_sql(
        con,
        "INSERT INTO meta.load_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            r.run_id,
            r.source_file,
            r.source_sha256,
            r.status,
            r.rows_read,
            r.rows_loaded,
            r.rows_quarantined,
            r.rows_duplicate,
            started,
            datetime.now(UTC).replace(tzinfo=None),
            r.detail,
        ],
    )


def ingest_paths(db_path: Path, paths: list[Path], force: bool = False) -> list[LoadResult]:
    files: list[Path] = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files.extend(sorted(f for f in p.iterdir() if f.suffix.lower() in SUPPORTED_SUFFIXES))
        else:
            files.append(p)
    if not files:
        raise FileNotFoundError(f"no supported source files found in {paths}")
    with connect(db_path) as con:
        return [ingest_file(con, f, force=force) for f in files]


def split_into_batches(csv_path: Path, out_dir: Path) -> list[Path]:
    """Split the full extract into monthly files by `sys_updated_at`.

    Used to demonstrate and test incremental loading: loading the batches one
    after another must produce the same warehouse as loading the full file.
    """
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    month = pd.to_datetime(df["sys_updated_at"], format=TIMESTAMP_FORMAT, errors="coerce").dt.strftime("%Y_%m")
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for key, part in df.groupby(month.fillna("unknown"), sort=True):
        target = out_dir / f"incident_events_{key}.csv"
        part.to_csv(target, index=False)
        written.append(target)
    log.info("batches written", extra={"count": len(written), "dir": str(out_dir)})
    return written
