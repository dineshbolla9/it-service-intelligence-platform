"use client";

import { useMemo, useState } from "react";
import { DataTable } from "@/components/Charts";
import { api, type MappingProfile, type Suggestion } from "@/lib/api";
import { pct } from "@/lib/format";
import { useAction } from "@/lib/hooks";

const FIELDS: { key: string; label: string; required?: boolean; hint?: string }[] = [
  { key: "incident_id", label: "Incident ID", required: true },
  { key: "opened_at", label: "Opened at", required: true },
  { key: "priority", label: "Priority", required: true },
  { key: "state", label: "Status", required: true },
  { key: "resolved_at", label: "Resolved at" },
  { key: "closed_at", label: "Closed at" },
  { key: "first_response_at", label: "First response at" },
  { key: "updated_at", label: "Last updated at", hint: "Used to pick the newest row when an incident appears in several uploads." },
  { key: "assignment_group", label: "Team / assignment group" },
  { key: "assigned_to", label: "Assignee" },
  { key: "category", label: "Category" },
  { key: "subcategory", label: "Subcategory" },
  { key: "contact_type", label: "Channel" },
  { key: "closed_code", label: "Resolution code" },
  { key: "reassignment_count", label: "Reassignment count" },
  { key: "reopen_count", label: "Reopen count" },
  { key: "sla_met", label: "SLA met (yes/no)", hint: "Only needed if you use your tool's own SLA result." },
];
const FORMATS: [string, string][] = [
  ["ISO8601", "ISO 8601 (2026-02-03T09:00:00)"], ["%d/%m/%Y %H:%M", "day/month/year hour:minute"],
  ["%d/%m/%Y %H:%M:%S", "day/month/year h:m:s"], ["%m/%d/%Y %H:%M", "month/day/year hour:minute"],
  ["%m/%d/%Y %H:%M:%S", "month/day/year h:m:s"], ["%d-%m-%Y %H:%M", "day-month-year hour:minute"],
  ["%d.%m.%Y %H:%M", "day.month.year hour:minute"], ["%d/%m/%Y", "day/month/year (date only)"], ["%m/%d/%Y", "month/day/year (date only)"],
];
const PRIORITIES = [[1, "1 Critical"], [2, "2 High"], [3, "3 Moderate"], [4, "4 Low"]] as const;
const STATES = ["New", "Active", "Awaiting", "Resolved", "Closed"];

interface Preview { rows: number; rows_valid: number; rows_quarantined: number; reason_counts: Record<string, number>; sample_issues: { row: number; reasons: string[] }[]; sample_valid: Record<string, unknown>[] }

