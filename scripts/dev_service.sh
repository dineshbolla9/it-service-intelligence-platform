#!/usr/bin/env bash
# Run the web service API locally against the docker-compose PostgreSQL and MailHog.
# Development only: a random secret is generated on every start, and the database password below is the
# throwaway one from docker-compose.yml. Never use these values outside your own machine.
set -euo pipefail
cd "$(dirname "$0")/.."
export APP_ENV=development
export APP_DATABASE_URL="${APP_DATABASE_URL:-postgresql+psycopg://itsi:itsi_dev_only@localhost:55432/itsi}"
export APP_SECRET_KEY="${APP_SECRET_KEY:-$(openssl rand -hex 32)}"
export APP_BASE_URL="${APP_BASE_URL:-http://localhost:3000}"
export APP_SMTP_HOST="${APP_SMTP_HOST:-localhost}" APP_SMTP_PORT="${APP_SMTP_PORT:-1025}"
export APP_COOKIE_SECURE=false
export APP_TRUSTED_PROXY=true   # requests arrive through the Next.js server, which sets X-Forwarded-For
export ITSI_DATA_DIR="${ITSI_DATA_DIR:-data/tenants}"
.venv/bin/alembic upgrade head
exec .venv/bin/uvicorn itsi.service.main:app --host 127.0.0.1 --port "${PORT:-8000}"
