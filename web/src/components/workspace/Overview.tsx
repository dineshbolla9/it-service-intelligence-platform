"use client";

import { useState } from "react";
import { BarChart, ChartCard, DataTable, LineChart } from "@/components/Charts";
import { api, qs, type Workspace } from "@/lib/api";
import { hours, num, pct } from "@/lib/format";
import { useLoad } from "@/lib/hooks";

type Row = Record<string, unknown>;
interface Options { priority_label: string[]; category: string[]; assignment_group: string[]; contact_type: string[]; date_min: string | null; date_max: string | null }
interface Filters { start: string; end: string; priority: string[]; category: string[]; team: string[]; channel: string[] }
const EMPTY: Filters = { start: "", end: "", priority: [], category: [], team: [], channel: [] };
const SLA_DIMENSIONS = { priority_label: "Priority", assignment_group: "Team", category: "Category", contact_type: "Channel" } as const;
const EXPORTS = [
  ["fct_incidents", "Incidents (one row per incident)"], ["mart_team_performance", "Team performance"],
  ["mart_kpi_period", "KPIs by period"], ["mart_backlog_daily", "Daily backlog"],
  ["mart_priority_category", "Priority × category"], ["dim_date", "Date dimension"],
] as const;

function Multi({ id, label, options, value, onChange }: { id: string; label: string; options: string[]; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} multiple value={value} onChange={(e) => onChange(Array.from(e.target.selectedOptions, (o) => o.value))}>
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    </div>
  );
}

