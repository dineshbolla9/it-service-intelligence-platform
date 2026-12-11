"use client";

import { api, type Workspace } from "@/lib/api";
import { useLoad } from "@/lib/hooks";

interface Q { file: string; row: number; reasons: string; record_json: string }

export default function QuarantineTab({ ws, base }: { ws: Workspace; base: string }) {
  const q = useLoad(() => api<Q[]>(`${base}/quarantine?limit=500`), [base, ws.last_refreshed_at]);
  if (!ws.has_data) return <p className="muted">Nothing loaded yet.</p>;
  return (
    <section className="card">
      <h2>Quarantined rows</h2>
      <p className="muted small">Rows from your files that did not meet the confirmed mapping or data rules. They are kept exactly as uploaded and are not in the analytics. Fix them in your source system and upload a newer export, or adjust the mapping. Showing the most recent 500.</p>
      {q.error && <p className="error">{q.error}</p>}
      {q.data?.length === 0 && <p className="muted">No rows were quarantined.</p>}
      {!!q.data?.length && (
        <div className="table-wrap">
          <table>
            <thead><tr><th>File</th><th className="num">Row</th><th>Reasons</th><th>Original values</th></tr></thead>
            <tbody>{q.data.map((r, i) => (
              <tr key={i}>
                <td className="small">{r.file}</td><td className="num">{r.row}</td><td className="small">{r.reasons}</td>
                <td className="small muted" style={{ maxWidth: 480, wordBreak: "break-word" }}>{r.record_json.slice(0, 400)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
