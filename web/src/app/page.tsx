import Link from "next/link";
import Brand from "@/components/Brand";

export default function Home() {
  return (
    <div className="container" style={{ maxWidth: 860 }}>
      <header className="row" style={{ justifyContent: "space-between", margin: "1rem 0 3rem" }}>
        <Brand />
        <span className="row"><Link href="/login">Sign in</Link><Link className="button primary" href="/register">Create account</Link></span>
      </header>
      <h1 style={{ fontSize: "2.1rem" }}>Incident analytics from your own service-desk exports</h1>
      <p className="muted" style={{ fontSize: "1.1rem" }}>
        Upload an incident export from your ticketing tool, confirm how its columns map, and get SLA, resolution-time,
        backlog and team metrics built by a tested dbt pipeline.
      </p>
      <div className="grid cols-2" style={{ marginTop: "2rem" }}>
        <div className="card"><h3>Your data, checked</h3><p className="muted">You confirm the column and value mapping before anything loads. Rows that break it are quarantined with the reason and shown to you, never dropped silently.</p></div>
        <div className="card"><h3>Originals kept</h3><p className="muted">Uploaded files are stored unchanged with a SHA-256 fingerprint. You choose how long originals are retained.</p></div>
        <div className="card"><h3>Your SLA rules</h3><p className="muted">Use the SLA flag from your own tool, or set resolution targets per priority. Nothing is assumed where you have not configured a target.</p></div>
        <div className="card"><h3>Built for teams</h3><p className="muted">Organisations with owner, admin, analyst and viewer roles, invitations, read-only API keys for BI tools, and an audit log.</p></div>
      </div>
      <p className="muted small" style={{ marginTop: "2rem" }}>
        This is a pre-release product under development. There are no paid plans yet.
      </p>
      <footer className="footer">Verenta Incident Insight · built and maintained by Dinesh Bolla ·{" "}
        <a href="https://github.com/dineshbolla9/it-service-intelligence-platform">Source on GitHub</a> · Sample data: UCI incident
        management event log, CC BY 4.0</footer>
    </div>
  );
}
