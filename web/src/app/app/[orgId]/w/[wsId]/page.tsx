"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import DataTab from "@/components/workspace/DataTab";
import Overview from "@/components/workspace/Overview";
import QuarantineTab from "@/components/workspace/QuarantineTab";
import SettingsTab from "@/components/workspace/SettingsTab";
import { api, atLeast, type Job, type Org, type Workspace } from "@/lib/api";
import { when } from "@/lib/format";
import { useLoad, useQueryParam } from "@/lib/hooks";

const TABS = [["overview", "Overview"], ["data", "Data"], ["quarantine", "Quarantine"], ["settings", "Settings"]] as const;
type Tab = (typeof TABS)[number][0];

export default function WorkspacePage() {
  const { orgId, wsId } = useParams<{ orgId: string; wsId: string }>();
  const base = `/api/orgs/${orgId}/workspaces/${wsId}`;
  const org = useLoad(() => api<Org>(`/api/orgs/${orgId}`), [orgId]);
  const ws = useLoad(() => api<Workspace>(base), [base]);
  const initial = useQueryParam("tab");
  const [chosen, setChosen] = useState<Tab | null>(null);
  const tab: Tab = chosen ?? (TABS.some(([t]) => t === initial) ? (initial as Tab) : "overview");
  const select = (t: Tab) => {
    setChosen(t);
    window.history.replaceState(null, "", `?tab=${t}`);
  };

  // Follow background jobs from every tab: poll while one is queued or running, then refresh the workspace
  // so all tabs show the recalculated data.
  const jobs = useLoad(() => api<Job[]>(`${base}/jobs`), [base]);
  const reloadWs = ws.reload;
  const active = !!jobs.data?.some((j) => j.status === "queued" || j.status === "running");
  const reloadJobs = jobs.reload;
  const changed = useCallback(() => { reloadWs(); reloadJobs(); }, [reloadWs, reloadJobs]);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(reloadJobs, 2500);
    return () => clearInterval(t);
  }, [active, reloadJobs]);
  const wasActive = useRef(false);
  useEffect(() => {
    if (wasActive.current && !active) reloadWs();
    wasActive.current = active;
  }, [active, reloadWs]);

  if (ws.error) return <p className="error">{ws.error}</p>;
  if (!ws.data) return <p className="muted">Loading…</p>;
  const w = ws.data;
  const role = org.data?.role;
  return (
    <>
      <div className="crumbs"><Link href="/app">Organisations</Link> / <Link href={`/app/${orgId}`}>{org.data?.name ?? "…"}</Link></div>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>{w.name}</h1>
        <span className="muted small">{w.source_format === "snapshot" ? "Incident export" : "ServiceNow event log"} · {active ? "processing…" : `refreshed ${when(w.last_refreshed_at)}`}</span>
      </div>
      {w.attribution && <p className="muted small">{w.attribution}</p>}
      {w.source_format === "snapshot" && !w.mapping && <div className="notice">Upload an export and confirm its column mapping to load data.</div>}
      <div className="tabs" role="tablist">
        {TABS.map(([t, label]) => <button key={t} role="tab" aria-selected={tab === t} onClick={() => select(t)}>{label}</button>)}
      </div>
      {tab === "overview" && <Overview ws={w} base={base} />}
      {tab === "data" && <DataTab ws={w} base={base} canWrite={atLeast(role, "analyst")} onChanged={changed} />}
      {tab === "quarantine" && <QuarantineTab ws={w} base={base} />}
      {tab === "settings" && <SettingsTab ws={w} base={base} orgId={orgId} canManage={atLeast(role, "admin")} onChanged={changed} />}
    </>
  );
}
