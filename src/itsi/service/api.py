"""Workspace, upload, mapping, job, quarantine, analytics and export endpoints."""

from __future__ import annotations

import csv
import hashlib
import inspect
import io
import math
import re
import shutil
import uuid
from datetime import date, datetime
from typing import Literal

import duckdb
import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from itsi import dashboard_data as dd
from itsi.insights import compute_findings
from itsi.mapping import MappingProfile, apply_mapping, suggest_mapping
from itsi.pipeline import MART_TABLES
from itsi.service.models import Job, Upload, Workspace
from itsi.service.settings import ServiceSettings
from itsi.service.storage import WorkspaceFiles, org_root
from itsi.snapshot_ingest import SNAPSHOT_SUFFIXES, read_table_file
from saas_core.audit import audit, request_ip
from saas_core.core import Core
from saas_core.rbac import OrgContext

EVENT_LOG_SUFFIXES = {".csv", ".parquet", ".json", ".jsonl"}
CHUNK = 1024 * 1024
UCI_ATTRIBUTION = (
    "Sample data: Amaral, C., Fantinato, M., Reijers, H. & Peres, S. (2018). Incident management process "
    "enriched event log. UCI Machine Learning Repository, https://doi.org/10.24432/C57S4H. Licensed CC BY 4.0."
)


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    source_format: Literal["snapshot", "event_log"] = "snapshot"


class WorkspacePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    sla_mode: Literal["source", "targets"] | None = None
    sla_targets_hours: dict[str, float] | None = None
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    clear_retention: bool = False

    @field_validator("sla_targets_hours")
    @classmethod
    def _targets(cls, v):
        if v is None:
            return v
        for k, hours in v.items():
            if k not in {"1", "2", "3", "4"}:
                raise ValueError("targets are keyed by priority code 1-4")
            if not (0 < hours <= 24 * 365) or math.isnan(hours):
                raise ValueError("target hours must be between 0 and 8760")
        return v


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    source_format: str
    mapping: dict | None
    sla_mode: str
    sla_targets_hours: dict
    retention_days: int | None
    is_sample: bool
    attribution: str | None
    created_at: datetime
    last_refreshed_at: datetime | None
    has_data: bool


class UploadOut(BaseModel):
    id: uuid.UUID
    filename: str
    sha256: str
    size_bytes: int
    status: str
    rows_read: int | None
    rows_loaded: int | None
    rows_quarantined: int | None
    detail: str | None
    created_at: datetime
    processed_at: datetime | None
    original_deleted_at: datetime | None


class JobOut(BaseModel):
    id: uuid.UUID
    kind: str
    upload_id: uuid.UUID | None
    status: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


def _clean(v):
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, pd.Timestamp | datetime | date):
        return v.isoformat()
    if hasattr(v, "item"):
        return _clean(v.item())
    return v


def frame(df: pd.DataFrame) -> list[dict]:
    return [{k: _clean(v) for k, v in row.items()} for row in df.to_dict(orient="records")]


def safe_filename(name: str | None) -> str:
    base = (name or "upload").replace("\\", "/").rsplit("/", 1)[-1]
    base = re.sub(r"[^\w.\- ]+", "_", base).strip(" .") or "upload"
    return base[:200]


