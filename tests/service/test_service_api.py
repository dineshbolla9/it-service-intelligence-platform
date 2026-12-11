"""End-to-end API behaviour of the IT Service Intelligence web service."""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from itsi.service.models import Upload
from itsi.service.storage import WorkspaceFiles
from itsi.service.worker import purge_expired_originals
from tests.service.conftest import signup, token_from
from tests.test_mapping_snapshot import HEADER, ROWS

pytestmark = pytest.mark.asyncio


def export_bytes(rows=ROWS) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerows(rows)
    return buf.getvalue().encode()


async def new_org(acc, name="Acme IT") -> str:
    r = await acc.client.post("/api/orgs", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def new_ws(acc, org, fmt="snapshot") -> str:
    r = await acc.client.post(f"/api/orgs/{org}/workspaces", json={"name": "Service desk", "source_format": fmt})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def upload(acc, org, ws, data: bytes | None = None, name="jira_export.csv"):
    return await acc.client.post(f"/api/orgs/{org}/workspaces/{ws}/uploads",
                                 files={"file": (name, data if data is not None else export_bytes(), "text/csv")})


def confirm(draft: dict) -> dict:
    draft["state_values"]["Waiting for customer"] = "Awaiting"
    return draft


async def loaded_workspace(acc, work):
    org = await new_org(acc)
    ws = await new_ws(acc, org)
    r = await upload(acc, org, ws)
    assert r.status_code == 201, r.text
    body = r.json()
    up = body["upload"]["id"]
    base = f"/api/orgs/{org}/workspaces/{ws}"
    r = await acc.client.put(f"{base}/mapping", json=confirm(body["suggestion"]["profile_draft"]))
    assert r.status_code == 200, r.text
    r = await acc.client.post(f"{base}/uploads/{up}/process")
    assert r.status_code == 202, r.text
    assert work() == 1
    return org, ws, up, base


async def test_full_customer_flow(alice, work, app):
    org = await new_org(alice)
    ws = await new_ws(alice, org)
    base = f"/api/orgs/{org}/workspaces/{ws}"
    r = await upload(alice, org, ws)
    assert r.status_code == 201
    up = r.json()["upload"]
    suggestion = r.json()["suggestion"]
    assert up["sha256"] == hashlib.sha256(export_bytes()).hexdigest()
    assert suggestion["missing_required"] == []

    # Processing is refused until the customer confirms a mapping.
    assert (await alice.client.post(f"{base}/uploads/{up['id']}/process")).status_code == 409
    assert (await alice.client.get(f"{base}/analytics/kpis")).status_code == 409

    profile = confirm(suggestion["profile_draft"])
    preview = (await alice.client.post(f"{base}/uploads/{up['id']}/preview", json=profile)).json()
    assert (preview["rows"], preview["rows_valid"], preview["rows_quarantined"]) == (9, 5, 4)
    assert preview["reason_counts"]["resolved_at before opened_at"] == 1

    assert (await alice.client.put(f"{base}/mapping", json=profile)).status_code == 200
    assert (await alice.client.post(f"{base}/uploads/{up['id']}/process")).status_code == 202
    assert (await alice.client.post(f"{base}/uploads/{up['id']}/process")).status_code == 409  # already queued
    assert work() == 1

    uploads = (await alice.client.get(f"{base}/uploads")).json()
    assert (uploads[0]["status"], uploads[0]["rows_loaded"], uploads[0]["rows_quarantined"]) == ("loaded", 5, 4)
    jobs = (await alice.client.get(f"{base}/jobs")).json()
    assert jobs[0]["status"] == "succeeded"

    kpis = (await alice.client.get(f"{base}/analytics/kpis")).json()
    assert kpis["total_incidents"] == 5
    # SLA comes from the export's own "Within SLA" column (source mode): SUP-1 yes, SUP-2 no, SUP-4 yes.
    teams = {t["team"]: t for t in (await alice.client.get(f"{base}/analytics/teams")).json()}
    assert teams["Network"]["incidents"] == 3 and teams["Desktop"]["incidents"] == 2
    filtered = (await alice.client.get(f"{base}/analytics/kpis", params={"team": "Desktop"})).json()
    assert filtered["total_incidents"] == 2
    options = (await alice.client.get(f"{base}/analytics/filters")).json()
    assert set(options["assignment_group"]) == {"Network", "Desktop"}
    for path in ("trend", "sla", "resolution", "backlog", "priority-category"):
        assert (await alice.client.get(f"{base}/analytics/{path}")).status_code == 200, path
    insights = (await alice.client.get(f"{base}/analytics/insights")).json()
    assert insights["available"] is False  # needs an event log; says so rather than inventing findings

    quarantine = (await alice.client.get(f"{base}/quarantine")).json()
    assert len(quarantine) == 4 and all(q["reasons"] for q in quarantine)

    r = await alice.client.get(f"{base}/export/fct_incidents.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.text.count("\n") == 6
    assert (await alice.client.get(f"{base}/export/users.csv")).status_code == 404

    actions = [e["action"] for e in (await alice.client.get(f"/api/orgs/{org}/audit")).json()]
    for a in ("workspace.created", "upload.created", "workspace.mapping_set", "upload.process_requested",
              "export.downloaded"):
        assert a in actions


async def test_original_upload_is_preserved_byte_for_byte(alice, work, svc):
    org, ws, up, base = await loaded_workspace(alice, work)
    files = WorkspaceFiles(svc.data_dir, uuid.UUID(org), uuid.UUID(ws))
    stored = list(files.uploads.iterdir())
    assert len(stored) == 1
    assert stored[0].read_bytes() == export_bytes()
    assert stored[0].stat().st_mode & 0o222 == 0  # read-only on disk


async def test_reupload_of_same_file_is_skipped_and_newer_export_updates(alice, work):
    org, ws, up, base = await loaded_workspace(alice, work)
    r = await upload(alice, org, ws)
    assert (await alice.client.post(f"{base}/uploads/{r.json()['upload']['id']}/process")).status_code == 202
    work()
    assert (await alice.client.get(f"{base}/uploads")).json()[0]["status"] == "skipped"
    newer = export_bytes([["SUP-3", "04/02/2026 08:30", "04/02/2026 20:30", "P3 - Medium", "Resolved", "Desktop",
                           "di", "yes"]])
    r = await upload(alice, org, ws, newer, "export_2.csv")
    await alice.client.post(f"{base}/uploads/{r.json()['upload']['id']}/process")
    work()
    kpis = (await alice.client.get(f"{base}/analytics/kpis")).json()
    assert kpis["total_incidents"] == 5  # SUP-3 updated, not duplicated


async def test_sla_targets_rebuild_and_unknown_stays_unknown(alice, work):
    org, ws, up, base = await loaded_workspace(alice, work)
    r = await alice.client.patch(base, json={"sla_mode": "targets", "sla_targets_hours": {"1": 4, "2": 24}})
    assert r.status_code == 200, r.text
    assert work() == 1  # a rebuild was queued
    sla = {s["segment"]: s for s in (await alice.client.get(f"{base}/analytics/sla")).json()}
    assert sla["Critical"]["sla_compliance"] == 1.0  # 2h vs 4h target
    assert sla["High"]["sla_compliance"] == 0.0  # 48h vs 24h target
    assert sla["Low"]["sla_compliance"] is None  # no target configured: not assumed
    bad = await alice.client.patch(base, json={"sla_targets_hours": {"9": 1}})
    assert bad.status_code == 422


async def test_failed_job_keeps_previous_data(alice, work):
    org, ws, up, base = await loaded_workspace(alice, work)
    before = (await alice.client.get(f"{base}/analytics/kpis")).json()
    broken = export_bytes().replace(b"Priority", b"Urgency")  # mapped column missing
    r = await upload(alice, org, ws, broken, "broken.csv")
    await alice.client.post(f"{base}/uploads/{r.json()['upload']['id']}/process")
    work()
    latest = (await alice.client.get(f"{base}/uploads")).json()[0]
    assert latest["status"] == "failed" and "missing mapped columns" in latest["detail"]
    assert (await alice.client.get(f"{base}/jobs")).json()[0]["status"] == "failed"
    assert (await alice.client.get(f"{base}/analytics/kpis")).json() == before
    # The failed upload can be retried once fixed (e.g. after updating the mapping).
    assert (await alice.client.post(f"{base}/uploads/{latest['id']}/process")).status_code == 202


async def test_cross_tenant_access_is_not_found(alice, bob, work):
    org, ws, up, base = await loaded_workspace(alice, work)
    bob_org = await new_org(bob, "Bob Ltd")
    probes = [
        ("get", base), ("patch", base), ("delete", base), ("get", f"{base}/uploads"),
        ("get", f"{base}/uploads/{up}/suggestion"), ("post", f"{base}/uploads/{up}/process"),
        ("get", f"{base}/jobs"), ("get", f"{base}/analytics/kpis"), ("get", f"{base}/quarantine"),
        ("get", f"{base}/export/fct_incidents.csv"), ("get", f"/api/orgs/{org}/workspaces"),
    ]
    for method, path in probes:
        kwargs = {"json": {}} if method in {"patch"} else {}
        r = await getattr(bob.client, method)(path, **kwargs)
        assert r.status_code == 404, (method, path, r.status_code)
    # Bob's own org path with Alice's workspace id: still not found.
    other = f"/api/orgs/{bob_org}/workspaces/{ws}"
    for path in (other, f"{other}/analytics/kpis", f"{other}/uploads", f"{other}/uploads/{up}/suggestion"):
        assert (await bob.client.get(path)).status_code == 404, path
    r = await bob.client.post(f"/api/orgs/{bob_org}/workspaces/{ws}/uploads",
                              files={"file": ("x.csv", export_bytes(), "text/csv")})
    assert r.status_code == 404


async def test_api_key_access_and_viewer_permissions(alice, app, work):
    org, ws, up, base = await loaded_workspace(alice, work)
    r = await alice.client.post(f"/api/orgs/{org}/api-keys", json={"name": "bi", "role": "viewer"})
    key = r.json()["key"]
    from tests.service.conftest import client_for

    async with client_for(app) as anon:
        assert (await anon.get(f"{base}/analytics/kpis")).status_code == 401
        anon.headers["X-API-Key"] = key
        assert (await anon.get(f"{base}/analytics/kpis")).status_code == 200
        assert (await anon.get(f"{base}/export/fct_incidents.csv")).status_code == 200
        r = await anon.post(f"{base}/uploads", files={"file": ("a.csv", export_bytes(), "text/csv")})
        assert r.status_code == 403
        assert (await anon.delete(base)).status_code == 403

    # A human viewer invited to the org: can read, cannot write or manage.
    r = await alice.client.post(f"/api/orgs/{org}/invitations", json={"email": "vic@example.com", "role": "viewer"})
    assert r.status_code == 201
    vic = await signup(app, "vic@example.com")
    token = token_from(app.state.core.emailer.outbox, "/invitations/accept?token=", "vic@example.com")
    assert (await vic.client.post("/api/invitations/accept", json={"token": token})).status_code == 200
    assert (await vic.client.get(f"{base}/analytics/teams")).status_code == 200
    assert (await vic.client.put(f"{base}/mapping", json={})).status_code in {403, 422}
    assert (await vic.client.post(f"{base}/uploads/{up}/process")).status_code == 403
    assert (await vic.client.patch(base, json={"name": "x"})).status_code == 403
    assert (await vic.client.post(f"/api/orgs/{org}/workspaces", json={"name": "x"})).status_code == 403
    await vic.client.aclose()


async def test_upload_validation(alice, svc):
    org = await new_org(alice)
    ws = await new_ws(alice, org)
    assert (await upload(alice, org, ws, b"", "empty.csv")).status_code == 422
    assert (await upload(alice, org, ws, b"MZ\x90\x00", "tool.exe")).status_code == 415
    big = b"a,b\n" + b"x,y\n" * (svc.max_upload_mb * 1024 * 1024 // 4 + 10)
    assert (await upload(alice, org, ws, big, "big.csv")).status_code == 413
    assert (await upload(alice, org, ws, b"\xff\xfe\x00garbage\x00", "bad.csv")).status_code == 422
    r = await upload(alice, org, ws, export_bytes(), "../../../etc/passwd.csv")
    assert r.status_code == 201 and r.json()["upload"]["filename"] == "passwd.csv"
    # Nothing but the one accepted file was left on disk.
    files = list((svc.data_dir / "orgs").rglob("uploads/*"))
    assert len(files) == 1


async def test_csv_export_neutralises_formulas(alice, work):
    rows = [["=HYPERLINK(\"http://x\")", "03/02/2026 09:00", "03/02/2026 11:00", "P1 - Critical", "Closed",
             "+cmd", "ana", "yes"]]
    org = await new_org(alice)
    ws = await new_ws(alice, org)
    base = f"/api/orgs/{org}/workspaces/{ws}"
    body = (await upload(alice, org, ws, export_bytes(rows))).json()
    draft = body["suggestion"]["profile_draft"]
    draft["state_values"] = {"Closed": "Closed"}
    await alice.client.put(f"{base}/mapping", json=draft)
    await alice.client.post(f"{base}/uploads/{body['upload']['id']}/process")
    work()
    text_ = (await alice.client.get(f"{base}/export/fct_incidents.csv")).text
    assert "'=HYPERLINK" in text_ and "'+cmd" in text_
    assert "\n=HYPERLINK" not in text_ and ",+cmd" not in text_


async def test_retention_deletes_originals_but_keeps_analytics(alice, work, app, svc):
    org, ws, up, base = await loaded_workspace(alice, work)
    assert (await alice.client.patch(base, json={"retention_days": 30})).status_code == 200
    db = app.state.core.db
    assert purge_expired_originals(db, svc) == 0  # not old enough yet
    with db.sync_session() as s:
        s.execute(update(Upload).values(created_at=datetime.now(UTC) - timedelta(days=31)))
        s.commit()
    assert purge_expired_originals(db, svc) == 1
    assert not list((svc.data_dir / "orgs").rglob("uploads/*"))
    listed = (await alice.client.get(f"{base}/uploads")).json()[0]
    assert listed["original_deleted_at"] is not None
    assert (await alice.client.get(f"{base}/uploads/{up}/suggestion")).status_code == 410
    assert (await alice.client.get(f"{base}/analytics/kpis")).json()["total_incidents"] == 5


async def test_workspace_and_org_deletion_remove_files(alice, work, svc):
    org, ws, up, base = await loaded_workspace(alice, work)
    org_dir = svc.data_dir / "orgs" / org
    assert (org_dir / ws / "warehouse.duckdb").exists()
    assert (await alice.client.delete(base)).status_code == 204
    assert not (org_dir / ws).exists()
    assert (await alice.client.get(base)).status_code == 404
    ws2 = await new_ws(alice, org)
    await upload(alice, org, ws2)
    assert (org_dir / ws2).exists()
    assert (await alice.client.delete(f"/api/orgs/{org}")).status_code == 204
    assert not org_dir.exists()


async def test_sample_workspace_uses_event_log_path_with_attribution(alice, work):
    org = await new_org(alice)
    r = await alice.client.post(f"/api/orgs/{org}/workspaces/sample")
    assert r.status_code == 201, r.text
    ws = r.json()
    assert ws["source_format"] == "event_log" and "CC BY 4.0" in ws["attribution"]
    assert work() == 1
    base = f"/api/orgs/{org}/workspaces/{ws['id']}"
    uploads = (await alice.client.get(f"{base}/uploads")).json()
    assert uploads[0]["status"] == "loaded" and uploads[0]["rows_quarantined"] > 0
    kpis = (await alice.client.get(f"{base}/analytics/kpis")).json()
    assert kpis["total_incidents"] > 0
    insights = (await alice.client.get(f"{base}/analytics/insights")).json()
    assert insights["available"] is True and insights["findings"]
    # Event-log workspaces keep the source system's SLA flag.
    assert (await alice.client.patch(base, json={"sla_mode": "targets"})).status_code == 422
