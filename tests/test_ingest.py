from pathlib import Path

import duckdb
import pandas as pd
import pytest

from itsi.ingest import connect, ingest_file, ingest_paths, read_source, split_into_batches
from itsi.pipeline import run_dbt
from tests.conftest import make_settings


def count(db: Path, sql: str):
    with duckdb.connect(str(db), read_only=True) as con:
        return con.execute(sql).fetchall()[0][0]


def test_load_quarantines_invalid_rows(tmp_path, fixture_csv):
    db = tmp_path / "w.duckdb"
    [r] = ingest_paths(db, [fixture_csv])
    source_rows = len(pd.read_csv(fixture_csv))
    assert r.status == "success"
    assert r.rows_read == source_rows
    assert r.rows_quarantined == 5  # the five '-100' state rows in the sample
    assert r.rows_loaded + r.rows_quarantined + r.rows_duplicate == source_rows
    assert count(db, "select count(*) from raw.quarantine_events where reasons like 'incident_state%'") == 5
    # lineage: every row knows its file and source line
    assert count(db, "select count(*) from raw.incident_events where _source_file is null or _source_row < 2") == 0


def test_reloading_same_file_is_skipped(tmp_path, fixture_csv):
    db = tmp_path / "w.duckdb"
    ingest_paths(db, [fixture_csv])
    before = count(db, "select count(*) from raw.incident_events")
    [r] = ingest_paths(db, [fixture_csv])
    assert r.status == "skipped"
    assert count(db, "select count(*) from raw.incident_events") == before


def test_forced_reload_does_not_duplicate_events(tmp_path, fixture_csv):
    db = tmp_path / "w.duckdb"
    ingest_paths(db, [fixture_csv])
    before = count(db, "select count(*) from raw.incident_events")
    [r] = ingest_paths(db, [fixture_csv], force=True)
    assert r.status == "success" and r.rows_loaded == 0
    assert count(db, "select count(*) from raw.incident_events") == before


def test_overlapping_extracts_load_each_event_once(tmp_path, fixture_csv):
    df = pd.read_csv(fixture_csv, dtype=str, keep_default_na=False)
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    df.iloc[:1500].to_csv(a, index=False)
    df.iloc[1000:].to_csv(b, index=False)  # 500 rows overlap
    db = tmp_path / "w.duckdb"
    _, rb = ingest_paths(db, [a, b])
    full_db = tmp_path / "full.duckdb"
    [rf] = ingest_paths(full_db, [fixture_csv])
    assert rb.rows_duplicate >= 500 - 5
    assert count(db, "select count(*) from raw.incident_events") == rf.rows_loaded


@pytest.mark.parametrize("fmt", ["parquet", "jsonl"])
def test_parquet_and_json_sources(tmp_path, fixture_csv, fmt):
    df = pd.read_csv(fixture_csv, dtype=str, keep_default_na=False)
    path = tmp_path / f"events.{fmt}"
    if fmt == "parquet":
        df.to_parquet(path)
    else:
        df.to_json(path, orient="records", lines=True)
    [r] = ingest_paths(tmp_path / "w.duckdb", [path])
    assert r.status == "success" and r.rows_quarantined == 5 and r.rows_loaded == len(df) - 5


def test_unsupported_type_rejected(tmp_path):
    bad = tmp_path / "events.xml"
    bad.write_text("<x/>")
    with pytest.raises(ValueError, match="unsupported file type"):
        read_source(bad)


def test_failed_file_is_rolled_back_and_logged(tmp_path, fixture_csv):
    df = pd.read_csv(fixture_csv, dtype=str, keep_default_na=False).drop(columns=["priority"])
    bad = tmp_path / "bad.csv"
    df.to_csv(bad, index=False)
    db = tmp_path / "w.duckdb"
    with connect(db) as con, pytest.raises(ValueError):
        ingest_file(con, bad)
    assert count(db, "select count(*) from raw.incident_events") == 0
    assert count(db, "select count(*) from meta.load_log where status = 'failed'") == 1


def test_incremental_batches_match_full_load(tmp_path, fixture_csv):
    """Loading monthly batches with incremental dbt runs gives the same fact table as one full load."""
    batches = split_into_batches(fixture_csv, tmp_path / "batches")
    assert len(batches) > 3

    inc = make_settings(tmp_path / "inc")
    half = len(batches) // 2
    ingest_paths(inc.db_path, batches[:half])
    run_dbt(inc, "build")
    ingest_paths(inc.db_path, batches[half:])
    run_dbt(inc, "build")  # incremental staging run

    full = make_settings(tmp_path / "full")
    ingest_paths(full.db_path, [fixture_csv])
    run_dbt(full, "build")

    sql = "select * exclude (data_as_of) from marts.fct_incidents order by incident_id"
    with duckdb.connect(str(inc.db_path), read_only=True) as c1, duckdb.connect(str(full.db_path), read_only=True) as c2:
        a, b = c1.execute(sql).fetchdf(), c2.execute(sql).fetchdf()
    pd.testing.assert_frame_equal(a, b)
