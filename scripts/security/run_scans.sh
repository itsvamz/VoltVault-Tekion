#!/usr/bin/env bash
# Security scans (Turn 10.2). Results go to docs/security/scans/; summary in docs/security/README.md.
#   scripts/security/run_scans.sh            # dependency and code scans
#   FUZZ=1 scripts/security/run_scans.sh     # also the authenticated schemathesis fuzz
# Needs .venv-scale (requirements-scale.txt plus semgrep). The fuzz starts its own server on a
# throwaway copy of the demo database, with no AI or Tekion variables, on port 8766.
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT=docs/security/scans
mkdir -p "$OUT"
V=.venv-scale/bin
$V/pip-audit -r api/requirements.txt --format json -o "$OUT/pip-audit-api.json"
$V/pip-audit -r apps/model_service/requirements.txt -r requirements-ml.txt --format json -o "$OUT/pip-audit-services.json"
npm audit --json > "$OUT/npm-audit.json" || true
$V/bandit -r apps/api/app apps/model_service apps/apc_sandbox api scripts -x '*/tests/*,*/__pycache__/*' -f json -o "$OUT/bandit.json" -q || true
$V/semgrep scan --config p/owasp-top-ten --config p/python --metrics=off --json -o "$OUT/semgrep.json" \
  --exclude ".venv*" --exclude node_modules --exclude dist --exclude data apps api scripts airflow || true
if [ "${FUZZ:-0}" = "1" ]; then
  TMP=$(mktemp -d)
  cp data/battery.db "$TMP/fuzz.db"
  env -i PATH="$PATH" HOME="$HOME" DATABASE_URL="sqlite:///$TMP/fuzz.db" SESSION_SECRET="fuzz-$RANDOM-$RANDOM" DEMO_MODE=true \
    .venv/bin/uvicorn apps.api.app.main:app --port 8766 --log-level warning > "$TMP/server.log" 2>&1 &
  SERVER=$!
  trap 'kill $SERVER' EXIT
  for _ in $(seq 1 30); do curl -sf http://127.0.0.1:8766/api/health >/dev/null && break; sleep 1; done
  curl -s -c "$TMP/cookies" -H 'Content-Type: application/json' -d '{"role":"manager"}' http://127.0.0.1:8766/api/session -o /dev/null
  TOKEN=$(awk '/bt_session/ {print $7}' "$TMP/cookies")
  $V/schemathesis run http://127.0.0.1:8766/openapi.json -H "Cookie: bt_session=$TOKEN" --checks all --max-examples 25 \
    --exclude-path-regex '(/external/|/api/ai/|/reset|/agent-appraisals)' --request-timeout 20 --no-color \
    --report junit --report-dir "$TMP/report" | tail -40 > "$OUT/schemathesis.txt" || true
fi
if [ "${ZAP:-0}" = "1" ]; then
  # Baseline (passive) scan of the production build. Needs Docker and the app's API on :8000.
  # Vite only answers Host localhost, so ZAP rewrites the Host header of every request.
  npm run build
  node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 4173 --strictPort > /dev/null 2>&1 &
  PREVIEW=$!
  sleep 3
  ZTMP=$(mktemp -d) && chmod 777 "$ZTMP"
  R='-config replacer.full_list(0).description=vite-host -config replacer.full_list(0).enabled=true -config replacer.full_list(0).matchtype=REQ_HEADER -config replacer.full_list(0).matchstr=Host -config replacer.full_list(0).regex=false -config replacer.full_list(0).replacement=localhost:4173'
  docker run --rm -v "$ZTMP:/zap/wrk:rw" ghcr.io/zaproxy/zaproxy:stable zap-baseline.py \
    -t http://host.docker.internal:4173/ -j -m 2 -J zap-baseline.json -z "$R" -I || true
  cp "$ZTMP/zap-baseline.json" "$OUT/zap-baseline.json"
  kill $PREVIEW
  docker image rm ghcr.io/zaproxy/zaproxy:stable
fi
echo "Scan results in $OUT"
