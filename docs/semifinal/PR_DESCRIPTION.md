# Semifinal: Turns 1 to 10 (`semifinal` into `main`, itsvamz/VoltVault-Tekion)

This brings the semifinal work into `main`: a persistent Vercel deployment, the demo
fleet, the technology plan with three models (H, L, P), the LangGraph appraisal agent,
the Tekion data platform, the scale profile, security scans and observability. Every
figure in the app, README and docs comes from code, a dataset in the repo or a script
that was run; anything not yet measured says "Not yet evaluated". Details per turn are
in `docs/semifinal/PROGRESS.md`, and every plan item with its status and evidence is in
`docs/semifinal/PLAN_COMPLETION.md`.

## Read first: dependency upgrade (fresh install needed)

`api/requirements.txt` (the Vercel function) and `apps/api/requirements.txt` change.
These are security fixes found by pip-audit (`docs/security/README.md`):

| Package | Was | Now |
| --- | --- | --- |
| fastapi | 0.115.12 | 0.168.1 |
| starlette | 0.46.2 (via FastAPI) | 1.10.0 (pinned) |
| python-multipart | 0.0.20 | 0.0.31 |
| pillow | 11.2.1 | 13.0.0 |

`api/requirements.txt` also gains the agent and platform packages from Turns 5 and 6
(langgraph, langchain-core, langchain-anthropic, langchain-openai, the LangGraph
checkpointers, psycopg, psycopg-pool, tzdata). `apps/api/requirements.lock` is
regenerated to the full tested set (it had not changed since Turn 4).

- **Local machine:** make a new virtual environment, or upgrade the one you have:
  `python3 -m venv .venv && .venv/bin/pip install -r apps/api/requirements-dev.txt`.
  An old `.venv` still has FastAPI 0.115 and no LangGraph, so the app will not start.
- **Vercel:** nothing to do by hand. The build installs `api/requirements.txt` fresh.
  Check the build log shows `fastapi-0.168.1`.
- **Behaviour:** all 316 backend tests and 18 browser journeys pass on the new versions.
  The only test change was one cookie test (`test_reliability.py`), because the
  Starlette 1.x test client keeps two cookies of the same name.
- **Function size:** 136.6 MB of the 400 MB limit (`scripts/check_function_size.py`).
  It was 129.1 MB after Turn 9.

## Vercel setup (Vamika)

1. **GitHub:** add `sneharc16` as a collaborator with write access (Settings →
   Collaborators). Sneha then pushes `semifinal`, and Vercel builds a preview.
2. **Database:** Vercel → volt-vault-tekion → Storage → Create Database → **Neon**.
   Connect it to **Production** and **Preview**. This sets `DATABASE_URL`. Tables are
   created on the first request; there is no separate migration step.
