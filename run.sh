#!/usr/bin/env bash
# One command: Postgres up, schema seeded, front end built, API on :8000.
set -euo pipefail
cd "$(dirname "$0")"

PORT="${PORT:-8000}"
export DATABASE_URL="${DATABASE_URL:-postgresql://sure:sure@127.0.0.1:5432/sure}"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[33m%s\033[0m\n' "$*"; }

python3 - <<'PY' || { echo "Python 3.10 or newer is required."; exit 1; }
import sys
raise SystemExit(0 if sys.version_info >= (3, 10) else 1)
PY

# 1. Python environment
if [ ! -d .venv ]; then
  bold "Creating .venv"
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
. .venv/bin/activate
if [ ! -f .venv/.deps-ok ]; then
  bold "Installing Python dependencies"
  pip install --quiet --disable-pip-version-check -r requirements.txt
  touch .venv/.deps-ok
fi

# 2. Postgres
db_up() {
  python3 - <<'PY'
import os, sys, psycopg2
try:
    psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=3).close()
except Exception:
    raise SystemExit(1)
PY
}

if db_up; then
  bold "Postgres: reachable at $DATABASE_URL"
elif command -v docker >/dev/null 2>&1; then
  bold "Postgres: starting the Docker container"
  docker compose up -d db
  printf "Waiting for Postgres"
  for _ in $(seq 1 40); do
    if db_up; then echo " up."; break; fi
    printf "."; sleep 2
  done
  if ! db_up; then
    warn "Postgres did not come up. Check: docker compose logs db"
    exit 1
  fi
else
  warn "Postgres is not reachable at $DATABASE_URL and Docker is not installed."
  cat <<'MSG'

  Without Docker, use a local Postgres:

    brew install postgresql@16
    brew services start postgresql@16
    createdb sure
    export DATABASE_URL="postgresql://$(whoami)@localhost:5432/sure"
    ./run.sh

MSG
  exit 1
fi

# 3. Schema and seed (skipped when the book is already there)
python3 scripts/init_db.py --if-empty

# 4. Front end: use the committed build, or rebuild it when npm is available
if [ ! -d web/dist ]; then
  if command -v npm >/dev/null 2>&1; then
    bold "Building the front end"
    (cd web && npm install --no-fund --no-audit && npm run build)
  else
    warn "web/dist is missing and npm is not installed; the API will run without the UI."
  fi
fi

# 5. Serve
bold "Customer app  http://localhost:$PORT/"
bold "Admin console http://localhost:$PORT/admin"
bold "API docs      http://localhost:$PORT/docs"
echo
exec uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