def build_router(core: Core, svc: ServiceSettings) -> APIRouter:
    r = APIRouter(prefix="/api/orgs/{org_id}/workspaces", tags=["workspaces"])
    session_dep = Depends(core.db.session)

    def ctx_dep(permission: str):
        return Depends(core.org_context(permission))

    def _act(ctx: OrgContext) -> dict:
        return {"org_id": ctx.org_id, "user_id": ctx.user_id, "api_key_id": ctx.api_key_id}

    def files_for(ws: Workspace) -> WorkspaceFiles:
        return WorkspaceFiles(svc.data_dir, ws.org_id, ws.id)

    async def get_ws(session: AsyncSession, ctx: OrgContext, ws_id: uuid.UUID) -> Workspace:
        ws = (await session.execute(select(Workspace).where(Workspace.id == ws_id, Workspace.org_id == ctx.org_id))).scalar_one_or_none()
        if ws is None:
            raise HTTPException(404, "Not found")
        return ws

    async def get_upload(session: AsyncSession, ctx: OrgContext, ws: Workspace, upload_id: uuid.UUID) -> Upload:
        up = (
            await session.execute(select(Upload).where(Upload.id == upload_id, Upload.workspace_id == ws.id, Upload.org_id == ctx.org_id))
        ).scalar_one_or_none()
        if up is None:
            raise HTTPException(404, "Not found")
        return up

    def ws_out(ws: Workspace) -> WorkspaceOut:
        return WorkspaceOut(
            id=ws.id,
            name=ws.name,
            source_format=ws.source_format,
            mapping=ws.mapping,
            sla_mode=ws.sla_mode,
            sla_targets_hours=ws.sla_targets_hours or {},
            retention_days=ws.retention_days,
            is_sample=ws.is_sample,
            attribution=UCI_ATTRIBUTION if ws.is_sample else None,
            created_at=ws.created_at,
            last_refreshed_at=ws.last_refreshed_at,
            has_data=files_for(ws).warehouse.exists(),
        )

    def up_out(u: Upload) -> UploadOut:
        return UploadOut(**{f: getattr(u, f) for f in UploadOut.model_fields})

    async def enqueue(session: AsyncSession, ctx: OrgContext, ws: Workspace, kind: str, upload: Upload | None = None) -> Job:
        job = Job(org_id=ctx.org_id, workspace_id=ws.id, kind=kind, upload_id=upload.id if upload else None, requested_by=ctx.user_id)
        session.add(job)
        if upload is not None:
            upload.status = "queued"
        return job

    # ---- workspaces ---------------------------------------------------------------------------

    @r.post("", response_model=WorkspaceOut, status_code=201)
    async def create_ws(body: WorkspaceIn, request: Request, ctx: OrgContext = ctx_dep("workspace:manage"), session: AsyncSession = session_dep):
        ws = Workspace(
            org_id=ctx.org_id,
            name=body.name.strip(),
            source_format=body.source_format,
            created_by=ctx.user_id,
            sla_targets_hours={},
            sla_mode="source",
        )
        session.add(ws)
        await session.flush()
        audit(
            session,
            "workspace.created",
            **_act(ctx),
            target_type="workspace",
            target_id=ws.id,
            details={"name": ws.name, "source_format": ws.source_format},
            ip=request_ip(request),
        )
        await session.commit()
        return ws_out(ws)

    @r.post("/sample", response_model=WorkspaceOut, status_code=201)
    async def create_sample(request: Request, ctx: OrgContext = ctx_dep("workspace:manage"), session: AsyncSession = session_dep):
        """Optional sample workspace from the public UCI dataset, if this server has a copy."""
        src = svc.sample_dataset_path
        if src is None or not src.exists():
            raise HTTPException(409, "No sample dataset is installed on this server")
        ws = Workspace(
            org_id=ctx.org_id,
            name="Sample: UCI incident event log",
            source_format="event_log",
            is_sample=True,
            created_by=ctx.user_id,
            sla_targets_hours={},
            sla_mode="source",
        )
        session.add(ws)
        await session.flush()
        up = await _store(ws, ctx, src.name, src.open("rb"))
        session.add(up)
        await session.flush()
        await enqueue(session, ctx, ws, "process_upload", up)
        audit(session, "workspace.sample_created", **_act(ctx), target_type="workspace", target_id=ws.id, ip=request_ip(request))
        await session.commit()
        return ws_out(ws)

    @r.get("", response_model=list[WorkspaceOut])
    async def list_ws(ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        rows = (await session.execute(select(Workspace).where(Workspace.org_id == ctx.org_id).order_by(Workspace.created_at))).scalars()
        return [ws_out(w) for w in rows]

    @r.get("/{ws_id}", response_model=WorkspaceOut)
    async def get_one(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        return ws_out(await get_ws(session, ctx, ws_id))

    @r.patch("/{ws_id}", response_model=WorkspaceOut)
    async def update_ws(
        ws_id: uuid.UUID, body: WorkspacePatch, request: Request, ctx: OrgContext = ctx_dep("workspace:manage"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        changes = {}
        if body.name is not None:
            changes["name"] = [ws.name, body.name]
            ws.name = body.name.strip()
        sla_changed = False
        if body.sla_mode is not None and body.sla_mode != ws.sla_mode:
            changes["sla_mode"] = [ws.sla_mode, body.sla_mode]
            ws.sla_mode, sla_changed = body.sla_mode, True
        if body.sla_targets_hours is not None and body.sla_targets_hours != ws.sla_targets_hours:
            changes["sla_targets_hours"] = [ws.sla_targets_hours, body.sla_targets_hours]
            ws.sla_targets_hours, sla_changed = body.sla_targets_hours, True
        if body.clear_retention:
            changes["retention_days"] = [ws.retention_days, None]
            ws.retention_days = None
        elif body.retention_days is not None:
            changes["retention_days"] = [ws.retention_days, body.retention_days]
            ws.retention_days = body.retention_days
        if sla_changed and ws.source_format == "event_log":
            raise HTTPException(422, "Event-log workspaces use the SLA flag recorded in the source system")
        if sla_changed and files_for(ws).warehouse.exists():
            await enqueue(session, ctx, ws, "rebuild")
        audit(session, "workspace.updated", **_act(ctx), target_type="workspace", target_id=ws.id, details=changes, ip=request_ip(request))
        await session.commit()
        return ws_out(ws)

    @r.delete("/{ws_id}", status_code=204)
    async def delete_ws(ws_id: uuid.UUID, request: Request, ctx: OrgContext = ctx_dep("workspace:manage"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        running = (await session.execute(select(Job).where(Job.workspace_id == ws.id, Job.status == "running"))).first()
        if running:
            raise HTTPException(409, "A refresh is running for this workspace; try again when it finishes")
        await run_in_threadpool(files_for(ws).purge)
        audit(session, "workspace.deleted", **_act(ctx), target_type="workspace", target_id=ws.id, details={"name": ws.name}, ip=request_ip(request))
        await session.delete(ws)
        await session.commit()
        return Response(status_code=204)

    # ---- uploads & mapping --------------------------------------------------------------------

    async def _store(ws: Workspace, ctx: OrgContext, filename: str, stream) -> Upload:
        name = safe_filename(filename)
        suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        allowed = SNAPSHOT_SUFFIXES if ws.source_format == "snapshot" else EVENT_LOG_SUFFIXES
        if suffix not in allowed:
            raise HTTPException(415, f"Unsupported file type; use one of {sorted(allowed)}")
        files = files_for(ws)
        await run_in_threadpool(files.ensure)
        upload_id = uuid.uuid4()
        stored = f"{upload_id.hex}{suffix}"
        target = files.upload_path(stored)
        digest, size, limit = hashlib.sha256(), 0, svc.max_upload_mb * CHUNK
        with target.open("wb") as out:
            while True:
                chunk = stream.read(CHUNK)
                if inspect.isawaitable(chunk):
                    chunk = await chunk
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    out.close()
                    target.unlink(missing_ok=True)
                    raise HTTPException(413, f"File is larger than {svc.max_upload_mb} MB")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            target.unlink(missing_ok=True)
            raise HTTPException(422, "The file is empty")
        target.chmod(0o440)  # originals are immutable
        return Upload(
            id=upload_id,
            org_id=ctx.org_id,
            workspace_id=ws.id,
            filename=name,
            stored_name=stored,
            sha256=digest.hexdigest(),
            size_bytes=size,
            uploaded_by=ctx.user_id,
        )

    @r.post("/{ws_id}/uploads", status_code=201)
    async def upload(
        ws_id: uuid.UUID, request: Request, file: UploadFile = File(...), ctx: OrgContext = ctx_dep("data:write"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        up = await _store(ws, ctx, file.filename, file)
        suggestion = None
        if ws.source_format == "snapshot":
            try:
                df = await run_in_threadpool(read_table_file, files_for(ws).upload_path(up.stored_name))
            except Exception as exc:
                files_for(ws).upload_path(up.stored_name).unlink(missing_ok=True)
                raise HTTPException(422, f"The file could not be read as a table: {type(exc).__name__}") from exc
            suggestion = suggest_mapping(df).model_dump()
        session.add(up)
        audit(
            session,
            "upload.created",
            **_act(ctx),
            target_type="upload",
            target_id=up.id,
            details={"workspace_id": str(ws.id), "filename": up.filename, "sha256": up.sha256, "size_bytes": up.size_bytes},
            ip=request_ip(request),
        )
        await session.commit()
        return {"upload": up_out(up).model_dump(mode="json"), "suggestion": suggestion}

    @r.get("/{ws_id}/uploads", response_model=list[UploadOut])
    async def list_uploads(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        rows = (
            await session.execute(select(Upload).where(Upload.workspace_id == ws.id, Upload.org_id == ctx.org_id).order_by(Upload.created_at.desc()))
        ).scalars()
        return [up_out(u) for u in rows]

    def _read_upload(ws: Workspace, up: Upload, fmt: str = "ISO8601") -> pd.DataFrame:
        if up.original_deleted_at is not None:
            raise HTTPException(410, "The original file was deleted under the workspace retention policy")
        return read_table_file(files_for(ws).upload_path(up.stored_name), fmt)

    @r.get("/{ws_id}/uploads/{upload_id}/suggestion")
    async def suggestion(ws_id: uuid.UUID, upload_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:write"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        up = await get_upload(session, ctx, ws, upload_id)
        if ws.source_format != "snapshot":
            raise HTTPException(422, "Event-log workspaces use the fixed ServiceNow audit-log contract")
        df = await run_in_threadpool(_read_upload, ws, up)
        return suggest_mapping(df).model_dump()

    @r.post("/{ws_id}/uploads/{upload_id}/preview")
    async def preview(
        ws_id: uuid.UUID, upload_id: uuid.UUID, profile: MappingProfile, ctx: OrgContext = ctx_dep("data:write"), session: AsyncSession = session_dep
    ):
        """Dry run: apply a mapping to an upload without loading anything."""
        ws = await get_ws(session, ctx, ws_id)
        up = await get_upload(session, ctx, ws, upload_id)
        if ws.source_format != "snapshot":
            raise HTTPException(422, "Previews apply to snapshot workspaces")

        def run() -> dict:
            raw = _read_upload(ws, up, profile.timestamp_format)
            try:
                typed, issues = apply_mapping(raw, profile)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            bad = issues.map(len) > 0
            reasons = pd.Series([r for rs in issues for r in rs], dtype=object)
            return {
                "rows": len(raw),
                "rows_valid": int((~bad).sum()),
                "rows_quarantined": int(bad.sum()),
                "reason_counts": reasons.str.split(" \\(").str[0].value_counts().to_dict() if len(reasons) else {},
                "sample_issues": [{"row": int(i) + 2, "reasons": issues[i]} for i in issues[bad].index[:20]],
                "sample_valid": frame(typed[~bad].head(5)),
            }

        return await run_in_threadpool(run)

    @r.put("/{ws_id}/mapping", response_model=WorkspaceOut)
    async def set_mapping(
        ws_id: uuid.UUID, profile: MappingProfile, request: Request, ctx: OrgContext = ctx_dep("data:write"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        if ws.source_format != "snapshot":
            raise HTTPException(422, "Event-log workspaces use the fixed ServiceNow audit-log contract")
        before = ws.mapping
        ws.mapping = profile.model_dump()
        audit(
            session,
            "workspace.mapping_set",
            **_act(ctx),
            target_type="workspace",
            target_id=ws.id,
            details={"previous": before, "new": ws.mapping},
            ip=request_ip(request),
        )
        await session.commit()
        return ws_out(ws)

    @r.post("/{ws_id}/uploads/{upload_id}/process", response_model=JobOut, status_code=202)
    async def process(
        ws_id: uuid.UUID, upload_id: uuid.UUID, request: Request, ctx: OrgContext = ctx_dep("data:write"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        up = await get_upload(session, ctx, ws, upload_id)
        if ws.source_format == "snapshot" and not ws.mapping:
            raise HTTPException(409, "Confirm the column mapping before processing")
        if up.status not in {"uploaded", "failed"}:
            raise HTTPException(409, f"This upload is already {up.status}")
        if up.original_deleted_at is not None:
            raise HTTPException(410, "The original file was deleted under the retention policy")
        job = await enqueue(session, ctx, ws, "process_upload", up)
        await session.flush()
        audit(
            session,
            "upload.process_requested",
            **_act(ctx),
            target_type="upload",
            target_id=up.id,
            details={"job_id": str(job.id)},
            ip=request_ip(request),
        )
        await session.commit()
        return JobOut(**{f: getattr(job, f) for f in JobOut.model_fields})

    @r.get("/{ws_id}/jobs", response_model=list[JobOut])
    async def list_jobs(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        rows = (
            await session.execute(select(Job).where(Job.workspace_id == ws.id, Job.org_id == ctx.org_id).order_by(Job.created_at.desc()).limit(50))
        ).scalars()
        return [JobOut(**{f: getattr(j, f) for f in JobOut.model_fields}) for j in rows]

    # ---- analytics ----------------------------------------------------------------------------

    async def warehouse(session: AsyncSession, ctx: OrgContext, ws_id: uuid.UUID) -> tuple[Workspace, str]:
        ws = await get_ws(session, ctx, ws_id)
        path = files_for(ws).warehouse
        if not path.exists():
            raise HTTPException(409, "No data has been loaded into this workspace yet")
        return ws, str(path)

    def filters(
        start: date | None = Query(None),
        end: date | None = Query(None),
        priority: list[str] = Query(default=[]),
        category: list[str] = Query(default=[]),
        team: list[str] = Query(default=[]),
        channel: list[str] = Query(default=[]),
    ) -> dd.Filters:
        for values in (priority, category, team, channel):
            if len(values) > 200:
                raise HTTPException(422, "Too many filter values")
        return dd.Filters(
            start=start, end=end, priorities=tuple(priority), categories=tuple(category), groups=tuple(team), contact_types=tuple(channel)
        )

    async def query(path: str, fn):
        def run():
            with duckdb.connect(path, read_only=True) as con:
                return fn(con)

        return await run_in_threadpool(run)

    a = "/{ws_id}/analytics"

    @r.get(a + "/filters")
    async def filter_options(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        _, path = await warehouse(session, ctx, ws_id)
        opts = await query(path, dd.filter_options)
        lo, hi = opts.pop("date_range")
        values = {k: [v for v in vs if v is not None] for k, vs in opts.items()}  # NULL cannot be filtered on
        return {**values, "date_min": _clean(lo), "date_max": _clean(hi)}

    @r.get(a + "/kpis")
    async def kpis(ws_id: uuid.UUID, f: dd.Filters = Depends(filters), ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        _, path = await warehouse(session, ctx, ws_id)
        return {k: _clean(v) for k, v in (await query(path, lambda c: dd.kpis(c, f))).items()}

    @r.get(a + "/trend")
    async def trend(
        ws_id: uuid.UUID,
        grain: Literal["week", "month"] = "week",
        f: dd.Filters = Depends(filters),
        ctx: OrgContext = ctx_dep("data:read"),
        session: AsyncSession = session_dep,
    ):
        _, path = await warehouse(session, ctx, ws_id)
        return frame(await query(path, lambda c: dd.trend(c, f, grain)))

    @r.get(a + "/sla")
    async def sla(
        ws_id: uuid.UUID,
        dimension: Literal["priority_label", "assignment_group", "category", "contact_type"] = "priority_label",
        f: dd.Filters = Depends(filters),
        ctx: OrgContext = ctx_dep("data:read"),
        session: AsyncSession = session_dep,
    ):
        _, path = await warehouse(session, ctx, ws_id)
        return frame(await query(path, lambda c: dd.sla_by(c, f, dimension)))

    @r.get(a + "/resolution")
    async def resolution(
        ws_id: uuid.UUID, f: dd.Filters = Depends(filters), ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep
    ):
        _, path = await warehouse(session, ctx, ws_id)
        return frame(await query(path, lambda c: dd.resolution_distribution(c, f)))

    @r.get(a + "/backlog")
    async def backlog(
        ws_id: uuid.UUID, f: dd.Filters = Depends(filters), ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep
    ):
        _, path = await warehouse(session, ctx, ws_id)
        return frame(await query(path, lambda c: dd.backlog_daily(c, f)))

    @r.get(a + "/priority-category")
    async def priority_category(
        ws_id: uuid.UUID, f: dd.Filters = Depends(filters), ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep
    ):
        _, path = await warehouse(session, ctx, ws_id)
        return frame(await query(path, lambda c: dd.priority_category_matrix(c, f)))

    @r.get(a + "/teams")
    async def teams(
        ws_id: uuid.UUID,
        min_incidents: int = Query(1, ge=1, le=100000),
        f: dd.Filters = Depends(filters),
        ctx: OrgContext = ctx_dep("data:read"),
        session: AsyncSession = session_dep,
    ):
        _, path = await warehouse(session, ctx, ws_id)
        return frame(await query(path, lambda c: dd.team_table(c, f, min_incidents)))

    @r.get(a + "/insights")
    async def insights(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        ws, path = await warehouse(session, ctx, ws_id)
        if ws.source_format != "event_log":
            return {
                "available": False,
                "reason": "Recommendations need the full event history (reassignments, first response, "
                "awaiting states). They are available for ServiceNow event-log workspaces.",
            }
        kpis_, findings, caveats = await query(path, compute_findings)
        return {
            "available": True,
            "kpis": {k: _clean(v) for k, v in kpis_.items()},
            "findings": [{"title": x.title, "evidence": x.evidence, "recommendation": x.recommendation} for x in findings],
            "caveats": caveats,
        }

    @r.get("/{ws_id}/quarantine")
    async def quarantine(
        ws_id: uuid.UUID, limit: int = Query(100, ge=1, le=1000), ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep
    ):
        ws, path = await warehouse(session, ctx, ws_id)
        table = "raw.quarantine_snapshots" if ws.source_format == "snapshot" else "raw.quarantine_events"
        df = await query(
            path,
            lambda c: c.execute(
                f"select _source_file as file, _source_row as row, reasons, record_json from {table} "  # noqa: S608
                "order by _loaded_at desc, _source_row limit ?",
                [limit],
            ).fetchdf(),
        )
        return frame(df)

    @r.get("/{ws_id}/export/{table}.csv")
    async def export_csv(ws_id: uuid.UUID, table: str, request: Request, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        if table not in MART_TABLES:
            raise HTTPException(404, "Not found")
        ws, path = await warehouse(session, ctx, ws_id)
        df = await query(path, lambda c: c.execute(f"select * from marts.{table}").fetchdf())  # noqa: S608
        audit(
            session,
            "export.downloaded",
            **_act(ctx),
            target_type="workspace",
            target_id=ws.id,
            details={"table": table, "rows": len(df)},
            ip=request_ip(request),
        )
        await session.commit()
        buf = io.StringIO()
        # Neutralise spreadsheet formula injection in text cells.
        for col in df.select_dtypes(include="object").columns:
            df[col] = df[col].map(lambda v: "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v)
        df.to_csv(buf, index=False, quoting=csv.QUOTE_MINIMAL)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{table}.csv"'},
        )

    # ---- organisation deletion hook -----------------------------------------------------------

    async def purge_org(session: AsyncSession, org_id: uuid.UUID) -> None:
        await session.execute(delete(Workspace).where(Workspace.org_id == org_id))
        root = org_root(svc.data_dir, org_id)
        if root.exists():
            await run_in_threadpool(shutil.rmtree, root)

    core.org_deletion_hooks.append(purge_org)
    return r
