# Semifinal progress

## Turn 1: deployment (done 14 Dec 2026, branch `semifinal`)

### Needs the team, in this order

Full details are in [DEPLOY.md](DEPLOY.md).

0. **GitHub push access.** The push of `semifinal` was refused (HTTP 403 for
   `sneharc16`). Vamika: add `sneharc16` as a collaborator with write access
   (Settings → Collaborators), then Sneha runs `git push -u origin semifinal`.
   Vercel builds the preview from that push.
1. **Vercel → volt-vault-tekion → Storage → Create Database → Neon.** Connect it to
   **Production** and **Preview**. This creates `DATABASE_URL`.
2. **Settings → Environment Variables.** Add for Production and Preview:
   `SESSION_SECRET` (`openssl rand -hex 32`), `COOKIE_SECURE=true`, `DEMO_MODE=true`,
   `ASSESSMENT_DATE=2026-12-17`, `DATA_MODE=live`, `ADMIN_TOKEN` (`openssl rand -hex 24`).
   Add **Production only**: `PUBLIC_BASE_URL=https://volt-vault-tekion.vercel.app`.
   Optional AI: `AI_BASE_URL`, `AI_API_KEY`, `AI_VISION_MODEL`, `AI_CHAT_MODEL`.
3. **Deployments → latest `semifinal` preview → Redeploy.** Open
   `<preview URL>/api/health` and check `"database": "postgresql"` and
   `"persistent": true`.
4. **Smoke-test the preview.** If it asks you to log in, create a bypass secret under
   Settings → Deployment Protection → Protection Bypass for Automation:
   `VERCEL_AUTOMATION_BYPASS_SECRET=<secret> .venv/bin/python scripts/smoke_deploy.py <preview URL> --write`
5. **Merge `semifinal` into `main`.** Vercel deploys production. Then redeploy if any
   variable changed after the build.
6. **Reset production once** (seeds with the 17 Dec clock):
   `ADMIN_TOKEN=<value> .venv/bin/python scripts/reset_remote.py https://volt-vault-tekion.vercel.app`
7. **Smoke-test production, then reset again:**
   `.venv/bin/python scripts/smoke_deploy.py https://volt-vault-tekion.vercel.app --write`,
   then step 6 again.
8. **Phone check:** scan a seeded report's QR and confirm it opens
   `https://volt-vault-tekion.vercel.app/r/...`.

Previews and production share the Neon database unless Preview gets its own. A smoke
`--write` run or reset on a preview changes production data too, so always reset
production last.

### What changed

