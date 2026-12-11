# Deploying Verenta Incident Insight

This runs the whole product on **one Linux server** with Docker: PostgreSQL, the API and worker, the web
app, and Caddy in front for HTTPS. Nothing here is deployed yet; choosing and paying for a server and a
domain is the owner's decision.

## What you need

- A server with Docker Engine and Compose v2: 2 vCPU and 4 GB RAM is enough to start; processing an
  upload runs ingestion and the dbt models in a background job.
- A domain name whose DNS A/AAAA record points at the server, and ports 80 and 443 open.
- An SMTP account for verification and invitation e-mails (any provider: your own mail server or a
  transactional e-mail service). Without e-mail nobody can verify an account.

## First deployment

```bash
git clone -b commercial https://github.com/dineshbolla9/it-service-intelligence-platform.git && cd it-service-intelligence-platform
cp deploy/.env.production.example deploy/.env.production && chmod 600 deploy/.env.production
# fill in DOMAIN, POSTGRES_PASSWORD (openssl rand -hex 24), APP_SECRET_KEY (openssl rand -hex 32) and the SMTP settings
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production up -d --build
```

Caddy obtains a Let's Encrypt certificate for `DOMAIN` on first start. Database migrations run when the
API container starts. Then open `https://DOMAIN/register` and create the first account.

The stack refuses to start without the required values, and the API refuses production settings that
are unsafe: plain-HTTP base URL, cookies without `Secure`, a missing SMTP host, or a `@localhost` sender.

## What is exposed

Only Caddy (80 → redirect, 443). PostgreSQL, the API and the Next.js server are reachable only inside the
Compose network. The API's interactive documentation (`/api/docs`) is switched off in production.

## Updating

```bash
git pull
scripts/backup.sh                     # always back up first
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production up -d --build
```

## Backups and restore

`scripts/backup.sh` writes a PostgreSQL dump and an archive of the tenant files (uploaded originals and
each workspace's DuckDB warehouse) with SHA-256 checksums to `backups/<UTC timestamp>/`. **Both parts are needed.** Run it
daily from cron and copy the folder to another machine or to object storage:

```cron
15 2 * * * cd /srv/it-service-intelligence-platform && scripts/backup.sh >> backups/backup.log 2>&1
```

`scripts/restore.sh backups/<timestamp> --yes` verifies the checksums, stops the API and web server,
replaces the database and tenant files, and starts them again. It overwrites current data.

## Rehearsing on your own machine

```bash
umask 077; printf 'DOMAIN=localhost\nPUBLIC_URL=https://localhost:8444\nHTTP_PORT=8082\nHTTPS_PORT=8444\nPOSTGRES_PASSWORD=%s\nAPP_SECRET_KEY=%s\nAPP_SMTP_HOST=mail\nAPP_SMTP_FROM=no-reply@example.com\n' "$(openssl rand -hex 24)" "$(openssl rand -hex 32)" > deploy/.env.rehearsal
docker compose -f deploy/docker-compose.prod.yml -f deploy/compose.rehearsal.yml --env-file deploy/.env.rehearsal up -d --build
```

Open https://localhost:8444 (Caddy's local certificate: accept the browser warning, or trust Caddy's root
certificate). E-mails arrive at http://localhost:8028. Backup and restore against the rehearsal stack with
`ENV_FILE=deploy/.env.rehearsal COMPOSE_EXTRA_FILE=deploy/compose.rehearsal.yml scripts/backup.sh`.

## Verified so far (2026-12-11, rehearsal stack on macOS, Docker Desktop)

- HTTPS through Caddy, HSTS, HTTP → HTTPS redirect, `/api/docs` returns 404, session cookie is
  `HttpOnly; Secure; SameSite=Lax`, e-mail links use the public HTTPS address.
- Full flow over HTTPS in production mode: register → verify by e-mail → sign in → organisation →
  sample workspace → background processing → KPIs → CSV export.
- Backup, delete the workspace rows, restore: both workspaces and their DuckDB warehouses were back.

## Not covered yet

- Not run on a real server or domain; Let's Encrypt issuance is therefore untested here.
- One API process: rate limits are kept in memory, and processing shares the API's worker thread.
- No monitoring or alerting beyond Docker health checks and `restart: unless-stopped`.
- Backups are not encrypted by the script; store them somewhere access-controlled.
