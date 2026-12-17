#!/bin/sh
# The stage demo on this laptop, history import and the learn step on. Guide: docs/finals/LOCAL_DEMO.md
#   ./scripts/demo_local.sh setup    fresh local database, migration 004, seed, sample files
#   ./scripts/demo_local.sh start    both servers, Ctrl+C stops them
#   ./scripts/demo_local.sh reset    back to the starting data, while the servers run
#   ./scripts/demo_local.sh check    is everything up?
set -e
cd "$(dirname "$0")/.."
PATH="$HOME/.docker/bin:$PATH"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
# After .env on purpose: nothing in there can point this demo at another database or bucket.
DB=voltvault_demo
for v in $(env | sed -n 's/^\(B2_[A-Z_]*\)=.*/\1/p') VERCEL PGHOST PGHOSTADDR PGSERVICE; do unset "$v"; done
export DATABASE_URL="postgresql://battery:local-demo-only@127.0.0.1:5432/$DB"
# No AI model on stage: a local one reads the 24 notes of the sample feed one by one and
# blocks sign-in meanwhile. Photos use the in-browser reader. DEMO_AI=on keeps the models.
if [ "${DEMO_AI:-off}" != on ]; then
  unset AI_BASE_URL AI_API_KEY AI_VISION_MODEL AI_CHAT_MODEL ANTHROPIC_API_KEY LANGSMITH_TRACING || true
fi
export DEMO_MODE=true DATA_MODE="${DEMO_DATA_MODE:-live}" ASSESSMENT_DATE=2026-12-17 COOKIE_SECURE=false
# Dealer sharing is not part of the product, whatever .env says (docs/finals/BATTERY_NETWORK.md).
export FEATURE_BATTERY_LEDGER=off FEATURE_COHORT_MODEL=off
export FEATURE_BULK_CONNECTOR=on FEATURE_TEKION_LEARN=on
export NETWORK_STORE_DIR="$PWD/data/network-store"
# Local-only values, the same at every start so sign-ins and the ledger survive a restart.
export SESSION_SECRET=local-demo-only-session-secret LEDGER_SALT=local-demo-only-ledger-salt ADMIN_TOKEN=local-demo-only
export PUBLIC_BASE_URL="${DEMO_PUBLIC_URL:-http://localhost:5173}"
API=http://127.0.0.1:8000
sql() { docker compose exec -T -e PGOPTIONS="-c client_min_messages=warning" db psql -q -U battery -v ON_ERROR_STOP=1 "$@"; }

case "${1:-}" in
setup)
  if curl -s -o /dev/null "$API/api/health"; then echo "Stop the servers first (Ctrl+C in their window)." >&2; exit 1; fi
  docker compose up -d --wait db
  sql -d postgres -c "DROP DATABASE IF EXISTS $DB WITH (FORCE)" -c "CREATE DATABASE $DB"
  .venv/bin/python -c "import apps.api.app.main" 2>/dev/null
  sql -d "$DB" --single-transaction < apps/api/migrations/004_battery_network.sql
  for f in network_50k.csv.gz network_50k.drift.csv network_1m.csv.gz; do
    [ -f "data/synthetic/$f" ] || { echo "data/synthetic/$f is missing. See LOCAL_DEMO.md, section 1." >&2; exit 1; }
  done
  .venv/bin/python -m scripts.synth.load_local --place data/synthetic/network_50k.csv.gz data/synthetic/network_50k.drift.csv data/synthetic/network_1m.csv.gz
  echo "Ready. Next: ./scripts/demo_local.sh start"
  ;;
start)
  for port in 8000 5173; do
    if lsof -ti "tcp:$port" -sTCP:LISTEN >/dev/null; then echo "Port $port is in use. Close the old window, or: kill \$(lsof -ti tcp:$port -sTCP:LISTEN)" >&2; exit 1; fi
  done
  docker compose up -d --wait db
  # A server that was closed mid-request may still hold a lock on the demo database.
  sql -d postgres -o /dev/null -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$DB'"
  .venv/bin/uvicorn apps.api.app.main:app --host 127.0.0.1 --port 8000 --log-level warning > data/demo-api.log 2>&1 &
  API_PID=$!
  trap 'kill "$API_PID" 2>/dev/null || true' EXIT
  trap 'exit 130' INT TERM
  n=0
  until curl -sf -o /dev/null "$API/api/health"; do
    n=$((n + 1))
    if ! kill -0 "$API_PID" 2>/dev/null || [ "$n" -gt 60 ]; then echo "The API did not start. See data/demo-api.log, and check port 8000 is free." >&2; exit 1; fi
    sleep 1
  done
  echo "Open http://localhost:5173"
  node node_modules/vite/bin/vite.js --host "${WEB_HOST:-127.0.0.1}" --port 5173
  ;;
reset)
  curl -sf -X POST -H "X-Admin-Token: $ADMIN_TOKEN" "$API/api/admin/reset-demo" || { echo "Reset failed. Are the servers running?" >&2; exit 1; }
  # The Tekion sandbox dealer is kept apart from the demo, so it is cleared on its own.
  JAR="$(mktemp)"
  curl -sf -o /dev/null -c "$JAR" -H 'Content-Type: application/json' -d '{"role":"manager"}' "$API/api/session" &&
    curl -sf -o /dev/null -b "$JAR" -X POST "$API/api/integrations/apc/sandbox/clear" || { rm -f "$JAR"; echo "The Tekion sandbox data was not cleared." >&2; exit 1; }
  rm -f "$JAR"
  echo
  ;;
check)
  docker compose exec -T db pg_isready -U battery -d "$DB" || echo "Database: DOWN"
  curl -sf "$API/api/health" || echo "API: DOWN"
  echo
  curl -sf -o /dev/null http://localhost:5173 && echo "Web: up" || echo "Web: DOWN"
  ;;
*) sed -n 2,7p "$0"; exit 2 ;;
esac