3. **Environment variables** (Settings → Environment Variables), for Production and
   Preview:

   | Variable | Value |
   | --- | --- |
   | `SESSION_SECRET` | `openssl rand -hex 32` |
   | `COOKIE_SECURE` | `true` |
   | `DEMO_MODE` | `true` |
   | `ASSESSMENT_DATE` | `2026-12-17` (the demo script's figures are for this clock) |
   | `DATA_MODE` | `live` |
   | `ADMIN_TOKEN` | `openssl rand -hex 24`. Keep it out of chats. |
   | `PUBLIC_BASE_URL` | **Production only:** `https://volt-vault-tekion.vercel.app` |

   Optional:
   - AI explanations: `ANTHROPIC_API_KEY`, or `AI_BASE_URL` with `AI_API_KEY` and
     `AI_VISION_MODEL`. Without one, the agent uses its template explanation.
   - Metrics: `METRICS_TOKEN`. Without it, `/api/metrics` answers 404.
   - Tekion webhooks: `APC_WEBHOOK_SECRET`. Without it, the receiver answers 503.

   Every variable is documented in `.env.example` and `docs/semifinal/DEPLOY.md`. None is
   required beyond the table.
4. **Redeploy.** Variables only apply to new deployments. Open `<url>/api/health` and
   check `"database": "postgresql"`, `"persistent": true`, `"as_of": "2026-12-17"`.
5. **Reset once**, so the seed uses the 17 Dec clock:
   `ADMIN_TOKEN=<value> .venv/bin/python scripts/reset_remote.py https://volt-vault-tekion.vercel.app`
6. **Smoke test, then reset again:**
   `ADMIN_TOKEN=<value> .venv/bin/python scripts/smoke_deploy.py https://volt-vault-tekion.vercel.app --write --reset`.
   Locally against PostgreSQL: 13 passed, 0 failed.

Full guide: `docs/semifinal/DEPLOY.md`. Demo-day steps: `docs/semifinal/DEMO_DAY_CHECKLIST.md`.

## Separate services (not on Vercel, all optional)

- **Platform worker** (`python -m scripts.platform.worker`): scheduled reconcile, outbox
  retries and the nightly raw-event copy. Run it on a machine with the repo, pointed at
  the same database. Webhooks already drain a bounded batch inside the function.
- **Nightly model checks** (`scripts/ml/nightly.py`): same setup; `docs/ml/README.md`.
- **Scale profile** (`docker-compose.scale.yml`, `docs/scale.md`): Kafka or Redpanda,
  Iceberg with Trino, dbt, Airflow, MLflow, the ONNX model service, Evidently. Each part
  is a configuration change, used only when its trigger in `docs/scale.md` is hit.
  Training and heavy packages stay in `requirements-ml.txt` and `requirements-scale.txt`,
  never in the function.
- **Monitoring:** a Prometheus scraper (or Grafana Cloud) with `METRICS_TOKEN` loads
  `deploy/monitoring/alerts.yml`; the runbook is `docs/runbook.md`.

## Changes by turn

- **Turn 1, deployment:**
  - Persistent PostgreSQL on Vercel and correct public links.
  - Lint and format fixes.
  - The deploy guide.
- **Turn 2, demo fleet:**
  - 12 additional synthetic vehicles (38 in all) that show every circularity route.
  - Every landing figure is now true and sourced (`facts.ts`).
- **Turn 3, demo kit:**
  - Faster first load.
  - The demo path is verified end to end.
  - Sample photos, the demo script and the demo-day checklist.
- **Turn 4, foundations:**
  - The technology plan and dataset licence checks.
  - The evaluation harness (grouped CV, bootstrap intervals, the selection rule).
  - The model registry, with model versions stored on every offer.
  - Drift monitoring.
  - The Technology page.
- **Turn 5, appraisal agent:**
  - LangGraph agent with a durable approval pause, number and claim checks, and a
    template fallback within one AI timeout.
- **Turn 6, Tekion data platform:**
  - Signed webhook receiver, worker, clean tables with data contracts, and an outbox
    with retries and one idempotency key.
  - Row-level security, the APC sandbox, the Tekion sync page and rollout modes.
  - Repair-order extraction, scored on synthetic notes only.
- **Turn 7, Model L (remaining life):**
  - RWTH field data.
  - Kalman challenger with held-out evaluation (it lost the selection rule).
- **Turn 8, Model P (fair price):**
  - Trade-in data path and hedonic pipeline.
  - Pricing says whether the rule or the model applied. The model waits for 300 measured
    trade-ins.
- **Turn 9, Model H challengers:**
  - Six challengers, all of which lost rule 9.
  - The locked US test, and per-group reading correction.
  - Explanation checks against real local LLM runs.
- **Turn 10, scale, security, operations, release:**
  - The scale profile and security scans with fixes.
  - The staff access log, JSON logs with request IDs, `/api/metrics`, alert rules and
    the load test.
  - `PLAN_COMPLETION.md`.
  - The demo script re-read on the 17 Dec clock.

## Test results (15 Dec 2026, on the upgraded dependencies)

| Check | Result |
| --- | --- |
| pytest, SQLite | 316 passed, 3 skipped (row-level security needs PostgreSQL; ONNX parity and Redpanda need the scale environment) |
| pytest, PostgreSQL 16.2 | 317 passed, 2 skipped (ONNX, Redpanda; both passed in the scale environment) |
| pytest from a clean install of `requirements-dev.txt` | Same counts on both databases; `pip check` clean |
| Playwright, Chromium | 18 passed, 1 skipped (OCR journey needs a local OCR provider) |
| Playwright, WebKit mobile | 1 passed |
| axe WCAG A/AA | 0 violations on 7 views |
| `smoke_deploy.py --write --reset`, app on PostgreSQL | 13 passed, 0 failed |
| Demo script click-through (17 Dec clock) | Every figure matched the screen |
| ruff, typecheck, build, format check | Pass |
| Appraisal load test, PostgreSQL | p50 68.4 ms, p95 88.2 ms (target 2 s), 0 errors in 400 requests |
| Security scans | pip-audit and npm audit clean; bandit 0 high; semgrep reviewed; schemathesis no crash or bypass; ZAP baseline 0 high (missing security headers listed as open) |

## Known open items

- **Security headers:** no CSP or anti-clickjacking headers yet (ZAP medium). They are
  deliberately left until after the demo; proposed headers are in
  `docs/security/README.md`.
- **External pen test:** not done (`docs/security/pen-test-scope.md`). SOC 2 is readiness
  notes only.
- **Tekion APC:** the partner agreement is needed for live posting and for the real
  sandbox. Nothing claims Tekion endorsement.
- **Waiting on data:** Model P needs 300 measured trade-ins, and the locked US test needs
  200 US diagnostic tests. Both show "Not yet evaluated" until then.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