export default function MappingEditor({ base, uploadId, suggestion, current, canProcess, onSaved, onCancel }: {
  base: string; uploadId: string; suggestion: Suggestion; current: MappingProfile | null; canProcess: boolean;
  onSaved: () => void; onCancel: () => void;
}) {
  const draft = suggestion.profile_draft;
  const columns = useMemo(() => Object.keys(suggestion.sample_rows[0] ?? {}).concat(suggestion.unmapped_columns).filter((c, i, a) => a.indexOf(c) === i), [suggestion]);
  // Start from the confirmed workspace mapping where it fits this file, otherwise from the suggestion.
  const [profile, setProfile] = useState<MappingProfile>(() => {
    if (!current) return draft;
    const cols = Object.fromEntries(Object.entries(current.columns).filter(([, src]) => columns.includes(src)));
    return {
      ...current,
      columns: Object.keys(cols).length ? cols : draft.columns,
      priority_values: { ...draft.priority_values, ...current.priority_values },
      state_values: { ...draft.state_values, ...current.state_values },
    };
  });
  const priorityValues = Array.from(new Set([...Object.keys(draft.priority_values), ...suggestion.priority_values_unmapped, ...Object.keys(profile.priority_values)]));
  const stateValues = Array.from(new Set([...Object.keys(draft.state_values), ...suggestion.state_values_unmapped, ...Object.keys(profile.state_values)]));
  const [preview, setPreview] = useState<Preview | null>(null);
  const act = useAction();
  const [saved, setSaved] = useState(false);

  const setColumn = (field: string, src: string) => {
    const cols = { ...profile.columns };
    if (src) cols[field] = src; else delete cols[field];
    setProfile({ ...profile, columns: cols });
    setPreview(null);
  };
  const setValue = (kind: "priority_values" | "state_values", value: string, mapped: string) => {
    const m: Record<string, string | number> = { ...profile[kind] };
    if (mapped) m[value] = kind === "priority_values" ? Number(mapped) : mapped; else delete m[value];
    setProfile({ ...profile, [kind]: m } as MappingProfile);
    setPreview(null);
  };
  const usedBy = (src: string) => Object.entries(profile.columns).find(([, s]) => s === src)?.[0];

  async function runPreview() {
    const p = await act.run(() => api<Preview>(`${base}/uploads/${uploadId}/preview`, { method: "POST", json: profile }));
    if (p) setPreview(p);
  }
  async function save(andProcess: boolean) {
    const ok = await act.run(async () => {
      await api(`${base}/mapping`, { method: "PUT", json: profile });
      if (andProcess) await api(`${base}/uploads/${uploadId}/process`, { method: "POST" });
      return true;
    });
    if (ok) { setSaved(true); onSaved(); }
  }

  return (
    <section className="card">
      <h2>Confirm the column mapping</h2>
      <p className="muted small">We suggested a mapping from your file&apos;s headers and values. Check every field before loading. Rows whose values do not fit the confirmed mapping are quarantined with the reason, never changed or dropped.</p>
      {suggestion.timestamp_format_ambiguous && (
        <div className="notice">The dates in this file fit both day/month and month/day order. Check the date format below against a date you know.</div>
      )}
      {suggestion.missing_required.length > 0 && <div className="notice">No column was found automatically for: {suggestion.missing_required.join(", ")}. Choose them below.</div>}

      <h3>Columns</h3>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Field</th><th>Column in your file</th><th>Example value</th></tr></thead>
          <tbody>
            {FIELDS.map((fd) => {
              const src = profile.columns[fd.key] ?? "";
              return (
                <tr key={fd.key}>
                  <td>{fd.label}{fd.required && <span className="muted"> (required)</span>}{fd.hint && <div className="hint">{fd.hint}</div>}</td>
                  <td>
                    <select aria-label={`Column for ${fd.label}`} value={src} onChange={(e) => setColumn(fd.key, e.target.value)}>
                      <option value="">{fd.required ? "— choose —" : "— not in my file —"}</option>
                      {columns.map((c) => <option key={c} value={c} disabled={!!usedBy(c) && usedBy(c) !== fd.key}>{c}</option>)}
                    </select>
                  </td>
                  <td className="small muted">{src ? String(suggestion.sample_rows[0]?.[src] ?? "") : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="grid cols-2" style={{ marginTop: "1rem" }}>
        <div>
          <h3>Date format</h3>
          <select aria-label="Date format" value={profile.timestamp_format} onChange={(e) => { setProfile({ ...profile, timestamp_format: e.target.value }); setPreview(null); }}>
            {FORMATS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <p className="hint">{pct(suggestion.timestamp_parse_share)} of “opened at” values in this file fit the suggested format. Times are read as written (no time-zone conversion unless the value carries an offset).</p>
          <h3 style={{ marginTop: "1rem" }}>Empty-value markers</h3>
          <input aria-label="Empty-value markers" value={profile.null_tokens.join(", ")} onChange={(e) => setProfile({ ...profile, null_tokens: e.target.value.split(",").map((s) => s.trim()) })} />
          <p className="hint">Comma-separated values treated as empty, e.g. NULL, N/A, -. An empty cell is always empty.</p>
        </div>
        <div>
          <h3>Priority values</h3>
          <table><tbody>{priorityValues.map((v) => (
            <tr key={v}><td>{v}</td><td>
              <select aria-label={`Priority for ${v}`} value={String(profile.priority_values[v] ?? "")} onChange={(e) => setValue("priority_values", v, e.target.value)}>
                <option value="">— not mapped (quarantine) —</option>
                {PRIORITIES.map(([c, l]) => <option key={c} value={c}>{l}</option>)}
              </select>
            </td></tr>
          ))}</tbody></table>
          <h3 style={{ marginTop: "1rem" }}>Status values</h3>
          <table><tbody>{stateValues.map((v) => (
            <tr key={v}><td>{v}</td><td>
              <select aria-label={`Status for ${v}`} value={profile.state_values[v] ?? ""} onChange={(e) => setValue("state_values", v, e.target.value)}>
                <option value="">— not mapped (quarantine) —</option>
                {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </td></tr>
          ))}</tbody></table>
          <p className="hint">Resolved and Closed count as resolved. Awaiting means waiting on the customer or a third party.</p>
        </div>
      </div>

      {act.error && <p className="error" role="alert">{act.error}</p>}
      <div className="row" style={{ marginTop: "1rem" }}>
        <button onClick={runPreview} disabled={act.busy}>Preview result</button>
        <button className="primary" onClick={() => save(true)} disabled={act.busy || !canProcess}>Save mapping and load this file</button>
        <button onClick={() => save(false)} disabled={act.busy}>Save mapping only</button>
        <button className="link" onClick={onCancel}>Cancel</button>
      </div>
      {saved && <p className="success">Mapping saved.</p>}
      {preview && (
        <div style={{ marginTop: "1rem" }}>
          <h3>Preview (nothing loaded yet)</h3>
          <p>{preview.rows.toLocaleString()} rows: <strong>{preview.rows_valid.toLocaleString()} would load</strong>, {preview.rows_quarantined.toLocaleString()} would be quarantined.</p>
          {Object.keys(preview.reason_counts).length > 0 && (
            <DataTable rows={Object.entries(preview.reason_counts).map(([reason, n]) => ({ reason, n }))} columns={[{ key: "reason", label: "Reason" }, { key: "n", label: "Rows", num: true }]} />
          )}
          {preview.sample_issues.length > 0 && <p className="small muted" style={{ marginTop: 8 }}>First affected file rows: {preview.sample_issues.slice(0, 10).map((i) => i.row).join(", ")}</p>}
        </div>
      )}
    </section>
  );
}
