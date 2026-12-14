# VoltVault: standing rules for Claude Code

VoltVault is Team "Let's Crack It!" (IGDTUW) entry for Tekion Tek-Qubit: Women of Impact 2026, Theme 4 (Sustainability), problem statement EV Trade-In Battery Health Estimator: estimate a trade-in EV's battery health and remaining life from diagnostic and service history data, for fairer trade-in valuation and resale pricing. We are in the semifinal. Presentation: 17 Dec 2026, morning IST. Production: https://volt-vault-tekion.vercel.app

Work instructions arrive as turn files in docs/semifinal/ (TURN_1_...md, TURN_2_...md, ...). Do one turn file at a time, completely, then stop and report.

## Layout
- apps/api/app/ FastAPI backend. Pure-Python engines: domain.py (evidence intervals, remaining life, appraisal), health_model.py (trained on 2,742 real used EVs), forecast.py (Bayesian forecast, backtest), pricing.py, calibration.py, circularity.py, warranty.py, realworld.py, assistant.py. main.py holds every route. store.py is the JSON-aggregate store and the seed.
- apps/api/app/adapters/ Tekion export/APC connector, public data (vPIC, recalls, EPA), OCR, vision AI, local DMS, file storage.
- apps/web/src/ React 19 + Vite + TanStack Query + Recharts. main.tsx holds the shell and most pages; feature modules sit beside it.
- api/index.py is the Vercel Python entry; vercel.json builds the SPA into dist/ and routes /api/* to Python.
- tests/ Playwright journeys; apps/api/tests/ pytest.
- scripts/ start, reset, model training, smoke checks.

## Commands
- .venv/bin/python -m pytest apps/api/tests -q
- .venv/bin/ruff check apps/api scripts
- npm run typecheck && npm run build && npm run format:check
- npm run test:e2e
- ./scripts/start.sh  (http://localhost:5173, API on :8000)

## Rules
1. No invented numbers. Every figure in the app, README or landing page must come from code, a dataset in the repo, or a script you actually ran. Otherwise show "Not yet evaluated".
2. Do not tune models to change demo outcomes. Model, threshold or rule changes are allowed only when `docs/TECH_PLAN.md` requires them, and each one is recorded in `docs/semifinal/PROGRESS.md` with the plan section it implements.
3. Keep the privacy boundaries. Sales never sees internal pricing, override reasons or attachments. Buyer reports stay allow-listed immutable snapshots with a masked VIN. Public endpoints return no internal IDs, prices or VINs.
4. Every behaviour change gets a test. pytest, ruff, typecheck, build and format check must pass before each commit.
5. Secrets never enter Git. Document every new env variable in .env.example and docs/semifinal/DEPLOY.md.
6. Git: work on branch semifinal. One focused commit per task. Never force-push and never commit to main directly.
7. Do not ask for permission inside the repo. If something is ambiguous, take the safer option and log it under "Decisions" in docs/semifinal/PROGRESS.md. Human-only steps go under "Needs the team".
8. User-facing copy: short, plain English, no em dashes, no hype. The product name is VoltVault (never "Battery Timeline"). Never claim Tekion endorsement.
9. When a turn is done, append a dated section to docs/semifinal/PROGRESS.md: what changed, real test counts, what's left, steps for the team.
10. Synthetic data is allowed for tests, the APC sandbox and demo fixtures. It is always labelled synthetic, and it is never reported as model performance. Performance numbers in the UI, README and deck come only from held-out real data (TECH_PLAN rule 11).
11. Training and heavy numeric packages (numpy, pandas, LightGBM, PyMC, statsmodels, LangChain extras) go in `requirements-ml.txt` or a separate service, never in `api/requirements.txt`. Models ship to the Vercel function as JSON read by pure Python (TECH_PLAN serving constraint).
12. Before closing any turn, run the full pytest and Playwright suites and make sure the 'Tests stay green' line in TECH_PLAN rule 13 has the real counts.
