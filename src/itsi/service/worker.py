"""Background job runner: ingestion and dbt refresh per workspace.

Jobs live in PostgreSQL (`itsi_jobs`) and are claimed with `FOR UPDATE SKIP LOCKED`, so the worker
can run as a thread inside the API (default) or as a separate process. A workspace never has two
running jobs. Each job builds a copy of the warehouse and swaps it in only on success, so a failed
refresh leaves the previous data untouched and readers never see a half-built warehouse.
"""

from __future__ import annotations

import dataclasses
import logging
import shutil
import threading
import time
from datetime import UTC, datetime, timedelta

import duckdb
from sqlalchemy import select, text

from itsi.config import Settings
from itsi.ingest import ingest_file
from itsi.mapping import MappingProfile
from itsi.pipeline import run_dbt
from itsi.service.models import Job, Upload, Workspace
from itsi.service.settings import ServiceSettings
from itsi.service.storage import WorkspaceFiles
from itsi.snapshot_ingest import ingest_snapshot_file
from saas_core.db import Database

log = logging.getLogger(__name__)

CLAIM_SQL = text(
    """
    select j.id from itsi_jobs j
    where j.status = 'queued'
      and not exists (select 1 from itsi_jobs r where r.workspace_id = j.workspace_id and r.status = 'running')
    order by j.created_at
    limit 1
    for update skip locked
    """
)


def dbt_vars(ws: Workspace) -> dict:
    return {
        "source_format": ws.source_format,
        "sla_mode": ws.sla_mode,
        "sla_targets_hours": {str(k): v for k, v in (ws.sla_targets_hours or {}).items()},
    }


def has_marts(path) -> bool:
    if not path.exists():
        return False
    with duckdb.connect(str(path), read_only=True) as con:
        return bool(
            con.execute(
                "select count(*) from information_schema.tables where table_schema = 'marts' "
                "and table_name = 'fct_incidents'"
            ).fetchall()[0][0]
        )


def _execute(job: Job, ws: Workspace, upload: Upload | None, svc: ServiceSettings) -> None:
    files = WorkspaceFiles(svc.data_dir, ws.org_id, ws.id)
    files.ensure()
    nxt = files.next_warehouse
    nxt.unlink(missing_ok=True)
    if files.warehouse.exists():
        shutil.copyfile(files.warehouse, nxt)
    try:
        needs_build = job.kind == "rebuild"
        if job.kind == "process_upload":
            assert upload is not None
            path = files.upload_path(upload.stored_name)
            with duckdb.connect(str(nxt)) as con:
                if ws.source_format == "snapshot":
                    if not ws.mapping:
                        raise ValueError("confirm the column mapping before processing uploads")
                    result = ingest_snapshot_file(con, path, MappingProfile(**ws.mapping), display_name=upload.filename)
                else:
                    result = ingest_file(con, path)
            upload.status = "loaded" if result.status == "success" else result.status
            upload.rows_read, upload.rows_loaded = result.rows_read, result.rows_loaded
            upload.rows_quarantined = result.rows_quarantined
            upload.detail = result.detail or None
            upload.processed_at = datetime.now(UTC)
            needs_build = result.rows_loaded > 0
        if needs_build:
            settings = dataclasses.replace(Settings.from_env(), db_path=nxt)
            run_dbt(settings, dbt_vars=dbt_vars(ws), work_dir=files.work)
            ws.last_refreshed_at = datetime.now(UTC)
        files.swap_in_next()
    finally:
        nxt.unlink(missing_ok=True)


def run_once(db: Database, svc: ServiceSettings) -> bool:
    """Claim and run one queued job. Returns False when there was nothing to do."""
    with db.sync_session() as session:
        job_id = session.execute(CLAIM_SQL).scalar_one_or_none()
        if job_id is None:
            session.rollback()
            return False
        job = session.get(Job, job_id)
        job.status, job.started_at = "running", datetime.now(UTC)
        session.commit()

    with db.sync_session() as session:
        job = session.get(Job, job_id)
        ws = session.get(Workspace, job.workspace_id)
        upload = session.get(Upload, job.upload_id) if job.upload_id else None
        try:
            _execute(job, ws, upload, svc)
            job.status = "succeeded"
        except Exception as exc:  # recorded on the job; the previous warehouse stays in place
            log.exception("job failed", extra={"job_id": str(job.id)})
            session.rollback()
            job = session.get(Job, job_id)
            job.status, job.error = "failed", f"{type(exc).__name__}: {exc}"[:4000]
            if job.upload_id:
                up = session.get(Upload, job.upload_id)
                up.status, up.detail = "failed", job.error
        job.finished_at = datetime.now(UTC)
        session.commit()
    return True


def purge_expired_originals(db: Database, svc: ServiceSettings) -> int:
    """Delete uploaded original files older than the workspace's retention period."""
    removed = 0
    now = datetime.now(UTC)
    with db.sync_session() as session:
        rows = session.execute(
            select(Upload, Workspace)
            .join(Workspace, Workspace.id == Upload.workspace_id)
            .where(Workspace.retention_days.is_not(None), Upload.original_deleted_at.is_(None))
        ).all()
        for up, ws in rows:
            if up.created_at > now - timedelta(days=ws.retention_days):
                continue
            if up.status in {"uploaded", "queued"}:
                continue
            path = WorkspaceFiles(svc.data_dir, ws.org_id, ws.id).upload_path(up.stored_name)
            if path.exists():
                path.chmod(0o600)
                path.unlink()
            up.original_deleted_at = now
            removed += 1
        session.commit()
    return removed


class WorkerThread(threading.Thread):
    def __init__(self, db: Database, svc: ServiceSettings) -> None:
        super().__init__(name="itsi-worker", daemon=True)
        self.db, self.svc = db, svc
        self.stop_event = threading.Event()
        self._last_purge = 0.0

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                if time.monotonic() - self._last_purge > 3600:
                    purge_expired_originals(self.db, self.svc)
                    self._last_purge = time.monotonic()
                if not run_once(self.db, self.svc):
                    self.stop_event.wait(self.svc.worker_poll_seconds)
            except Exception:
                log.exception("worker loop error")
                self.stop_event.wait(self.svc.worker_poll_seconds)
