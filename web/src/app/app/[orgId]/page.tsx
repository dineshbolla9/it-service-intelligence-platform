"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { api, atLeast, type Org, type Workspace } from "@/lib/api";
import { when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/hooks";

export default function OrgHome() {
  const { orgId } = useParams<{ orgId: string }>();
  const router = useRouter();
  const org = useLoad(() => api<Org>(`/api/orgs/${orgId}`), [orgId]);
  const ws = useLoad(() => api<Workspace[]>(`/api/orgs/${orgId}/workspaces`), [orgId]);
  const [name, setName] = useState("");
  const [format, setFormat] = useState<"snapshot" | "event_log">("snapshot");
  const create = useAction();
  const sample = useAction();
  const canManage = atLeast(org.data?.role, "admin");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const w = await create.run(() => api<Workspace>(`/api/orgs/${orgId}/workspaces`, { method: "POST", json: { name, source_format: format } }));
    if (w) router.push(`/app/${orgId}/w/${w.id}?tab=data`);
  }
  async function addSample() {
    const w = await sample.run(() => api<Workspace>(`/api/orgs/${orgId}/workspaces/sample`, { method: "POST" }));
    if (w) router.push(`/app/${orgId}/w/${w.id}?tab=data`);
  }

  if (org.error) return <p className="error">{org.error}</p>;
  return (
    <>
      <div className="crumbs"><Link href="/app">Organisations</Link></div>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>{org.data?.name ?? "…"}</h1>
        <span className="row">
          <span className="badge">your role: {org.data?.role}</span>
          <Link className="button" href={`/app/${orgId}/settings`}>Members & settings</Link>
        </span>
      </div>
      <h2>Workspaces</h2>
      {ws.error && <p className="error">{ws.error}</p>}
      {ws.data?.length === 0 && <p className="muted">No workspaces yet.{canManage ? " Create one for each service desk or data source." : " Ask an admin to create one."}</p>}
      {!!ws.data?.length && (
        <div className="card">
          <table>
            <thead><tr><th>Name</th><th>Source</th><th>Data</th><th>Last refreshed</th></tr></thead>
            <tbody>
              {ws.data.map((w) => (
                <tr key={w.id}>
                  <td><Link href={`/app/${orgId}/w/${w.id}`}>{w.name}</Link>{w.is_sample && <span className="badge" style={{ marginLeft: 8 }}>sample</span>}</td>
                  <td>{w.source_format === "snapshot" ? "Incident export (mapped)" : "ServiceNow event log"}</td>
                  <td>{w.has_data ? "loaded" : "empty"}</td>
                  <td>{when(w.last_refreshed_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {canManage && (
        <div className="grid cols-2">
          <form className="card" onSubmit={submit}>
            <h2>New workspace</h2>
            <div className="field"><label htmlFor="wsname">Name</label><input id="wsname" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Global service desk" /></div>
            <div className="field">
              <label htmlFor="fmt">Data source</label>
              <select id="fmt" value={format} onChange={(e) => setFormat(e.target.value as typeof format)}>
                <option value="snapshot">Incident export: one row per incident (any tool; you map the columns)</option>
                <option value="event_log">ServiceNow incident audit log (fixed 36-column layout)</option>
              </select>
              <p className="hint">The source type cannot be changed later.</p>
            </div>
            {create.error && <p className="error">{create.error}</p>}
            <button className="primary" disabled={create.busy}>Create workspace</button>
          </form>
          <div className="card">
            <h2>Try the sample data</h2>
            <p className="muted small">
              Creates a workspace from a public research dataset of ServiceNow incident events (Amaral et al., 2018, UCI Machine
              Learning Repository, CC BY 4.0), if this server has a copy installed.
            </p>
            {sample.error && <p className="error">{sample.error}</p>}
            <button onClick={addSample} disabled={sample.busy}>Create sample workspace</button>
          </div>
        </div>
      )}
    </>
  );
}
