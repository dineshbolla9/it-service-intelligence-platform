"use client";

import { useEffect, useRef, useState } from "react";
import { api, type Job, type Suggestion, type Upload, type Workspace } from "@/lib/api";
import { bytes, num, when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/hooks";
import MappingEditor from "./MappingEditor";

const STATUS: Record<string, string> = {
  uploaded: "uploaded, not loaded", queued: "waiting to load", loaded: "loaded", skipped: "skipped (same file already loaded)", failed: "failed",
};

export default function DataTab({ ws, base, canWrite, onChanged }: { ws: Workspace; base: string; canWrite: boolean; onChanged: () => void }) {
  const uploads = useLoad(() => api<Upload[]>(`${base}/uploads`), [base]);
  const jobs = useLoad(() => api<Job[]>(`${base}/jobs`), [base]);
  const [file, setFile] = useState<File | null>(null);
  const [mapping, setMapping] = useState<{ uploadId: string; suggestion: Suggestion } | null>(null);
  const act = useAction();
  const input = useRef<HTMLInputElement>(null);
  const active = jobs.data?.some((j) => j.status === "queued" || j.status === "running");

  // While a job is queued or running, poll until it finishes, then refresh the workspace.
  const reloadJobs = jobs.reload, reloadUploads = uploads.reload;
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => { reloadJobs(); reloadUploads(); }, 2500);
    return () => clearInterval(t);
  }, [active, reloadJobs, reloadUploads]);

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    const res = await act.run(() => api<{ upload: Upload; suggestion: Suggestion | null }>(`${base}/uploads`, { method: "POST", body }));
    if (!res) return;
    setFile(null);
    if (input.current) input.current.value = "";
    uploads.reload();
    if (res.suggestion) setMapping({ uploadId: res.upload.id, suggestion: res.suggestion });
  }
  async function openMapping(u: Upload) {
    const s = await act.run(() => api<Suggestion>(`${base}/uploads/${u.id}/suggestion`));
    if (s) setMapping({ uploadId: u.id, suggestion: s });
  }
  async function process(u: Upload) {
    if (await act.run(() => api(`${base}/uploads/${u.id}/process`, { method: "POST" }).then(() => true))) { uploads.reload(); jobs.reload(); }
  }
  const accept = ws.source_format === "snapshot" ? ".csv,.xlsx,.parquet,.json,.jsonl" : ".csv,.parquet,.json,.jsonl";

  return (
    <>
      {canWrite && !mapping && (
        <form className="card" onSubmit={upload}>
          <h2>Upload data</h2>
          <p className="muted small">
            {ws.source_format === "snapshot"
              ? "An incident export with one row per incident (CSV, Excel .xlsx, Parquet or JSON). Upload newer exports at any time: the latest row for each incident wins, and earlier uploads stay on record."
              : "A ServiceNow incident audit-log extract in the 36-column UCI layout (CSV, Parquet or JSON)."}
            {" "}The original file is stored unchanged.
          </p>
          <div className="row">
            <input ref={input} type="file" accept={accept} aria-label="File to upload" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <button className="primary" disabled={!file || act.busy}>{act.busy ? "Uploading…" : "Upload"}</button>
          </div>
        </form>
      )}
      {act.error && <p className="error" role="alert">{act.error}</p>}
      {mapping && (
        <MappingEditor base={base} uploadId={mapping.uploadId} suggestion={mapping.suggestion} current={ws.mapping} canProcess={canWrite}
          onSaved={() => { setMapping(null); uploads.reload(); jobs.reload(); onChanged(); }} onCancel={() => setMapping(null)} />
      )}

      <section className="card">
        <h2>Uploads</h2>
        {uploads.data?.length === 0 && <p className="muted">No files uploaded yet.</p>}
        {!!uploads.data?.length && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>File</th><th>Uploaded</th><th>Status</th><th className="num">Rows read</th><th className="num">Loaded</th><th className="num">Quarantined</th><th /></tr></thead>
              <tbody>
                {uploads.data.map((u) => (
                  <tr key={u.id}>
                    <td>{u.filename}<div className="muted small">{bytes(u.size_bytes)} · SHA-256 {u.sha256.slice(0, 12)}…{u.original_deleted_at && " · original deleted (retention)"}</div></td>
                    <td className="small">{when(u.created_at)}</td>
                    <td><span className={`badge ${u.status === "loaded" ? "ok" : u.status === "failed" ? "bad" : ""}`}>{STATUS[u.status] ?? u.status}</span>{u.detail && <div className="small muted" style={{ maxWidth: 320 }}>{u.detail}</div>}</td>
                    <td className="num">{num(u.rows_read)}</td><td className="num">{num(u.rows_loaded)}</td><td className="num">{num(u.rows_quarantined)}</td>
                    <td>
                      {canWrite && !u.original_deleted_at && (u.status === "uploaded" || u.status === "failed") && (
                        <span className="row">
                          {ws.source_format === "snapshot" && <button onClick={() => openMapping(u)} disabled={act.busy}>Review mapping</button>}
                          {(ws.source_format === "event_log" || ws.mapping) && <button className="primary" onClick={() => process(u)} disabled={act.busy}>Load</button>}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card">
        <div className="row" style={{ justifyContent: "space-between" }}><h2 style={{ margin: 0 }}>Processing jobs</h2><button onClick={() => jobs.reload()}>Refresh</button></div>
        {active && <p className="muted small">A job is running. This list updates automatically.</p>}
        {jobs.data?.length === 0 && <p className="muted">No jobs yet.</p>}
        {!!jobs.data?.length && (
          <table>
            <thead><tr><th>Job</th><th>Status</th><th>Requested</th><th>Finished</th></tr></thead>
            <tbody>{jobs.data.map((j) => (
              <tr key={j.id}>
                <td>{j.kind === "rebuild" ? "Recalculate analytics" : "Load upload"}</td>
                <td><span className={`badge ${j.status === "succeeded" ? "ok" : j.status === "failed" ? "bad" : ""}`}>{j.status}</span>{j.error && <div className="small muted" style={{ maxWidth: 420, whiteSpace: "pre-wrap" }}>{j.error.slice(0, 600)}</div>}</td>
                <td className="small">{when(j.created_at)}</td><td className="small">{when(j.finished_at)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </section>
    </>
  );
}
