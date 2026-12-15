#!/bin/sh
# Start the APC sandbox (:8100), the API (:8000), the platform worker and the web app
# (:5173) together. No Docker needed: uses DATABASE_URL (PostgreSQL) or the SQLite file.
#   ./scripts/platform/run_local.sh            # everything
#   WITH_WEB=0 ./scripts/platform/run_local.sh # no web app
# Then sign in as the manager, open Tekion sync, connect to the sandbox, and send events:
#   curl -X POST http://127.0.0.1:8100/sandbox/dealers/demo/deliver
set -e
cd "$(dirname "$0")/../.."
if [ -f .env ]; then set -a; . ./.env; set +a; fi
# Local-only defaults. The sandbox and the API must share the webhook secret.
export APC_WEBHOOK_SECRET="${APC_WEBHOOK_SECRET:-local-sandbox-webhook-secret}"
export SANDBOX_WEBHOOK_SECRET="$APC_WEBHOOK_SECRET"
export SANDBOX_WEBHOOK_URL="${SANDBOX_WEBHOOK_URL:-http://127.0.0.1:8000/api/integrations/apc/webhooks/{dealer}}"
export TEKION_APC_BASE_URL="${TEKION_APC_BASE_URL:-http://127.0.0.1:8100}"
export TEKION_APC_CLIENT_ID="${TEKION_APC_CLIENT_ID:-voltvault-sandbox}"
export TEKION_APC_CLIENT_SECRET="${TEKION_APC_CLIENT_SECRET:-sandbox-secret}"
export SANDBOX_CLIENT_ID="$TEKION_APC_CLIENT_ID"
export SANDBOX_CLIENT_SECRET="$TEKION_APC_CLIENT_SECRET"

.venv/bin/uvicorn apps.apc_sandbox.main:app --host 127.0.0.1 --port 8100 &
SANDBOX_PID=$!
.venv/bin/uvicorn apps.api.app.main:app --host 127.0.0.1 --port 8000 &
API_PID=$!
WORKER_PID=
trap 'kill $SANDBOX_PID $API_PID $WORKER_PID 2>/dev/null || true' EXIT INT TERM
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
  if curl -fs http://127.0.0.1:8000/api/health >/dev/null 2>&1; then break; fi
  sleep 1
done
curl -fs http://127.0.0.1:8000/api/health >/dev/null || { echo "API did not start" >&2; exit 1; }
.venv/bin/python -m scripts.platform.worker --interval "${WORKER_INTERVAL:-30}" &
WORKER_PID=$!
if [ "${WITH_WEB:-1}" = "1" ]; then
  node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173
else
  wait $API_PID
fi
