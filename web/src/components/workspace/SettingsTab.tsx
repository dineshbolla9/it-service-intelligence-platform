"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Workspace } from "@/lib/api";
import { useAction } from "@/lib/hooks";

const PRIORITIES = [["1", "Critical"], ["2", "High"], ["3", "Moderate"], ["4", "Low"]] as const;

export default function SettingsTab({ ws, base, orgId, canManage, onChanged }: { ws: Workspace; base: string; orgId: string; canManage: boolean; onChanged: () => void }) {
  const router = useRouter();
  const [name, setName] = useState(ws.name);
  const [mode, setMode] = useState(ws.sla_mode);
  const [targets, setTargets] = useState<Record<string, string>>(Object.fromEntries(Object.entries(ws.sla_targets_hours).map(([k, v]) => [k, String(v)])));
  const [retention, setRetention] = useState(ws.retention_days ? String(ws.retention_days) : "");
  const [msg, setMsg] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const act = useAction();

  async function patch(body: Record<string, unknown>, done: string) {
    setMsg(null);
    if (await act.run(() => api(base, { method: "PATCH", json: body }).then(() => true))) { setMsg(done); onChanged(); }
  }
  function saveSla(e: React.FormEvent) {
    e.preventDefault();
    const t = Object.fromEntries(Object.entries(targets).filter(([, v]) => v.trim() !== "").map(([k, v]) => [k, Number(v)]));
    patch({ sla_mode: mode, sla_targets_hours: t }, ws.has_data ? "Saved. Analytics are being recalculated (see the Data tab)." : "Saved.");
  }
  async function remove(e: React.FormEvent) {
    e.preventDefault();
    if (await act.run(() => api(base, { method: "DELETE" }).then(() => true))) router.replace(`/app/${orgId}`);
  }

  if (!canManage) return <p className="muted">Only organisation admins can change workspace settings.</p>;
  return (
    <>
      {act.error && <p className="error" role="alert">{act.error}</p>}
      {msg && <p className="success">{msg}</p>}
      <form className="card" style={{ maxWidth: 640 }} onSubmit={(e) => { e.preventDefault(); patch({ name }, "Renamed."); }}>
        <h2>Name</h2>
        <div className="field"><input aria-label="Workspace name" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></div>
        <button className="primary" disabled={act.busy}>Rename</button>
      </form>

      {ws.source_format === "snapshot" ? (
        <form className="card" style={{ maxWidth: 640 }} onSubmit={saveSla}>
          <h2>SLA rule</h2>
          <div className="field">
            <label><input type="radio" name="mode" checked={mode === "source"} onChange={() => setMode("source")} /> Use the SLA result in my export (the “SLA met” column)</label>
            <label><input type="radio" name="mode" checked={mode === "targets"} onChange={() => setMode("targets")} /> Calculate from resolution targets per priority</label>
          </div>
          {mode === "targets" && (
            <>
              <table><tbody>{PRIORITIES.map(([code, label]) => (
                <tr key={code}><td>{code} {label}</td><td>
                  <input aria-label={`Target hours for ${label}`} type="number" min="0.1" max="8760" step="0.1" placeholder="no target" value={targets[code] ?? ""} onChange={(e) => setTargets({ ...targets, [code]: e.target.value })} />
                </td><td className="muted small">hours</td></tr>
              ))}</tbody></table>
              <p className="hint">Measured in calendar hours from opened to resolved (or closed). Business hours and pauses are not modelled. Leave a priority empty if it has no target: its incidents then have no SLA result rather than an assumed one.</p>
            </>
          )}
          <button className="primary" disabled={act.busy}>Save SLA rule</button>
        </form>
      ) : (
        <div className="card" style={{ maxWidth: 640 }}><h2>SLA rule</h2><p className="muted small">ServiceNow event logs carry the SLA result recorded by ServiceNow, which is used as is.</p></div>
      )}

      <form className="card" style={{ maxWidth: 640 }} onSubmit={(e) => { e.preventDefault(); patch(retention ? { retention_days: Number(retention) } : { clear_retention: true }, "Retention saved."); }}>
        <h2>Retention of uploaded files</h2>
        <div className="field">
          <label htmlFor="ret">Delete original files after (days)</label>
          <input id="ret" type="number" min={1} max={3650} placeholder="keep until the workspace is deleted" value={retention} onChange={(e) => setRetention(e.target.value)} />
          <p className="hint">Checked hourly. Loaded analytics and quarantined rows stay until you delete the workspace. Once an original is deleted it cannot be re-mapped or reloaded.</p>
        </div>
        <button className="primary" disabled={act.busy}>Save retention</button>
      </form>

      <form className="card" style={{ maxWidth: 640 }} onSubmit={remove}>
        <h2>Delete workspace</h2>
        <p className="muted small">Permanently deletes the uploaded files, the analytics warehouse and the job history of this workspace. This cannot be undone.</p>
        <div className="field"><label htmlFor="d">Type the workspace name to confirm</label><input id="d" value={typed} onChange={(e) => setTyped(e.target.value)} /></div>
        <button className="danger" disabled={act.busy || typed !== ws.name}>Delete workspace</button>
      </form>
    </>
  );
}