export default function Overview({ ws, base }: { ws: Workspace; base: string }) {
  const a = `${base}/analytics`;
  const options = useLoad(() => api<Options>(`${a}/filters`), [a, ws.last_refreshed_at]);
  const [draft, setDraft] = useState<Filters>(EMPTY);
  const [f, setF] = useState<Filters>(EMPTY);
  const [dim, setDim] = useState<keyof typeof SLA_DIMENSIONS>("priority_label");
  const [grain, setGrain] = useState<"week" | "month">("week");
  const q = qs({ start: f.start, end: f.end, priority: f.priority, category: f.category, team: f.team, channel: f.channel });
  const key = [q, ws.last_refreshed_at];

  const kpis = useLoad(() => api<Row>(`${a}/kpis${q}`), key);
  const trend = useLoad(() => api<Row[]>(`${a}/trend${qs({ grain })}${q.replace("?", "&")}`), [...key, grain]);
  const sla = useLoad(() => api<Row[]>(`${a}/sla${qs({ dimension: dim })}${q.replace("?", "&")}`), [...key, dim]);
  const resolution = useLoad(() => api<Row[]>(`${a}/resolution${q}`), key);
  const backlog = useLoad(() => api<Row[]>(`${a}/backlog${q}`), key);
  const teams = useLoad(() => api<Row[]>(`${a}/teams${q}`), key);
  const insights = useLoad(() => api<{ available: boolean; reason?: string; findings?: { title: string; evidence: string[]; recommendation: string }[]; caveats?: string[] }>(`${a}/insights`), [a, ws.last_refreshed_at]);

  if (!ws.has_data) return <p className="muted">No data loaded yet. Upload a file in the Data tab.</p>;
  const k = kpis.data ?? {};
  const o = options.data;
  const slaNote = ws.source_format === "event_log"
    ? "SLA result recorded by the source system (made_sla)."
    : ws.sla_mode === "source" ? "SLA result taken from the SLA column in your export." : "SLA met when calendar resolution time is within your target for the priority. Priorities without a target are excluded.";

  return (
    <>
      <form className="filters card" onSubmit={(e) => { e.preventDefault(); setF(draft); }}>
        <div className="field"><label htmlFor="fs">Opened from</label><input id="fs" type="date" min={o?.date_min?.slice(0, 10)} max={o?.date_max?.slice(0, 10)} value={draft.start} onChange={(e) => setDraft({ ...draft, start: e.target.value })} /></div>
        <div className="field"><label htmlFor="fe">Opened to</label><input id="fe" type="date" min={o?.date_min?.slice(0, 10)} max={o?.date_max?.slice(0, 10)} value={draft.end} onChange={(e) => setDraft({ ...draft, end: e.target.value })} /></div>
        {!!o?.priority_label.length && <Multi id="fp" label="Priority" options={o!.priority_label} value={draft.priority} onChange={(v) => setDraft({ ...draft, priority: v })} />}
        {!!o?.assignment_group.length && <Multi id="ft" label="Team" options={o!.assignment_group} value={draft.team} onChange={(v) => setDraft({ ...draft, team: v })} />}
        {(o?.category.length ?? 0) > 1 && <Multi id="fc" label="Category" options={o!.category} value={draft.category} onChange={(v) => setDraft({ ...draft, category: v })} />}
        {!!o?.contact_type.length && <Multi id="fch" label="Channel" options={o!.contact_type} value={draft.channel} onChange={(v) => setDraft({ ...draft, channel: v })} />}
        <div className="row">
          <button className="primary" type="submit">Apply filters</button>
          <button type="button" onClick={() => { setDraft(EMPTY); setF(EMPTY); }}>Clear</button>
        </div>
      </form>
      {kpis.error && <p className="error">{kpis.error}</p>}

      <div className="grid kpis" style={{ marginBottom: "1rem" }}>
        <div className="tile"><div className="label">Incidents</div><div className="value">{num(k.total_incidents as number)}</div></div>
        <div className="tile"><div className="label">Open now</div><div className="value">{num(k.open_incidents as number)}</div></div>
        <div className="tile"><div className="label">SLA compliance (resolved)</div><div className="value">{pct(k.sla_compliance_rate as number)}</div></div>
        <div className="tile"><div className="label">Median resolution time</div><div className="value">{hours(k.mttr_hours_median as number)}</div></div>
        <div className="tile"><div className="label">Median first response</div><div className="value">{hours(k.first_response_hours_median as number)}</div></div>
        <div className="tile"><div className="label">Reassignment rate</div><div className="value">{pct(k.reassignment_rate as number)}</div></div>
      </div>
      <p className="muted small">{slaNote} Data as of {String(k.data_as_of ?? "—").slice(0, 16).replace("T", " ")}. “—” means the export has no data for that measure.</p>

      <div className="grid cols-2">
        <ChartCard
          title={`Incidents opened and resolved per ${grain}`}
          caption="Hover for values. The latest period may be incomplete."
          chart={<>
            <div className="row small" style={{ marginBottom: 6 }}>
              <label htmlFor="grain" style={{ margin: 0 }}>Period</label>
              <select id="grain" style={{ width: "auto" }} value={grain} onChange={(e) => setGrain(e.target.value as "week" | "month")}><option value="week">week</option><option value="month">month</option></select>
            </div>
            <LineChart rows={trend.data ?? []} x="period" yFormat={(v) => num(v)} series={[
              { key: "opened", label: "Opened", color: "var(--series-1)", format: (v) => num(v) },
              { key: "resolved", label: "Resolved", color: "var(--series-2)", format: (v) => num(v) },
            ]} />
          </>}
          table={<DataTable rows={trend.data ?? []} columns={[{ key: "period", label: "Period" }, { key: "opened", label: "Opened", num: true }, { key: "resolved", label: "Resolved", num: true }, { key: "sla_compliance", label: "SLA", num: true, format: (v: number) => pct(v) }, { key: "mttr_median", label: "Median resolution", num: true, format: (v: number) => hours(v) }]} />}
        />
        <ChartCard
          title={`SLA compliance by ${SLA_DIMENSIONS[dim].toLowerCase()}`}
          caption="Resolved incidents only. Hover a bar for counts."
          chart={<>
            <div className="row small" style={{ marginBottom: 6 }}>
              <label htmlFor="dim" style={{ margin: 0 }}>Group by</label>
              <select id="dim" style={{ width: "auto" }} value={dim} onChange={(e) => setDim(e.target.value as typeof dim)}>
                {Object.entries(SLA_DIMENSIONS).map(([k2, v]) => <option key={k2} value={k2}>{v}</option>)}
              </select>
            </div>
            <BarChart rows={(sla.data ?? []).slice(0, 12)} label="segment" value="sla_compliance" max={1} format={(v) => pct(v)}
              note={(r) => `${num(r.incidents as number)} resolved · ${num(r.sla_breaches as number)} breaches · median ${hours(r.mttr_median as number)}`} />
          </>}
          table={<DataTable rows={sla.data ?? []} columns={[{ key: "segment", label: SLA_DIMENSIONS[dim] }, { key: "incidents", label: "Resolved", num: true }, { key: "sla_compliance", label: "SLA", num: true, format: (v: number) => pct(v) }, { key: "sla_breaches", label: "Breaches", num: true }, { key: "mttr_median", label: "Median resolution", num: true, format: (v: number) => hours(v) }]} />}
        />
        <ChartCard
          title="Open backlog per day"
          caption="Incidents open at the end of each day."
          chart={<LineChart rows={backlog.data ?? []} x="date_day" yFormat={(v) => num(v)} series={[
            { key: "open_backlog", label: "Open", color: "var(--series-1)", format: (v) => num(v) },
            { key: "aged_over_30_days", label: "Open > 30 days", color: "var(--series-2)", format: (v) => num(v) },
          ]} />}
          table={<DataTable rows={backlog.data ?? []} columns={[{ key: "date_day", label: "Day" }, { key: "open_backlog", label: "Open", num: true }, { key: "aged_over_30_days", label: "Open > 30 days", num: true }]} />}
        />
        <ChartCard
          title="Resolution time"
          caption="Number of incidents per resolution-time band."
          chart={<BarChart rows={resolution.data ?? []} label="resolution_band" value="incidents" format={(v) => num(v)} />}
          table={<DataTable rows={resolution.data ?? []} columns={[{ key: "resolution_band", label: "Band" }, { key: "incidents", label: "Incidents", num: true }]} />}
        />
      </div>

      <section className="card">
        <h2>Teams</h2>
        <DataTable rows={teams.data ?? []} columns={[
          { key: "team", label: "Team" }, { key: "incidents", label: "Incidents", num: true },
          { key: "sla_compliance", label: "SLA", num: true, format: (v: number) => pct(v) },
          { key: "mttr_median_hours", label: "Median resolution", num: true, format: (v: number) => hours(v) },
          { key: "first_response_median_hours", label: "Median first response", num: true, format: (v: number) => hours(v) },
          { key: "avg_reassignments", label: "Avg reassignments", num: true, format: (v: number) => num(v, 2) },
          { key: "reopen_rate", label: "Reopen rate", num: true, format: (v: number) => pct(v) },
        ]} />
      </section>

      <section className="card">
        <h2>Findings</h2>
        {insights.data && !insights.data.available && <p className="muted">{insights.data.reason}</p>}
        {insights.data?.findings?.map((fd) => (
          <div key={fd.title} style={{ marginBottom: "1rem" }}>
            <h3>{fd.title}</h3>
            <ul>{fd.evidence.map((ev) => <li key={ev} className="small">{ev}</li>)}</ul>
            <p className="small"><strong>Suggested action:</strong> {fd.recommendation}</p>
          </div>
        ))}
        {!!insights.data?.caveats?.length && <><h3>Caveats</h3><ul>{insights.data.caveats.map((c) => <li key={c} className="small muted">{c}</li>)}</ul></>}
      </section>

      <section className="card">
        <h2>Export</h2>
        <p className="muted small">CSV of the full table (filters above do not apply). Downloads are recorded in the audit log.</p>
        <div className="row">{EXPORTS.map(([t, label]) => <a key={t} className="button" href={`${base}/export/${t}.csv`} download>{label}</a>)}</div>
      </section>
    </>
  );
}
