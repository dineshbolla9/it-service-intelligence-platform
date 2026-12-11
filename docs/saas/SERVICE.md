# Multi-tenant web service

**Readiness stage: Development.** The service runs end to end locally and in Docker and is covered by
automated tests, but it has not been deployed, load-tested, penetration-tested or used by customers. See
[What is not done yet](#what-is-not-done-yet).

The original project is a single-user pipeline and dashboard built on one public dataset. The web service
turns it into a product that organisations can use with **their own** incident exports.

## What a customer can do

1. Create an account (email verification required) and an organisation; invite colleagues by email with a
   role: owner, admin, analyst or viewer.
2. Create a workspace per service desk or data source:
   - **Incident export**: one row per incident, from any tool (CSV, Excel, Parquet, JSON). The service
     suggests how the file's columns and values map onto its incident model, and the customer confirms
     the mapping. A dry run previews how many rows would load or be quarantined, and why, before anything
     is loaded.
   - **ServiceNow incident audit log** in the 36-column UCI layout, with the original event-level
     pipeline (reassignments, first response, reopen rates and findings).
3. Upload files. Originals are stored unchanged (read-only, with a SHA-256 fingerprint). Processing runs as
   a background job. Rows that break the confirmed mapping go to quarantine with the reason, and are
   never dropped or altered.
4. Explore KPIs, trends, SLA by priority, team, category or channel, the backlog, resolution-time bands
   and team tables, with filters. Every chart also has a table view. Download the marts as CSV.
5. Choose the SLA rule: the export's own SLA flag, or per-priority resolution targets in calendar hours.
   A priority without a target has no SLA result; nothing is assumed.
6. Set a retention period for original files, and delete workspaces, organisations or their own account.
7. Create read-only or read-and-upload API keys for BI tools, and review an append-only audit log.

## Architecture

```
browser ──> Next.js (web/)  ── /api/* proxied ──> FastAPI (src/itsi/service) ──> PostgreSQL
                                                     │                          accounts, orgs, roles,
                                                     │                          workspaces, uploads, jobs,
                                                     │                          audit log
                                                     └─ worker thread ──> per-workspace files:
                                                         ingestion + dbt   uploads/ (originals)
                                                                           warehouse.duckdb (dbt marts)
```

- **saas-core** (`packages/saas-core`) holds the shared accounts, organisations, roles, invitations, API
  keys, audit log, CSRF and rate limiting, built on fastapi-users with Argon2 hashing. It is reusable by
  the other two products.
- **Why PostgreSQL and DuckDB together.** PostgreSQL holds the transactional, multi-user state. DuckDB and
  dbt stay the analytics engine, as in the original project: each workspace has its own DuckDB file, so
  tenants are separated physically and dbt runs per workspace. DuckDB allows one writer, so the worker
  builds a copy and swaps it in atomically. Readers never see a half-built warehouse, and a failed job
  leaves the previous data in place.
- **Mapping** (`src/itsi/mapping.py`) converts customer exports to a canonical one-row-per-incident
  contract. dbt's `source_format` variable selects the event-log or snapshot staging path; the marts are
  shared.
- **Jobs** are rows in PostgreSQL, claimed with `FOR UPDATE SKIP LOCKED`; a workspace never runs two at
  once. By default the worker is a thread in the API process; the same code can run as separate
  processes.

## Running it

On a server with HTTPS and backups: see [DEPLOY.md](DEPLOY.md). Locally:

Local development (PostgreSQL and MailHog in Docker, API and web from source):

```bash
docker run -d --name itsi-pg-dev -e POSTGRES_USER=itsi -e POSTGRES_PASSWORD=itsi_dev_only -e POSTGRES_DB=itsi -p 55432:5432 postgres:17-alpine
docker run -d --name itsi-mailhog -p 1025:1025 -p 8025:8025 mailhog/mailhog:v1.0.1
pip install -r requirements-service.txt -e .
scripts/dev_service.sh                       # API on :8000 (runs migrations first)
npm --prefix web install && npm --prefix web run dev   # web on :3000
```

Verification and invitation emails arrive in MailHog at http://localhost:8025.

Everything in containers:

```bash
cp .env.example .env    # then set APP_SECRET_KEY and POSTGRES_PASSWORD (openssl rand -hex 32)
docker compose --profile service up --build
```

Open http://localhost:3000. "Try the sample data" loads 423 incidents from the public UCI dataset
(CC BY 4.0, attribution shown in the app).

## Tests

`pytest tests packages/saas-core/tests` needs a PostgreSQL server (`TEST_DATABASE_ADMIN_URL`, default
the dev container above). Each run creates and drops its own database and applies the real Alembic
migrations. The tests cover:

- **Accounts and sessions.** Verification is required, passwords are stored as Argon2 hashes, the
  password policy is enforced, logout and password reset revoke sessions, and reset tokens work once.
- **Request protection.** CSRF, the IP and per-account rate limits, and the security headers.
- **Tenant isolation.** Every product endpoint is probed with another organisation's IDs and returns 404.
  A mutation check confirmed the tests fail if the organisation filter is removed.
- **Roles.** Viewer, analyst and admin limits, and API keys that cannot administer.
- **Mapping.** Suggestions, validation and quarantine reasons, Excel and CSV parity, and the dbt
  snapshot path with SLA targets.
- **The whole customer flow.** Upload, confirm mapping, process, analytics, export with spreadsheet
  formula neutralisation, failed jobs keeping the previous data, retention, deletion, and the sample
  workspace.

The web app is checked with ESLint, the TypeScript compiler and a production build in CI. Its flows were
exercised manually in a browser against a local stack: sign-up, verification, sign-in, organisation,
workspace, upload, mapping, preview, load, filters, SLA targets, quarantine, export, invitations, API
keys and the viewer role. **There is no automated browser (E2E) test suite yet.**

## What is not done yet

- No automated browser tests, load or performance tests, backup and restore drill, or external security
  review.
- **Rate limits only work on a single server.** They are counted in memory per process, so they only
  hold when one API process is running. A deployment with several processes needs a shared store such as
  Redis. See [SECURITY.md](SECURITY.md).
- No billing. Plans and Stripe (test mode) are a later phase, and no pricing has been decided.
- Emails are plain text. Password changes go through the reset flow; there is no MFA and no SSO.
- **SLA is approximate.** It uses calendar hours: no business hours, holidays or SLA pause states.
  Exports without an SLA column need targets configured.
- **Snapshot workspaces see only the current state of each incident.** Findings that need event history
  (reassignment chains, first response) are not available for them, and the API and UI say so.
- No production deployment. AWS preparation will be documented separately; nothing has been provisioned.