| Task | Change | Where |
|---|---|---|
| 1.1 | `psycopg[binary]==3.2.9` added to the Vercel requirements. `postgres://` and `postgresql://` become `postgresql+psycopg://`, with query parameters kept. PostgreSQL uses `prepare_threshold=None` (works behind Neon's pooler); Vercel uses `NullPool`. SQLite on Vercel without `DATABASE_URL` is reported as non-persistent. | `api/requirements.txt`, `apps/api/app/store.py` |
| 1.1 | Startup migrate and seeding wait up to 60 s for the advisory lock (requests still wait 5 s), so a cold start queued behind another instance seeding over the network does not fail at import. `seed_metadata()` reads existing packs and sources once instead of one query per record, which cuts cold-start round trips to Neon. | `store.py` |
| 1.2 | Photos are stored in the database as `attachment_blob` records (dealer-scoped, base64 JPEG, id = SHA-256 of the original upload). Uploads are EXIF-rotated, converted to RGB, limited to 1600 px and saved as JPEG quality 85. They are served with `Cache-Control: private, max-age=3600`. Legacy `data/uploads` files are still served. OCR reads a temporary file that is deleted afterwards. | `adapters/files.py`, `main.py` |
| 1.3 | `link(token, request)` uses `PUBLIC_BASE_URL`, else the forwarded or Host origin when it is a known origin (allowed list, preview regex or production), else production. QR codes and PDFs are resolved when served, so existing reports are fixed. | `main.py` |
| 1.4 | `POST /api/admin/reset-demo` (404 unless `ADMIN_TOKEN` is set and demo mode is on; 403 on a wrong or missing `X-Admin-Token`, compared with `hmac.compare_digest`). It deletes dealer `demo` records and tokens, plus rate-limit rows, which are keyed by client and not by dealer. Then it reseeds; seeded report tokens are unchanged. | `main.py`, `scripts/reset_remote.py` |
| 1.5 | `/api/health` reports database, persistence, public base URL, data mode, AI flags and commit. No secrets. | `main.py` |
| 1.6 | `maxDuration: 60` for `api/index.py`. `AI_TIMEOUT_SECONDS` defaults to 25 on Vercel. | `vercel.json`, `adapters/vision_ai.py`, `assistant.py` |
| 1.7 | `scripts/smoke_deploy.py BASE_URL [--write] [--reset]` prints a pass/fail table and exits 1 on any failure. It supports `VERCEL_AUTOMATION_BYPASS_SECRET` for protected previews. | `scripts/` |
| 1.8 | DEPLOY.md, `.env.example` (`ADMIN_TOKEN`, `COOKIE_SECURE`, `PUBLIC_BASE_URL`, `DATABASE_URL`, `AI_TIMEOUT_SECONDS`), README storage notes. | `docs/semifinal/` |
| Local dev | The Vite proxy now forwards the browser's host (`xfwd`), so local QR and PDF links say `http://127.0.0.1:5173` instead of the production URL. | `vite.config.ts` |
| Hygiene | Fixed the six existing ruff findings and ran Prettier on 14 frontend files (formatting only) so that lint and the format check pass. | tests, `train_health_model.py`, `apps/web/src` |

### Verification run

| Check | Result |
|---|---|
| `.venv/bin/python -m pytest apps/api/tests -q` (SQLite) | **123 passed** (101 existing + 22 new in `test_deployment.py`) |
| PostgreSQL run with `TEST_DATABASE_URL` | **Not run.** No PostgreSQL here (no Docker, no `postgres` binary), and installing a bundled PostgreSQL from pip was not permitted in this session. The race test creates its own schema when `TEST_DATABASE_URL` is set. |
| `ruff check apps/api scripts` | pass |
| `npm run format:check` / `typecheck` / `build` | pass / pass / pass (chunk-size warning only) |
| `smoke_deploy.py http://127.0.0.1:5173 --write --reset` on a local run with a disposable SQLite DB | **13 passed, 0 failed**. `--write` also passed twice more after the reset (the script can be re-run). |
| `reset_remote.py` | Wrong token rejected; right token reset to 26 vehicles and 6 reports. |
| Push to `origin semifinal` | **Refused (403, no write access).** Commits are local on `semifinal`; see step 0. |
| Preview and production smoke | **Team**, after the Vercel steps above. |

New tests cover: URL normalisation; three simultaneous cold starts on a fresh database
seeding exactly once (26 vehicles, 6 reports, 6 tokens); upload normalisation, EXIF
rotation, identical bytes through a fresh `Session`, cache header, cross-dealer 404,
sales 403, the 8 MB limit and format validation; legacy file fallback; OCR temp-file
cleanup; forwarded host, preview host, forged host and `PUBLIC_BASE_URL` in PDFs (raw
link and `pypdf` text) and QR codes; reset hidden, refused (no deletion) and successful
(same tokens, other dealers untouched); the remote reset script; health fields and no
secrets; SQLite on Vercel reported non-persistent; AI timeout defaults.

### Known limits

- The PostgreSQL path is untested here. Run
  `TEST_DATABASE_URL=postgresql+psycopg://... .venv/bin/python -m pytest apps/api/tests -q`
  against the Neon database (or a branch of it) before the freeze. The role needs CREATE
  SCHEMA permission.
- Photos in Neon count toward storage, about 100–400 KB each after normalisation. That
  is fine for a demo, but not object storage.
- `scripts/reset.py` (local development reset) still does not reseed the six published
  demo reports. They return on the next start, because `_seed_reports()` runs at import.
- No `CLAUDE.md` was provided; PLAN.md says it belongs in the repo root.

## Turn 2: demo fleet and truth pass (done 14 Dec 2026, branch `semifinal`)

### What changed

| Task | Change | Where |
|---|---|---|
| 2.1 | `seed_semifinal_examples()` adds 12 synthetic vehicles (`sf-01` to `sf-12`, stock EV-2501 to EV-2512), additive by id, at startup in demo mode, in the admin reset and in `scripts/reset.py`. Mixed sources, readings dated relative to `today()`. The fleet is now 38 vehicles (`store.DEMO_VEHICLES`). | `store.py`, `main.py`, `scripts/reset*.py` |
| 2.1 | Capacity lookup is now (make, model, year, trim), then (make, model, year), then (make, model). Added sourced capacities: 2017–2019 Bolt EV 60 kWh, 2019–2020 Leaf 40 / 62 kWh (Plus trims), 2022 Kia EV6 58 / 77.4 kWh. Each source is in `circularity.SOURCES`. No coefficients, priors, thresholds or allowances changed. | `circularity.py` |
| 2.1 | `test_demo_fleet.py` (8 tests): every route, 3+ in the queue, a borderline pack, pipeline MWh > 0, backtest runs, sourced capacities, each scenario lands as labelled, seeding never overwrites. Tests that hard-coded 26 now use `DEMO_VEHICLES` with the same checks. The e2e queue check now expects "38 vehicles in inventory". | `apps/api/tests/`, `tests/workflow.spec.ts` |
| 2.2 | `GET /api/public/demo-highlights`: no session, rate-limited with `consume_public_request`, noindex and no-store, 404 outside demo mode. Returns route counts, 3 example packs (year, make, model, route, whole-percent chances), the queue count and the CO₂e range. No VIN, stock, price or id (tested). | `main.py`, `test_demo_fleet.py` |
| 2.2 | `LandingAI.tsx` renders the route table from that endpoint, in three route colours. If the call fails, the figure is hidden. `facts.ts` holds every other landing number, each with its source; `test_facts.py` checks them against `health_model.json` and the engines. `explain.tsx` and `TechPlan.tsx` read their counts from `facts.ts` too. | `apps/web/src/` |
| 2.3 | Copy: "Trained on 2,742 real EVs, updated by every reading"; hero says "Works with Tekion DMS exports". Assistant answers rewritten for the forecast and the appraisal; new answers for the Tekion connection, which battery to test next, and data privacy. The Geotab card now says it is the fallback. | `LandingAI.tsx`, `main.tsx`, `assistant-kb.ts` |
| 2.3 | Technology page: every row and shared-layer item has a Shipped or Roadmap chip with a text label, plus a one-line legend. Shipped rows name what runs (pure Python linear + Mondrian conformal, learned BMS correction, closed-form Bayesian update, VOI planner, OLS sales calibration). LightGBM, MAPIE, PyMC, OKF library, PINN4SOH, PBT, BatteryML, Smartcar, Enode, LangGraph and ONNX are roadmap only. | `TechPlan.tsx`, `style.css` |
| 2.3 | Renames: PDF footer "VoltVault · Tek-Qubit concept", FastAPI title "VoltVault", package name `voltvault` (tested). The `brand.tsx` aria-label lived in the unused `LogoMark`, which was removed. | `report_pdf.py`, `main.py`, `package*.json` |
| 2.3 | README numbers regenerated (see below). `product-scope.md` rewritten; `prd-addendum.md` updated. Four old docs marked historical; the `sneharc16/tekion` reference removed. | `README.md`, `docs/` |
| 2.4 | Removed dead code: `PIPELINE`, `FEATURES`, `Sparkline`, `SDGWheel`, `SDGS`, three unused locals, seven unused imports, and the unused `LogoMark`, `Teedle`, `Sun`, `PaperStack`, `SdgCircle` in `brand.tsx` (`tsc --noUnusedLocals` is now clean). Deleted `ev-charging.png`, `ev-green-car.png` and `sdg-goals.png` after a grep (the `sdg-${n}` template uses 7, 9, 11, 12, 13; `ev-green-car.jpg` is still used). Logout no longer deletes a session row. The six ruff findings were already fixed in Turn 1. | `main.tsx`, `brand.tsx`, `public/img/` |
| 2.5 | `scripts/capture_screenshots.ts` (run with `node --experimental-strip-types`) starts the e2e server, signs in as manager, captures the dashboard and the 2020 Leaf (`sf-03`) appraisal at 1440×900, and prints pin positions measured from the page. New images replace `app-dashboard.jpg` and `app-appraisal.jpg`. Dashboard pins moved from 33.2% to 37.4% from the top; remaining-life pin from 67.7% to 67.9%. I checked both images: each pin sits on its card heading. | `scripts/`, `public/img/`, `main.tsx` |

### Fleet outcomes (real run, demo clock 16 Nov and 17 Dec 2026, same result)

| Scenario | Vehicle | Result |
|---|---|---|
| Worn pack, second life | sf-01, sf-02 (2019 Leaf 40 kWh), sf-12 (2019 Leaf SL Plus 62 kWh) | Confident second life (100%), about 1 year to 70% |
| Retail with disclosure | sf-03 (2020 Leaf SV Plus) | Confident disclose (98%); 80% reached in about 5 months |
| Older Bolt, healthy | sf-04 (2019 Bolt EV, 60 kWh) | Retail; adjustment +$13 to +$312 (16 Nov) |
| Thin evidence ×3 | sf-05, sf-06, sf-07 | Test-next queue: +15, +11 and +14 pts, 25–33% may reroute |
| Borderline | sf-08 (2021 Bolt EV) | Borderline (71% disclose, 29% second life) |
| Heavy DC fast charging | sf-09 (2022 EV6 GT-Line) | Retail; adjustment −$496 to −$176; forecast 88.3 vs model-only 91.1 |
| Intake baseline only | sf-10 | `baseline_only` banner |
| Tekion-imported, no reading | sf-11 (2021 Kona Electric, no sourced capacity) | `included: unknown`; appraisal blocked |

Fleet counts: 30 retail, 1 disclose, 3 second life, 3 measure first, 1 borderline. Second-life pipeline reaches 1.2 MWh by 2036 (16 Nov clock), and 134.4–261.5 t CO₂e is kept in use. Backtest: 27 packs, 85% coverage, 1.9-point average error. The misses are the three seeded conflicting readings and the EV6 (sf-09), whose latest reading fell faster than its history predicted.

Screenshots for the manual check: [dashboard.png](dashboard.png) (3 "Test these next" items, ≈1.2 MWh, four legend colours) and [circularity.png](circularity.png) (every route).

### Verification run

| Check | Result |
|---|---|
| `.venv/bin/python -m pytest apps/api/tests -q` | **138 passed** (123 before; +11 `test_demo_fleet.py`, +3 `test_facts.py`, +1 product name) |
| `npm run test:e2e` | **9 passed, 1 skipped** (photo OCR needs a local OCR provider, same as before) |
| `ruff check apps/api scripts` | pass |
| `npm run typecheck` / `build` / `format:check` | pass / pass (chunk-size warning only) / pass |
| `tsc --noUnusedLocals` | clean |
| Grep for `22,700`, `55/44`, `101 tests`, `1.5-point` outside `facts.ts` | none in app code or the README |

### Decisions

- **Capacity sources.** fueleconomy.gov could not be reached from here (connection reset). The Leaf figures cite the fueleconomy.gov 2019 Leaf page as found by search, plus Nissan's 2020 press kit for the Plus trims. The EV6 cites Kia America's 2022 spec page. For the 2019 Bolt (60 kWh), no fueleconomy.gov or GM page was reachable, so it cites Argonne National Laboratory's D3 test record of a 2019 Bolt (60.0 kWh); GM's published spec says the same. The Kona Electric has no sourced capacity, so it has none.
- **Disclosure car readings.** At "~81 to ~78" the 2020 Leaf routed to second life, because the health model starts new packs near 100%. So, as the rules require, I changed the readings, not the model. They now run 85.5 to 81, which lands on disclose with 80% reached in about 5 months.
- **Reading method.** Seeded service readings all use "BMS capacity estimate", even from the independent test, because the evidence engine drops readings whose method differs from the latest one. The intake-only car uses "Measured usable energy".
- **Test count on the landing page** is 138, from this run (`facts.TESTS_PASSING`). Turn 3 re-runs and updates it.
- **Commits.** The five subtasks touch the same files (`main.tsx`, `style.css`), so the turn is one commit.
- e2e runs regenerate screenshots and the sample PDF in `docs/`. They are committed, because they now show the new fleet and the VoltVault PDF footer.

### Needs the team

1. Push access is still the first step from Turn 1. If the push below failed, run `git push -u origin semifinal` once `sneharc16` has write access.
2. After the preview deploys: `ADMIN_TOKEN=<value> .venv/bin/python scripts/reset_remote.py <preview URL>`. It should report **38 vehicles** and 6 reports. Then open `<preview URL>/api/public/demo-highlights` and check that it lists 3 example packs. The reset also changes production data while the two share the Neon database.
3. Reset production after merging, as in Turn 1 step 6, so it seeds the new fleet with the 17 Dec clock.

### What's left

- Turn 3 (verify and demo kit).
- The Circularity disclaimer still says "trim not confirmed". That remains true for the original 26 cars, so it was left as is.
