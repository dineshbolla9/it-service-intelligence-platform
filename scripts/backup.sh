#!/usr/bin/env bash
# Back up a running production stack: a PostgreSQL dump plus the tenant files (uploads and models).
# Both are needed for a restore. Usage: scripts/backup.sh [output-dir]   (default: backups/)
# Copy the result off the server (another machine or object storage); a backup on the same disk is not a backup.
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE=(docker compose -f deploy/docker-compose.prod.yml)
[ -n "${COMPOSE_EXTRA_FILE:-}" ] && COMPOSE+=(-f "$COMPOSE_EXTRA_FILE")
COMPOSE+=(--env-file "${ENV_FILE:-deploy/.env.production}")
out="${1:-backups}/$(date -u +%Y%m%dT%H%M%SZ)"
umask 077
mkdir -p "$out"
"${COMPOSE[@]}" exec -T db pg_dump -U itsi -d itsi --format=custom > "$out/itsi.pgdump"
"${COMPOSE[@]}" exec -T api tar -C /app/data -czf - tenants > "$out/tenants.tar.gz"
( cd "$out" && shasum -a 256 itsi.pgdump tenants.tar.gz > SHA256SUMS )
echo "backup written to $out"
