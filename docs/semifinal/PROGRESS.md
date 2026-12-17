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

## Turn 3: speed, verification, visual pass and demo kit (done locally 14 Dec 2026, branch `semifinal`, not pushed)

Everything that can run on this laptop is done. Nothing was pushed or deployed, as asked: every preview and production step is under "Needs the team" below.

### What changed

**3.1 Faster first load.**
- `main.tsx` keeps only the shell, Landing, Login and the root.
- Shared helpers moved to `core.tsx`.
- All staff pages moved to `staff.tsx`, loaded with `React.lazy` and `Suspense`. So are Circularity, TechPlan and the Assistant panel; the Ask AI button stays, and its panel loads on first open.
- `vite.config.ts` gives React its own chunk. Before this, the entry imported React from the charts chunk, so the landing page still pulled in Recharts.
- transformers.js, Tesseract.js and ZXing were already loaded on use, and still are.

Initial JS for the landing page, from the Vite build output:

| | Raw | Gzip | Files |
|---|---|---|---|
| Before | 945.02 kB | 270.63 kB | entry 452.28 kB (140.22 gz) + charts 461.30 kB (121.89 gz) + icons 31.44 kB (8.52 gz) |
| After | 327.26 kB | 102.27 kB | entry 117.24 kB (38.24 gz) + react 186.75 kB (58.63 gz) + icons 23.27 kB (5.40 gz) |

The landing page now loads no chart or AI chunk. Charts (457 kB, 121 kB gz) and staff pages (115 kB, 33 kB gz) load after sign-in.

**3.2 Cold start and failures.**
- `api()` in `core.tsx` retries a GET once, 800 ms later, on 502, 503 or 504. POST is never retried.
- The landing page calls `/api/health` in the background to warm the function.
- A public report that cannot be shown (unknown, expired or revoked) shows "Report unavailable", the server's reason without the status code, and a line telling the buyer to ask the dealer for a current link.
- Network failures read "We could not reach VoltVault".

Checked with every `AI_*` variable removed (by `scripts/visual_pass.ts`):
- Capture shows only "Read in browser".
- The dashboard copilot lists 3 test-next packs.
- The Assistant answered from the help guide.

**3.3 Verification.**
- New `tests/semifinal.spec.ts`, 3 journeys:
  1. The manager dashboard shows 3 "Test these next" items, and the top one is EV-2505. Circularity lists a second-life pack. A technician scans `data/seed/demo-ev2505-vin.png` (it matches), records 84% at 48,820 mi, and EV-2505 leaves the queue. The manager publishes, the public page shows no VIN, and the PDF holds the base URL.
  2. A GET that gets a 503 is retried once.
  3. An unknown report token shows the friendly message, without "(404)".
- `facts.TESTS_PASSING` is 150, and the README test line matches.

**3.3a Visual pass.**
- `scripts/visual_pass.ts` screenshots 14 pages at 1440, 768 and 390 px into `docs/semifinal/screens/` (42 JPEGs, 10 MB). It fails on sideways scrolling or broken images, and runs the no-AI checks.
- Fixed:
  - On phones, the floating Ask AI button covered the pinned "Confirm and add to Timeline" button on Capture. It now sits above it on capture pages.
  - The dashboard charts were forced into two columns at every width; they stack on phones now.
  - The vehicle tables hide the Pack column on phones, so numbers and the Open link fit.
  - The Circularity route table clipped its Recommendation column on phones. Phones now show vehicle, health and recommendation, and the chips wrap.
  - At 768 px the appraisal override labels sat beside their fields; they now stack above them.
  - "~1 yrs" now reads "~1 yr".
  - The backtest note on Sources said every miss was a sudden jump. It now separates readings above the range from readings below it.
  - The landing hero illustration showed figures that no code produced (88–92%, +$640, "Module 9"). It now shows what VoltVault gives, in words.
  - The BloombergNEF card takes its $/kWh from `facts.ts`.
- Not fixed, by choice:
  - On phones, long model names wrap over two or three lines in tables (for example "Mustang Mach-E"). It is readable, and shortening names would hide the trim.
  - At 390 px the floating Ask AI button overlaps the right edge of a card while scrolling, as on any floating button. It never covers a primary action now.

**3.4 Demo kit.**
- `docs/demo-script.md` is rewritten for four minutes, built on EV-2505. Every figure in it was read from the app on the reset seed, before and after the demo reading:
  - Health 86.5% → 85.1%.
  - "Age and mileage alone predicted 90.7% (87–95%)".
  - Battery adjustment −$413 to −$82 → −$443 to −$228.
  - Afterwards the queue shows EV-2507 and EV-2506.
- `docs/semifinal/DEMO_DAY_CHECKLIST.md`: T-60 steps, fallbacks A, B and C, and seven jury answers, each pointing at the file that proves it.
- `scripts/make_samples.py` also writes three EV-2505 demo files in `data/seed/`: a VIN QR label, a charge screen and a health screen (84%, 16 Nov 2026, 48,820 mi). The original two samples are byte-identical.
- I ran the in-browser OCR on both screens. The charge screen gave "We could not confirm this is battery health". The health screen filled 84, 16/11/2026 and 48,820.

### Verification run (14 Dec 2026)

| Check | Result |
|---|---|
| `.venv/bin/python -m pytest apps/api/tests -q` (SQLite) | **138 passed** |
| pytest on PostgreSQL | not run: no PostgreSQL on this laptop (team step below) |
| `ruff check apps/api scripts` | pass |
| `npm run typecheck` / `build` / `format:check` | pass / pass / pass |
| `npm run test:e2e` (Chromium, includes the axe scans) | **12 passed, 1 skipped**. The skip is the photo OCR journey, which needs a local OCR provider, as before. |
| `PLAYWRIGHT_BROWSER=webkit npm run test:e2e -- tests/mobile-browser.spec.ts` | **1 passed** |
| `node --experimental-strip-types scripts/visual_pass.ts` | no layout problems, no broken images; no-AI checks pass |

### Decisions

- **Test count = 150.** That is 138 pytest plus 12 Playwright journeys that passed in Chromium. The skipped journey and the WebKit re-run of an existing journey are not counted.
- **Demo images are demo data.** The original `sample-health.png` reads 28,500 mi, below EV-2505's 48,700, so I added EV-2505 versions instead of changing the samples the tests use. The VIN label is a QR code (the scanner reads QR, Code 39, Code 128, Data Matrix and PDF417). The demo VIN `DEMO0000SF0000005` is synthetic and not a valid VIN, and the scan says so.
- **Hero figures removed.** Rule 1: the landing illustration's numbers did not come from code or data, so they became words.
- **Screenshots are JPEG** (quality 80) to keep the repo at 10 MB for the set, not 20 MB.
- **Charge-screen check is not in the e2e suite.** Tesseract.js downloads its engine from a CDN on first use, which a test should not depend on. The server-side rule it relies on is covered by `test_workflow.py` and `workflow.spec.ts`, and I ran the browser OCR by hand (above).
- **One commit for the turn.** The five subtasks share `main.tsx`, `staff.tsx` and `style.css`.

### Needs the team

In this order:

1. **Push.** `git push -u origin semifinal`. This needs `sneharc16` to have write access (Turn 1 step 1). Nothing from Turns 1 to 3 is on GitHub yet.
2. **Preview check.** When Vercel builds the preview for `semifinal`, run:
   `ADMIN_TOKEN=<value> .venv/bin/python scripts/smoke_deploy.py <preview URL> --write --reset`
   If Deployment Protection blocks it, set `VERCEL_AUTOMATION_BYPASS_SECRET` (Vercel, Project Settings, Deployment Protection, Protection Bypass for Automation) in your shell and run it again. The preview shares the Neon database with production, so `--reset` resets production data too.
3. **Merge to production.** Open a pull request from `semifinal` into `main` and merge it on GitHub (never push to `main` directly). Wait for the production deploy to finish, then run:
   `ADMIN_TOKEN=<value> .venv/bin/python scripts/smoke_deploy.py https://volt-vault-tekion.vercel.app --write --reset`
   Every row must pass. Check that `https://volt-vault-tekion.vercel.app/api/health` shows `"persistent": true` and the merged commit.
4. **PostgreSQL tests.** Run pytest once against a PostgreSQL database (for example a Neon branch): `DATABASE_URL=<postgres URL> .venv/bin/python -m pytest apps/api/tests -q`.
5. **Phone check.** On production, publish one report and scan its QR with a phone, and with a second phone if you have one (iPhone and Android).
6. **Record fallback B.** Rehearse `docs/demo-script.md` on production and screen-record it (about four minutes). Keep the file on the demo laptop. Reset afterwards with `scripts/reset_remote.py`.
7. **Demo morning.** Follow `docs/semifinal/DEMO_DAY_CHECKLIST.md` from T-60.

### What's left

- Everything under "Needs the team". No further code turn is planned before the demo.

## Turn 4: plan foundations, model governance, small fixes (14 Dec 2026)

`docs/TECH_PLAN.md` is now the source of truth. Turns 4 to 10 implement it, and `PLAN.md` now lists them in place of the old Turn 4 idea. One commit per item on `semifinal`. Nothing is pushed.

### What changed

**4.0 CLAUDE.md.** Rule 2 now allows model, threshold and rule changes only where TECH_PLAN requires them. Three rules are new: 10 (synthetic data), 11 (heavy packages stay out of the Vercel function) and 12 (full suites and real counts before a turn closes).

**4.1 Data licences.** `docs/data-licences.md` covers every dataset in the plan: ID, URL, licence as stated at the source, allowed use and whether it has independent capacity labels.
- Only Zenodo 22643868 (CC BY 4.0) is `train`.
- TUMFTM is CC BY-NC 4.0 and `benchmark-only`, with no SOH values. EVBattery is `benchmark-only`.
- INL/DOE OSTI 1876633 has repeat lab capacity tests (static capacity and HPPC) for 21 year/make/model vehicles. Its terms are not stated on the dataset page, so it is `not-cleared`.
- The commercial-fleet and Changan pages refuse automated access, so both are `not-cleared`.

`test_data_licences.py` fails if a training script reads a dataset that is missing from the file or not cleared to train.

**4.2 Evaluation harness.**
- `apps/api/app/ml/metrics.py` (pure Python) does repeated grouped K-fold, car-level 95% bootstrap intervals, coverage per age group, a paired improvement interval and `selection_passes()` (rule 9).
- `python -m scripts.ml.evaluate --model <name>` writes `docs/ml/reports/<name>.json`. The candidates are `fleet_average`, `age_bins`, `linear`, `gradient_boosting` and `linear_reading`.
- It reproduces `health_model.json` exactly. Linear: 2.22 (95% CI 2.04–2.41), coverage 0.809 (0.78–0.84), width 7.07. Linear + reading correction: 1.69 (1.55–1.82), coverage 0.77.
- 5×3 grouped cross-validation, linear: 2.17 (2.09–2.25), coverage 0.81. Reading correction: 1.59, coverage 0.80.
- Gradient boosting still fails rule 9. Its improvement interval [-0.07, 0.09] includes zero, its range is wider, and coverage drops 10 points for cars aged 0–3.

**4.3 Data check.**
- `scripts/ml/prepare_zenodo.py` downloads `Data SO BEV,PHEV.xlsx` into `data/raw/` (gitignored). Its MD5 `31c2d891…` matches Zenodo.
- The file has 15 columns (`docs/ml/zenodo-columns.md`) and **no make, model or chemistry**. Our processed CSV is exactly its 2,742 BEV rows.
- TECH_PLAN now says the H challengers train on the available features until Tekion VIN-linked tests arrive.

**4.4 Rule changes the plan requires** (TECH_PLAN Model L note, Model P data volume, rules 4 and 10):
- **Trend gate:** a car's own slope now needs reading dates spanning at least 2 years with no conflicts (was 3 dates over 6 months). Life numbers now come from the Bayesian forecast's crossing times (`forecast.crossings()`); the observed slope shows only as an "observed trend" line. Updated: workspace, buyer report, PDF, "How?" panel, assistant guide, README.
- **Calibration:** 300 measured sales before the pooled value is used, 50 per model for a model offset (was 30 and 5). The Tekion card and its "How?" panel show "N of 300 measured sales".
- **Pricing:** `health_at_horizon` and the offer use a 90% range (z = 1.645) and are labelled as such. Displays stay at 80%.
- **Replacement cost:** the field is now "Pack replacement cost per kWh (BNEF pack price is a lower bound)". There is an optional per-model override (`pack_cost_overrides`, "Make Model = USD per kWh"), validated by the API.
- **Domain guard:** outside 0–8.3 years or 163,600 km, `car_prior` returns the fleet prior and the forecast says "Outside the model's training range (ages 0–8.3 yrs, up to 163,600 km): using the fleet prior". No demo car is outside the range.
- **No double counting:** a test proves the adjustment is exactly (health − typical) × rate, with no mileage term.

**4.5 Model registry.**
- `scripts/ml/build_registry.py` writes `apps/api/app/data/model_registry.json` from the reports. It covers H, the reading correction, the retired gradient-boosting challenger, L and P.
- L and P say "Not yet evaluated". No held-out numbers are invented for them.
- Every appraisal decision stores `models`: versions, inputs (vehicle, readings, events, calibration) and ranges. `reproduce()` recomputes an old offer from them alone, and a test checks that it matches.
- The outbox payload gains an optional `models` field. v1 stays compatible.

**4.6 Drift.**
- `apps/api/app/ml/drift.py` and `GET /api/ml/drift` (manager only) compare Model H's age-and-mileage estimate with every confirmed diagnostic or independent test. They use a rolling window of 200 and alert below 75% coverage or above 1.2 × the reference error.
- The reference is the European development test, labelled as such.
- Sources has a "Model health" card. On the demo store it shows "Synthetic demo data… not model performance" (106 synthetic tests, which would alert).
- `scripts/ml/nightly.py` runs drift, then the evaluation, and exits 1 on an alert. It is scheduled by cron, not Vercel Cron (`docs/ml/README.md`, `DEPLOY.md`).

**4.7 UI.**
- `/technology` is rewritten to mirror TECH_PLAN:
  - H, L, P and the agent, with inputs and ship criteria;
  - live status, training data and held-out metrics with CIs from the public `GET /api/public/model-registry`;
  - the baseline and age-group tables;
  - the 13 robustness rules and the data-platform flow;
  - the 14-step build order with status;
  - PINN under "Not in the plan".
- The "How?" panels and the Sources card label held-out figures "549 held-out cars from Czechia, Slovakia and Poland" (rule 11).

### Plan-required changes to models, thresholds and rules (rule 2 record)

| Change | Plan section |
| --- | --- |
| Trend gate 3 dates / 183 days → 2 years; life from forecast crossings | Model L, "How much data a per-car slope needs" (build order task 3) |
| `calibration.MIN_SALES` 30 → 300, `MIN_PER_MODEL` 5 → 50 | Model P, "Data volume" (task 3) |
| Pricing range 80% → 90% (z 1.2816 → 1.645) | Rule 10 |
| Fleet prior outside the training domain | Rule 4, production requirement "Domain guard" |
| Replacement-cost label and per-model override | Model P, "Until then (in use)" |

`health_model.json`, its coefficients and the reading correction are unchanged.

### Demo figures that changed (read on a fresh seed)

- EV-2505 before the demo reading: battery adjustment was −$413 to −$82, now **−$456 to −$34**. After the reading: was −$443 to −$228, now **−$473 to −$198**, and the suggested offer is **$10,727 – $11,002**. This comes from the 90% pricing range.
- EV-2505's life card now projects 80% in **1.2 – 4.3 yrs (9k – 31k mi)** from the forecast. It used to say it needed three reading dates.
- The forecast figures in the script (85.1%, 82–88%, 90.7%, 78%/47% weight, 2.6 years) are unchanged.
- `docs/demo-script.md` is updated with these figures.

### Verification run (14 Dec 2026)

| Check | Result |
| --- | --- |
| `.venv/bin/python -m pytest apps/api/tests -q` (SQLite) | **171 passed**. With `data/raw` absent, the Zenodo file check is skipped (170 + 1 skipped). |
| `ruff check apps/api scripts` | pass |
| `npm run typecheck` / `build` / `format:check` | pass / pass / pass (the chunk-size warning was there before this turn) |
| `npm run test:e2e` (Chromium, with axe scans) | **14 passed, 1 skipped** (the photo OCR journey, as before) |
| `PLAYWRIGHT_BROWSER=webkit … mobile-browser.spec.ts` | 1 passed |
| `scripts/visual_pass.ts` | no layout problems; the no-AI checks pass |
| `python -m scripts.ml.evaluate` for all 5 candidates | reproduces `health_model.json`; reports in `docs/ml/reports/` |

`facts.ts` now holds 171 + 14 = 185, and TECH_PLAN rule 13 and the README test line say the same.

### Decisions

- **Test changes, with reasons.**
  - `test_demo_fleet`: the healthy older Bolt (EV-2504) now has a 90% adjustment range of −$26 to +$351. The test now checks that the range favours the pack (upper end above zero, positive sum), not that its low end is above zero.
  - `test_life` and `test_market_and_tekion` are rewritten for the new gate and thresholds.
- **Model-specific effect = model offset.** Calibration has per-model offsets, not per-model health slopes, so the 50-per-model threshold applies to the offsets. A per-model health effect belongs to Model P (Turn 8).
- **Calibration interval stays at 80%.** It only gates whether the market rate is used. Turn 4 asked for 90% on `health_at_horizon` and the offer only.
- **Life without a crossing in 20 years** shows "X yrs or more" (`open_ended`), not a made-up upper bound.
- **Drift alerts on the demo** are shown as "Would alert on real data", because demo readings are synthetic (rule 10).
- **No Vercel Cron.** The evaluation needs `scripts/` and runs longer than a request should.
- **`HELD_OUT_LABEL` and the error intervals live in `facts.ts`** and are tested against the registry. The registry's 1.545 rounds to 1.54.
- **Grouping:** the Zenodo file has no vehicle ID and one test per car, so the row is the car.
- **`scripts/ml/prepare_zenodo.py` is new.** The turn said to extend it, but it did not exist yet.

### Needs the team

1. **Licences by hand:** open the BEV commercial-fleet and Changan articles in a browser and record the data statement and licence. Ask OSTI/INL for the terms of OSTI 1876633 (`docs/data-licences.md`, "Open checks").
2. **Push and preview** as in Turn 3: `git push -u origin semifinal`, then run the preview smoke check.
3. **Rehearse** the updated `docs/demo-script.md`, which has new adjustment and life figures for EV-2505.
4. **Optional nightly job:** schedule `scripts.ml.nightly` on a machine with the repo (`docs/ml/README.md`).

### What's left

Turns 5 to 10 (`docs/semifinal/TURN_5_…` to `TURN_10_…`).

## Turn 5: appraisal agent (15 Dec 2026, branch `semifinal`, not pushed)

### Review fixes from Turn 4 (before Turn 5)

- **`bev-commercial-fleets` cleared to train.** The RWTH record page shows a bot check to scripts, so the terms were read from the repository's own OAI-PMH metadata (marcxml and oai_dc) for record 979878: DOI 10.18154/RWTH-2024-01907, open access, "Creative Commons Attribution CC BY 4.0", file `Electric_Vehicle_and_Battery_Data.zip`, 9 vehicles, field test 2014 to 2016, periodic chassis dynamometer capacity tests. `docs/data-licences.md`, the TECH_PLAN links and `test_data_licences.py` are updated. `osti-1876633` stays `not-cleared`, and the test checks it.
- **Model health counts real tests only.** `ml/drift.py` now drops any reading whose reading or vehicle carries demo or synthetic provenance (demo fixture, demo technician, DEMO VIN, `synthetic: true`). The card headline is "Monitoring ready: N of 200 real diagnostic tests", with no coverage figure or alert until real tests exist (0 of 200 on the demo store). The synthetic run sits in a collapsed "Pipeline test on demo data (synthetic, not model performance)" section with no alert styling. The nightly job only exits 1 on real alerts.

### What changed

- **`apps/api/app/agent/`** (LangGraph 1.3.3, LangChain core 1.9.4, pinned in `api/requirements.txt`):
  - `graph.py`: gather → read_screen → health → life → price → explain → approve (`interrupt()`) → send. Branches: no confirmed reading → `capture_requested` (a capture task on the work queue); no offer possible (battery inclusion unknown) → `blocked`; edit or reject → back to `price` with the manager's amount and reason, then explain and approve again. Out-of-domain cars use the fleet prior, and the explanation quotes the domain message.
  - `tools.py`: LangChain tools that call the existing functions directly (assessment, `life()`, `_pricing()` and `appraisal()`, vPIC decode, the reader chain). Model L and Model P are not shipped, so life uses the forecast and price uses the pricing rule; both say so.
  - `explain.py`: a fixed template, or an LLM draft (Anthropic via `langchain-anthropic` when `ANTHROPIC_API_KEY` is set, else any OpenAI-compatible endpoint). The prompt holds only tool outputs. Every number in a draft must equal, after rounding, a number in those outputs; otherwise the template is used and the reason is stored on the step.
  - `checkpoint.py`: LangGraph's SQLite saver on the app's SQLite file, or its Postgres saver when `DATABASE_URL` is PostgreSQL. A connection per call; nothing about a run stays in memory.
  - `trace.py`: `agent_runs` and `agent_steps` tables (dealer-scoped) with inputs, outputs, tool calls (with their "How?" panel), model versions, approver, reason and timestamps.
- **Routes** (managers only, as on the appraisal desk): `POST /api/vehicles/{id}/agent-appraisals`, `GET /api/agent-appraisals/{run}`, `POST /api/agent-appraisals/{run}/decision`, plus `GET /api/agent-appraisals?status=awaiting_approval` for the drafts list. `GET /api/tasks` (managers and technicians) lists capture tasks; a confirmed reading closes the task.
- **Accept** writes an immutable decision (`agent-<run>`, with model versions, inputs, ranges, the explanation and the edit/reject history), then the Tekion outbox entry (`agent-<run>`, payload v1 plus an optional `decision` field). Both ids come from the run, so a second accept writes nothing new. Edit or reject needs a reason of 10+ characters. New evidence after the draft returns 409.
- **UI:** "AI appraisal" panel on the appraisal desk (step timeline, each figure with its "How?" link, the draft, Approve / Edit / Reject, "Sent to Tekion outbox"); "Drafts waiting for approval" in the manager's dashboard copilot; "Capture requested" on the work queue; the Technology page shows the agent from the registry and marks build-order task 6 done.
- **Registry:** `scripts/ml/build_registry.py` adds `agent` (`appraisal-agent-v1`, "Not a model … computes no numbers", no held-out numbers). Re-run, so `as_of` is 2026-12-15; the model entries are otherwise unchanged. The agent version is now stored on every offer.
- The demo reset deletes the dealer's agent runs, steps and checkpoints.

### Verification run (15 Dec 2026)

| Check | Result |
| --- | --- |
| `.venv/bin/python -m pytest apps/api/tests -q` (SQLite) | **191 passed** (17 new in `test_agent.py`, 2 new drift tests, 1 new registry test, reset test extended) |
| `ruff check apps/api scripts` | pass |
| `npm run typecheck` / `build` / `format:check` | pass / pass / pass |
| `npm run test:e2e` (Chromium, with axe scans) | **15 passed, 1 skipped** (photo OCR journey, as before); new `tests/agent.spec.ts`: start → approve → outbox |
| PostgreSQL run with `TEST_DATABASE_URL` | **Not run.** No PostgreSQL here. The Postgres conninfo is unit-tested; the Postgres saver itself is not. |
| Agent packages in the Vercel function | Installed with the API pins in a clean venv: no numpy; site-packages 82 MiB before, 200 MiB after. |

`facts.ts` now holds 191 + 15 = 206; TECH_PLAN rule 13 and the README say the same.

Agent tests cover: happy path, no reading, out of domain, reject → re-run, edit, double approval, a restart mid-pause (the decision is made from a fresh Python process on the same database), the number-match check (a fake LLM that injects a wrong number, one that quotes only tool numbers, one that times out), model choice from env, role checks, dealer scoping, the stale-evidence guard and that the outbox is never written before approval.

### Decisions

- **The agent runs in the API**, not a separate service: the packages install without numpy (TECH_PLAN serving constraint holds).
- **Agent routes do not hold the request-wide write lock.** On SQLite the checkpointer has its own connection and would wait on that lock, so each graph step writes in its own short transaction instead. A run moves `awaiting_approval → deciding` atomically, so two decisions cannot both resume it.
- **Default Anthropic model `claude-haiku-5-5`** for short explanation drafts; override with `AGENT_ANTHROPIC_MODEL`.
- **The manager's own reason never goes into the LLM prompt** (TECH_PLAN: the prompt receives only tool outputs). The template says "the manager's edit"; the reason is kept on the decision and the trace.
- **Draft offer = midpoint of the suggested range**, the same rule as "Accept appraisal" on the desk.
- **Read screen uses an existing extraction** on the attachment when there is one, else runs the reader chain; the technician-confirmed value is always the one used, and the reader value is only recorded.
- **Capture tasks** are a new `task` record. They show on the work queue (dashboard) for managers and technicians.
- **`registry.versions()` now includes `agent`**, so desk decisions and outbox payloads carry it too; `test_model_registry` is updated for that.
- **Agent tests use their own dealer** (`agent-test`) so fleet-wide demo counts in other tests do not change.

### Needs the team

1. **PostgreSQL:** run `TEST_DATABASE_URL=postgresql+psycopg://... .venv/bin/python -m pytest apps/api/tests -q` against a scratch database, to exercise the Postgres checkpointer (`test_a_paused_run_resumes_after_a_restart` covers it).
2. **Preview deploy:** push `semifinal` and check the preview builds with the larger function, then start and approve one AI appraisal there and run the smoke check.
3. **Optional:** set `ANTHROPIC_API_KEY` (or the existing `AI_BASE_URL` / `AI_CHAT_MODEL`) in Vercel to have explanations drafted by a model; without it the template is used. Leave LangSmith off for the demo.
4. **Licences still open:** `changan-natcomms` (read the data statement in a browser) and `osti-1876633` (ask OSTI or INL). `bev-commercial-fleets` is done.
5. **Rehearse** the AI appraisal on the desk (e.g. EV-2508) after a demo reset.

### What's left

Turns 6 to 10.

## Before Turn 6: Turn 5 gaps (15 Dec 2026, branch `semifinal`, not pushed)

### Function size budget

- New `scripts/check_function_size.py`. It installs `api/requirements.txt` into a clean temporary folder with the Linux x86_64 CPython 3.12 wheels that the Vercel build uses. It adds the files that `vercel.json` bundles (`apps/api/**`, `api/`) and exits 1 above **400 MB**. `--native` measures this machine's wheels instead. `test_function_size.py` covers the budget logic with the install stubbed out.
- **Run it at the end of every turn** and record the size here.
- First run (15 Dec 2026): **128.0 MB** (packages 127.5 MB + app files 0.5 MB), within budget. Largest: zstandard 22.8, sqlalchemy 12.2, psycopg_binary.libs 10.4, openai 9.7, anthropic 9.3 MB. Turn 5's 200 MiB figure was a macOS venv's whole site-packages, pip included, so the two numbers are not comparable.

### PostgreSQL run

**Not run: no PostgreSQL here.** The brief says a local Postgres 16 runs on this Mac with `voltvault_test`. On 15 Dec 2026 nothing was listening on port 5432 (connection refused on `::1` and `127.0.0.1`). There was no `postgres` process, no Unix socket in `/tmp`, no `psql` or `pg_ctl` on the PATH, and no Homebrew. Installing a bundled Postgres into a scratch venv (`pgserver`) was blocked by the session's permission check, so it was not used. Neither run has happened: the full pytest suite with `TEST_DATABASE_URL`, including `test_a_paused_run_resumes_after_a_restart` on the Postgres checkpointer, and the app on `DATABASE_URL=postgresql://localhost/voltvault` with the reset and `scripts/smoke_deploy.py --write --reset`. Turn 6 adds Postgres-only code (SKIP LOCKED claiming, row-level security and its role) that has also not run against a real server. See "Needs the team" under Turn 6.

### Real LLM appraisal on EV-2508

**Skipped: no key.** There is no `.env` file in the repo and `ANTHROPIC_API_KEY` is not set in the shell. The real-model run on EV-2508 and the number-match check against a real draft have not happened. The matcher and prompt are unchanged. To run it later, put the key in `.env`, start the app with `./scripts/start.sh`, reset the demo, and start an AI appraisal on EV-2508 from the appraisal desk. The step trace shows whether the draft was accepted or replaced by the template, and why.

## Turn 6: Tekion data platform with an APC sandbox (15 Dec 2026, branch `semifinal`, not pushed)

### What changed

- **APC sandbox** (`apps/apc_sandbox/main.py`, 6.1): client-credentials token; paged inventory, repair-order and deal lists with modified-since cursors and 429 + `Retry-After`; an appraisal write-back that dedupes on `Idempotency-Key`; HMAC-signed webhook delivery with retries, configurable duplicates and reordering; a per-dealer switch that also sends `app.disabled`. Data comes from `scripts/sandbox/generate.py`: 3 dealers, 20 vehicles each (14 EV, 6 non-EV), repair orders with free-text battery notes and some tool reports, EV trade-ins and their later retail or wholesale sales, and 81 to 82 webhook events per dealer including later updates. Every record is `synthetic: true`. `--check` keeps the committed files fresh.
- **Pilot platform** (`apps/api/app/platform/`, 6.2):
  - `apc.py` is the only module with Tekion-specific names. The CSV column aliases moved there too.
  - The receiver verifies the signature (401 and a log line on failure, 5-minute replay window), drops non-EV records and customer fields, stores one raw event per event id, and acks in under a second (tested).
  - The worker claims with `FOR UPDATE SKIP LOCKED` on PostgreSQL and `BEGIN IMMEDIATE` on SQLite. It maps, applies rows only when newer, lists unmappable records per dealer with the reason, releases dead claims after 10 minutes, and projects into the app. It runs as `python -m scripts.platform.worker`, drains up to 25 events or 5 s after each webhook, and has a manager "Process now" endpoint.
  - Seven clean tables follow the data contracts. Every row carries `dealer_id`, `source`, `received_at`, `raw_event_id`, `modified_at` and `synthetic`.
  - **CSV imports moved onto this path.** One raw event per row with source `csv_export`; the existing Tekion import tests pass unchanged.
  - Customer fields are removed before the raw write, and the clean mappers copy allow-listed fields only.
  - Consent scopes filter `governance.training_rows()`.
  - PostgreSQL row-level security: `dealer_isolation` policies on `app.dealer`, set with `SET LOCAL`, under a non-owner role `voltvault_dealer`.
  - Backfill and reconcile: cursor pulls that honour `Retry-After`, 02:00 to 05:00 in the dealer's time zone.
  - The outbox delivers after commit with backoff from 30 s doubling to a 1 h cap, 10 attempts, and one idempotency key per appraisal version. The desk's "Send to Tekion" and the agent's send step both use it.
  - Kill switch: local, or from the sandbox.
  - Deletion: rows go, retraining marks are set, and a counts-only receipt is kept.
  - A nightly raw copy goes to `OBJECT_STORE_URL`.
- **Repair-order extraction** (`platform/ro_extract.py`, 6.3): LangChain `with_structured_output` with the configured LLM (the agent's settings), the rule parser otherwise, and a fallback on LLM failure. Charge level is rejected as health. Candidates become capture drafts that a person confirms on the Tekion sync page, or are marked `matched_tool_report` when a tool report on the same repair order agrees.
- **Tekion sync page** (manager, 6.4 and 6.5): event delay, unmapped list, outbox with "Waiting to sync" / "Stopped retrying" and Retry, last successful sync, model versions, alerts (in-app, plus email when `ALERT_EMAIL` and `SMTP_HOST` are set), rollout mode, the on/off switch, candidates to confirm, consent, and the shadow comparison with a JSON export. The desk and the AI appraisal panel show the outbox state. `docs/runbook.md` covers every failure in the plan's reliability table and every alert.
- **Rollout modes:** sandbox, shadow (computes and compares, posts nothing, outbox state `shadow`), write_back and pilot.
- **Running it together:** `./scripts/platform/run_local.sh` starts the sandbox, API, worker and web app with no Docker. `compose.yaml` gains `sandbox` and `worker` services under the `platform` profile; they were not run because there is no Docker here.
- Docs: `docs/data-platform.md` (with the Vercel scheduling choice) and `docs/runbook.md`. New env variables are in `.env.example` and DEPLOY.md.

### Repair-order extraction report (`docs/ml/reports/ro_extraction.json`)

500 templated notes, rule parser (no LLM key here). **Synthetic notes, upper bound, not real-world performance.**

| Field | Precision | Recall |
| --- | --- | --- |
| value | 1.0 | 0.971 |
| unit | 1.0 | 0.971 |
| tool | 1.0 | 1.0 |
| date | 1.0 | 1.0 |
| measurement type | 1.0 | 0.971 |

Charge levels accepted as health: 0. The misses come from one template ("State-of-health test with MDI 2: 74.7 pct"). The parser was not tuned to it, because tuning to the evaluation set would inflate the score. The rule parser and the templates were written together, so these scores are an upper bound. TECH_PLAN's 500 hand-labelled **real** repair orders are still needed. `nightly.py` re-runs this report.

### Local run of the whole stack (15 Dec 2026, scratch SQLite database)

`run_local.sh` started the sandbox, API and worker. Over real HTTP:
- **Deliveries:** 93 webhook deliveries (with duplicates and reordering), all answered 200. 70 raw events were stored, because the 12 non-EV records were dropped at the receiver. 67 were applied and 3 older updates ended `stale`; 0 were unmapped.
- **Clean tables:** 14 vehicles, 42 service visits, 53 battery readings, 10 deals. 13 note candidates waited for confirmation.
- **Signature check:** a request with a bad signature got 401 and raised the `signatures` alert.
- **AI appraisal:** an AI appraisal on `tk-sbx1ev00000000001` was approved. The outbox posted it to the sandbox in one attempt with key `voltvault:demo:agent-…:v1`, and the sandbox recorded one appraisal.
- **Reconcile:** `scripts.platform.worker reconcile` made 3 requests and pulled 66 records. All of them were already applied, so none changed anything.

### Verification run (15 Dec 2026)

| Check | Result |
| --- | --- |
| `.venv/bin/python -m pytest apps/api/tests -q` (SQLite) | **238 passed, 1 skipped** (the row-level security test, PostgreSQL only). New: `test_platform.py` 26 (+1 skipped), `test_ro_extraction.py` 13, `test_apc_sandbox.py` 5, `test_function_size.py` 3 |
| PostgreSQL (`TEST_DATABASE_URL`) | **Not run**: no PostgreSQL server here (see "Before Turn 6") |
| `ruff check apps/api apps/apc_sandbox scripts` | pass |
| `npm run typecheck` / `build` / `format:check` | pass / pass / pass |
| `npm run test:e2e` (Chromium) | **17 passed, 1 skipped** (photo OCR journey, as before). New `tests/tekion-sync.spec.ts`: connect, process now, shadow mode, axe scan; the technician has no Tekion sync link |
| `scripts/check_function_size.py` | **128.7 MB** of 400 MB (packages 128.0 + app files 0.7). `tzdata` was added to `api/requirements.txt`; the sandbox, generator data and `boto3` are not in the function |

`facts.ts` now holds 238 + 17 = 255. TECH_PLAN rule 13 and the README say the same.

### Decisions

- **Plan sections implemented:**
  - "Tekion data platform": Layers and tools, Data contracts, Battery results inside repair orders, Multi-dealer rules.
  - "For Tekion's engineers": Dealer control, Load on Tekion, Reliability, Security (signatures), Rollout, Observability.
  - Alert thresholds come from the plan's targets: event delay over 5 min. The outbox alerts at 5 min (the plan's write-back target is 1 min), or above 10 waiting. These are new thresholds, not model changes.
  - No model, health threshold or pricing rule changed.
- **Customer fields are removed before the raw write, not only in the clean layer.** This is safer: the raw table and its nightly copy hold no contact data either.
- **Non-EV records are dropped at the receiver** (the plan) **and again in the worker** (the turn). A record without a fuel type goes to the error list. CSV inventory exports have no fuel type, so they are taken as EV reports, as before.
- **Sandbox dealer ids equal app dealer ids** (`demo`, `lakeside`, `harbor`), so the sandbox's `demo` feeds the demo dealer. A mapping from Tekion dealer ids belongs in `apc.py` once real ids exist.
- **APC posting now needs only the base URL, client ID and secret.** The dealer ID and paths default to the app dealer and the sandbox contract paths. `test_apc_stays_off_without_partner_configuration` still holds.
- **A dealer not connected to the platform** keeps the old behaviour: post when APC is configured. The kill switch and modes apply to connected dealers.
- **One webhook secret** (`APC_WEBHOOK_SECRET`) for all dealers until Tekion says how it signs.
- **The status page shows the signed-in manager's own dealer only.** A cross-dealer support view is the CLI (`scripts.platform.worker status`), so no manager sees another dealer's data.
- **Repair orders often arrive before the car is in inventory.** When the app vehicle is created, its clean history (tool reports, candidates) is projected then.
- **Projected vehicles keep "battery included: unknown".** The manager answers it (the existing valuation step) before an offer, as for CSV imports.
- **Pulled records use their own event ids** (`pull:<resource>:<id>:<modified>`), so a reconcile stores them again. The modified-time rule makes them `stale`. That is wasted rows, not wrong data; noted for the scale step.
- **No Vercel Cron**; see `docs/data-platform.md` "Scheduling on Vercel".
- **`tzdata` added to the function** so dealer time zones work without OS zone files (0.5 MB). `boto3` is in `apps/api/requirements-platform.txt`, worker only.
- **Test change:** `test_agent.py` expects the send result's new `state` field (`held`).
- **Demo reset** deletes the demo dealer's platform rows. Projected sandbox cars stay in the demo fleet until a full reset, so try the sandbox on a scratch database.

### Needs the team

1. **Start PostgreSQL**, then run the Turn 5 gap item:
   - `TEST_DATABASE_URL=postgresql://localhost/voltvault_test .venv/bin/python -m pytest apps/api/tests -q`. This now also runs the row-level security test, SKIP LOCKED claiming and the `voltvault_dealer` role setup.
   - `createdb voltvault`, then start the app on `DATABASE_URL=postgresql://localhost/voltvault`, reset, and run `scripts/smoke_deploy.py --write --reset`.
   - Or allow Claude to run a bundled Postgres in a scratch folder.
2. **Real LLM check:** add `ANTHROPIC_API_KEY` to `.env` and run one AI appraisal on EV-2508 (see "Before Turn 6"). With the key set, `python -m scripts.platform.ro_eval` also scores the LLM extractor on the 500 notes.
3. **Neon role:** on the deployed database, check that the app user can `CREATE ROLE`. If not, the policies exist but do not bind the owner; the log says "Row-level security role voltvault_dealer not available".
4. **Push and preview** when ready (`git push -u origin semifinal`). Set `APC_WEBHOOK_SECRET` only if you want the receiver live on the preview.
5. **Rehearse** the Tekion sync page on a scratch database with `./scripts/platform/run_local.sh`.

### What's left

- Real Tekion mapping, sandbox access and shadow mode at a dealer (build-order tasks 7, 9 and 10).
- 500 hand-labelled real repair orders for task 11.
- The PostgreSQL runs above.
- Turns 7 to 10.

## After Turn 6: PostgreSQL runs and label fixes (15 Dec 2026, branch `semifinal`, not pushed)

### PostgreSQL test suite

PostgreSQL **16.2** from the `pgserver` wheel, run from a scratch folder outside the repo (trust auth, localhost:5432, current user is a superuser). `TEST_DATABASE_URL=postgresql://localhost/voltvault_test .venv/bin/python -m pytest apps/api/tests -q`:

- First run: the suite did not start. `conftest.py` passed the plain `postgresql://` URL to SQLAlchemy, which picks psycopg2 (not installed).
- After that fix: **237 passed, 2 failed.** Both failures were test assumptions that only held on SQLite. `test_checkpointer_uses_the_app_database` asserted the SQLite saver, and `test_simultaneous_cold_starts...` repeated the psycopg2 URL problem. The app code needed no change.
- After the fixes: **239 passed, 0 skipped.** That includes `test_a_paused_run_resumes_after_a_restart` on the Postgres checkpointer, `test_skip_locked_claims_never_overlap` and `test_row_level_security_blocks_cross_dealer_reads_and_writes`. The role `voltvault_dealer` was created as a non-superuser, and the test reads without a dealer filter and sees only its own dealer, so the policy binds even though the app user is a superuser.
- SQLite is unchanged: 238 passed, 1 skipped.

### App on a fresh PostgreSQL database

`createdb voltvault` (empty), then `DATABASE_URL=postgresql://localhost/voltvault ADMIN_TOKEN=<random> ./scripts/start.sh`:
- **Health:** `/api/health` reported `database: postgresql, persistent: true`. A cold start migrated and seeded the empty database.
- **Reset:** the admin reset returned 38 vehicles and 6 reports.
- **Smoke check:** `scripts/smoke_deploy.py http://127.0.0.1:5173 --write --reset` gave **13 passed, 0 failed**. That covers health, the three sign-ins, 38 vehicles, the circularity plan, the seeded public report and PDF, capturing and confirming a reading (EV-2401, 91.4%, present on 10 of 10 reads), a photo upload (46,199 bytes on 10 of 10 reads), creating and publishing a report, and the admin reset.
- **AI appraisal:** one AI appraisal on EV-2508 (sf-08) through the Postgres checkpointer. It paused at `awaiting_approval` with a draft offer of $16,624. After approval it was `sent`, and the outbox state was `held` because APC is not configured. The run left 10 rows in LangGraph's `checkpoints` table. The demo was reset afterwards.

### Extraction scores labelled (CLAUDE.md rule 10)

The repair-order extraction scores appeared in three places: the report JSON, this file and the evaluation script's output. They were not on the Tekion sync page, the Technology page, the registry or the README.
- Every citation now uses one label, defined once as `ro_eval.LABEL`: "Synthetic notes, upper bound, not real-world performance". It is on the report, the script output and the nightly result.
- The registry's agent entry (where task 11 was still "planned"), the Technology page's build-order note and `docs/data-platform.md` now use the same words.
- The registry text names no file path, because the public registry must not expose internal paths (an existing test caught this).
- New test `test_every_place_the_scores_appear_carries_the_synthetic_label` checks the report, the registry, and any of the Technology page, Tekion sync page, README, data-platform doc and TECH_PLAN that cites the scores.
- SQLite suite: 239 passed, 1 skipped.

## Turn 7: Model L, remaining life (15 Dec 2026, branch `semifinal`, not pushed)

### What changed

**7.1 Field data (task 4)**
- `scripts/ml/fetch_field_data.py` checks every Model L dataset (the TECH_PLAN table plus OSTI 1876633) against `docs/data-licences.md`. `require_train()` is the runtime licence guard.
- The RWTH record serves its zip behind a JavaScript bot check, so the team downloaded it by hand (steps in `data/raw/field/README.md`, the only committed file in that folder). `scripts/ml/field_manifest.json` records the size and SHA-256 of each of its 42 files (199,275,120 bytes), because the repository publishes no checksum.
- TUMFTM and EVBattery (non-commercial, no capacity labels) are not downloaded. IEEE, Changan and OSTI are not cleared; their manual steps are written down.
- `scripts/ml/build_trajectories.py` writes `docs/ml/trajectories.csv` (`vehicle_id, dataset, date, km, value, kind, chemistry, model`), `docs/ml/trajectories_usage.csv` and `docs/ml/trajectories.md` (counts per dataset, the label rule and every excluded test).
- **Result: 27 capacity-test readings from 9 vehicles** (6 Smart, 1 iMiEV, 2 iOn), 2 to 4 tests each, spanning 0.6 to 2.0 years. 5 test directions were excluded for a partial window. Every other dataset has 0 rows, with the reason recorded.

**7.2 Model (task 5)**
- `apps/api/app/ml/model_l.py`: a two-state Kalman filter (health, ageing rate), pure Python.
  - It gives years and km to 80% and 70% with 80% ranges, route chances (reusing the circularity thresholds), readings span and evidence weight.
  - Its note reads "Noise learned from 9 labelled vehicles".
  - A reading marked as the first on a replacement pack restarts the state.
  - A range end not reached within 20 years is `None`, not a number.
  - It also walks LightGBM trees exported to JSON.
- `scripts/ml/train_model_l.py` learns R and Q with OKF's model class and Adam, and writes `apps/api/app/data/model_l.json`:
  - capacity-test noise sd **4.235 points**;
  - Q = diag(0.00098, 0.00134) a year;
  - prior ageing rate **-2.0252 ± 5.3426 points a year** from 9 cars;
  - converged in 2152 steps.
- Reading kinds with no labelled data keep the app's documented noise, labelled "not learned".
- **Usage adjuster** (LightGBM on km a year, fast-charge share and mean temperature; parameters fixed before the run): **not kept**, because it made Model L worse (rule 9).
- `requirements-ml.txt` is new: numpy, pandas, pyarrow, LightGBM, OKF, torch, plus matplotlib and seaborn, which OKF imports without declaring. Use it in `.venv-ml/` (gitignored). `api/requirements.txt` is unchanged.

**7.3 Testing**
`scripts/ml/evaluate_model_l.py` writes `docs/ml/reports/model_l.json`.
- **Method:** each car is left out in turn, and its last test is hidden. Every parameter, including OKF's noise, the priors, the adjuster and the baseline error quantiles, is refitted on the other 8 cars. Model L's predictions come from the serving code itself.
- **Real run on the 9 cars** (80% ranges; error, coverage and width with 95% bootstrap intervals):

| Method | Average error [95% CI] | Coverage [95% CI] | Width |
| --- | --- | --- | --- |
| Model L (Kalman filter) | 5.428 [2.427, 8.996] | 0.778 [0.444, 1.0] | 17.285 |
| Model L with the usage adjuster | 5.86 [3.345, 9.024] | 0.778 [0.444, 1.0] | 17.285 |
| Today's Bayesian line (in use) | 4.375 [2.231, 7.142] | 0.444 [0.111, 0.778] | 5.855 |
| Fleet-average slope | 4.964 [2.367, 7.963] | 0.778 [0.444, 1.0] | 14.189 |
| Per-car straight line | 7.325 [3.049, 12.449] | 0.778 [0.444, 1.0] | 23.052 |

- **Rule 9 for Model L vs the Bayesian line in use: fails.**
  - Average error 5.428 is not at least 5% below 4.375
  - The improvement's 95% interval [-3.387, 0.659] does not exclude zero
  - The range is wider (17.285 vs 5.855)
  - Coverage is no lower overall
- **Usage adjuster vs Model L: fails.**
  - Average error 5.86 is not at least 5% below 5.428
  - The improvement's 95% interval [-1.56, 0.886] does not exclude zero
  - The range is no wider
  - Coverage is no lower overall
- **Baselines:** Model L beats only the per-car straight line ({'bayes_line': False, 'fleet_slope': False, 'car_line': True}).
- **Years-to-80% coverage:** not evaluable. No labelled car's tests fall below 80%.
- **Secondary check** (every reading after the first, one step ahead; not used for selection):

| Method | Average error [95% CI] | Coverage [95% CI] | Width |
| --- | --- | --- | --- |
| Model L (Kalman filter) | 4.991 [2.762, 7.84] | 0.833 [0.579, 1.0] | 17.508 |
| Model L with the usage adjuster | 5.628 [3.461, 8.359] | 0.778 [0.467, 1.0] | 17.508 |
| Today's Bayesian line (in use) | 4.39 [2.856, 6.277] | 0.444 [0.2, 0.625] | 5.93 |
| Fleet-average slope | 4.657 [3.375, 6.266] | 0.833 [0.615, 1.0] | 14.353 |
| Per-car straight line | 6.626 [3.516, 10.47] | 0.833 [0.579, 1.0] | 23.056 |

**Outcome:**
- Model L is registered as a **challenger** and shown on the Technology page with these results ("Where remaining life stands", plus the L tab).
- The Bayesian forecast stays in use (rule 12). The vehicle page, buyer report, PDF, circularity planner and agent `life` node are unchanged.
- Registry: the in-use L entry now carries its first real held-out numbers. `L-kalman` (challenger) and `L-knee` (research) are new.
- **Finding:** the line in use held only 44% of the hidden tests inside its 80% range, so its ranges are too narrow on this data. This was not changed (see Decisions).

**7.4 Knee research track**
- `scripts/ml/research/knee_benchmark.py` checks licences first. BatteryLife and PBT are `not-cleared`, so nothing was downloaded or run.
- `docs/ml/reports/knee_research.json` records `not_run`, the reason and how to unblock it. The registry lists it as research.

### Tests

New tests:
- `test_model_l.py` (9):
  - the hand-computed Kalman case;
  - a noisy reading moving the estimate less than a clean one;
  - a replacement pack restarting the state;
  - ranges, routes and the note;
  - range ends beyond the horizon;
  - trained parameters matching the evaluation verdict;
  - tree-walker parity with LightGBM on a synthetic fixture;
  - the licence guard;
  - serving in a bare interpreter with numpy blocked.
- The static licence check now also covers `build_trajectories.py`.
- The registry and Technology page tests were updated, because L now has real numbers.

Results:
- **pytest (SQLite): 248 passed, 1 skipped** (row-level security, PostgreSQL only).
- **pytest (PostgreSQL 16.2): 249 passed.**
- **Playwright: 17 passed, 1 skipped** (OCR).
- ruff, typecheck, build and format:check pass.
- **Function size: 128.8 MB** of 400 MB (`scripts/check_function_size.py`).

### Decisions
- **Label rule mixes test directions.** It was fixed before any model was fitted: discharge first, recharge if the discharge is partial, with an 85-point window. Some cars switch between charge and discharge references, which adds label noise (iOn-1: 90.6, 86.0, 100.0). It was kept unchanged, because changing it after seeing values would be tuning. The learned noise (4.2 points) reflects it.
- **Health unit.** Health is "% of the best tested pack of that model in the dataset". The dataset gives no nameplate capacity, so none was invented.
- **Diagonal Q.** With a full 2×2 Q, the likelihood on 18 transitions was flat along an anti-correlated ridge and never settled. Q is diagonal (process noise on both states, as the plan asks).
- **Likelihood loss.** The loss is the Gaussian likelihood of each next reading, not OKF's default MSE, so the learned noise also sets calibrated ranges.
- **Custom training loop.** It uses OKF's parameters, because readings are irregularly spaced.
- **Leave-one-car-out.** With 9 cars, 5×3 grouped cross-validation would leave folds of 1 or 2 cars. Leave-one-out is the same idea at this size, and the turn file asks for held-out-by-vehicle.
- **Baseline anchor.** The in-use line is anchored at each car's first test, because the in-service dates are not in the data.
- **Narrow ranges left alone.** The line's undercoverage on fleet data (44%) is reported but not fixed. Changing its noise would be a model change the plan does not yet call for (rule 2), and 9 cars from 2014 are not the US cars it serves.
- **Fixed settings.** LightGBM parameters were fixed before the run: 4 leaves, 3 per leaf, 50 rounds, learning rate 0.1. "Fast charging" means above 11 kW.
- **OpenMP.** LightGBM and torch in one process crash on macOS (exit 139) unless OpenMP is single-threaded. The scripts set `OMP_NUM_THREADS=1`.

### What's left
- Model L ships only after it passes rule 9, gets within 5 points on years-to-80% coverage, and is validated on Tekion repeat service tests (TECH_PLAN "Ship when").
- The knee track is blocked on licences.
- The domain.py trend rule was already tightened in Turn 4 (build task 3).

### Needs the team
- **Range calibration.** Decide whether the in-use line's 80% range should widen, given 44% coverage on the RWTH cars. It would be a TECH_PLAN change, recorded under rule 2.
- **BatteryLife licences.** Confirm the terms of BatteryLife's 16 source datasets to unblock the knee track.
- **Other datasets.** To add labelled or prior data: an IEEE DataPort subscription, the Changan data statement, and the OSTI 1876633 terms.
- **Rebuilding locally.** The RWTH data lives only on this Mac. To rebuild elsewhere, download it by hand (`data/raw/field/README.md`), then run `fetch_field_data` to check it.
- **PostgreSQL rerun.** The bundled PostgreSQL ran from a scratch folder for this session and has been stopped. Rerun with `pip install pgserver` in a scratch venv, then `initdb` and `pg_ctl start`, as above.

## After Turn 7: narrow-range decision (15 Dec 2026)

**Decision (team): no model change.** Nine cars cannot support one (rule 9 and the small-group rule). What changed instead:
- **Counts and intervals.** `metrics.wilson()` computes 95% Wilson score intervals. `evaluate_model_l.py` now reports each method's count inside the 80% range with that interval. The rerun reproduced every earlier number exactly.
  - In use: **4 of 9 (18.9% to 73.3%)**.
  - Model L: **7 of 9 (45.3% to 93.7%)**. The fleet-average slope and the per-car line are also 7 of 9.
- **Where they appear.** The registry (in-use L and the Kalman challenger), the Technology page (L tab and "Where remaining life stands") and the README show these counts and intervals. The page shows "9 cars, 2014 to 2016 European fleet" next to them.
- **Watch item.** Added to TECH_PLAN's Model L section, the registry (`watch`, public) and the Technology page: the forecast's ranges may be too narrow on real repeat tests; re-check when the drift monitor has 200 real diagnostic tests; widening them needs a plan change.
- **Tests.** Two new backend tests (the Wilson closed form, and registry and plan consistency), plus browser assertions. pytest: 250 passed, 1 skipped.

## Turn 8: Model P, fair trade-in price (15 Dec 2026, branch `semifinal`, not pushed)

### What changed

**Data**
- **Deal columns.** The clean `deals` table gains `trade_odometer_km`, `trade_year`, `trade_make` and `trade_model`, with an additive migration (`schema.ADDED` / `_add_columns`) for existing databases. ACV, allowance, reconditioning, disposal and retail prices and dates were already there.
- **APC mapping.** It reads the trade-in vehicle's details.
- **CSV deal imports.** They now take deal type, trade VIN, trade ACV, allowance, reconditioning cost and trade odometer.
- **Sandbox generator.** It adds the trade-in vehicle and odometer. A check confirmed nothing else in the generated data changed.
- **`ml/trade_ins.py`.** Joins each trade-in to:
  - the nearest confirmed health reading within 90 days, or Model H's estimate (its range becomes an error sd);
  - the later wholesale or retail disposal.

  It reads only through `governance.training_rows` (pooled-training consent). Synthetic rows are flagged and never count.

**Model**
- **`ml/hedonic.py`**, pure Python:
  - weighted least squares by Householder QR, with HC1 intervals and a rank check;
  - logistic propensity (IRLS) and inverse-propensity weights;
  - regression calibration for errors-in-variables;
  - time split with a leakage guard, and rolling splits;
  - the 300/50 gate.
- **`ml/model_p.py`** (JSON serving):
  - value, value of one health point, and a 90% offer range from conformal log residuals;
  - when health is estimated, a wider range and an uncertainty discount;
  - no mileage discount for battery wear.
- **`scripts/ml/`:**
  - `export_trade_ins.py`;
  - `evaluate_model_p.py`: four health fits side by side (IPW measured, measured, naive mixed, EIV mixed), the rule baseline, the LightGBM challenger, rolling stability and the ship rules;
  - `train_model_p.py`: statsmodels WLS with HC1, plus the parity fixture;
  - one command for all of it: `run_model_p.sh` (`--synthetic` writes only to `data/ml/synthetic/`).
- **statsmodels** is added to `requirements-ml.txt`.
- **Real run (local database):** "Model P: 0 of 300 measured trade-ins". The report is `not_evaluated`, `model_p.json` is `insufficient_data` with no coefficients, and the rule stays in use. The registry adds a `P-hedonic` entry with that note.

**Wiring**
- `battery_pricing()` uses Model P only when its parameters are `in_use`, and always returns `price_model` (which applied, and why).
- The decision snapshot stores the parameters and that line, so `reproduce()` stays exact.
- The appraisal desk ("Why this recommendation?"), the agent's price tool and its explanation, and the AI appraisal step show which applied.
- The Tekion card on Sources shows the live progress (real measured trade-ins; synthetic ones listed as not counted) and the last run.
- The outbox payload already carries `rate`, which becomes `model_p` when it applies.

**Replacement cost table**
- Each per-model override now needs a source (`pack_cost_sources`, for example a dealer service quote). The API rejects an override without one.
- The appraisal basis shows the source. Older overrides say "source not recorded".

### Tests
- New: `test_model_p.py` (16):
  - coefficient recovery on a known effect;
  - QR least squares against the closed form, and the rank check;
  - the EIV correction moving the estimate toward the truth;
  - IPW weights summing to the measured count;
  - the time-split leakage guard;
  - threshold gating, with synthetic rows not counting;
  - JSON serving against statsmodels predictions on the fixture;
  - the offer range;
  - the join cases;
  - sandbox deals end to end through the platform;
  - the column migration;
  - the CSV trade-in columns;
  - pricing gating;
  - the desk line and the Tekion card;
  - shipped parameters against the report;
  - refusing synthetic reports.
- The licence check now allows `agreement` data only for scripts that declare `CONSENT_GATED`, and checks that the loader reads through governance.
- Replacement-cost sources are tested.
- One new browser test covers the desk line and the P tab, and the Sources test now covers the Model P card.
- **pytest (SQLite): 267 passed, 1 skipped. Playwright: 18 passed, 1 skipped (OCR).** ruff, typecheck, build and format:check pass. **Function size: 128.8 MB** of 400 MB.

### Decisions
- **Primary fit.** The primary fit is measured trade-ins weighted by inverse propensity. Mixed fits with estimated health (naive and corrected) are reported beside it but are not the shipped model, because Model H's estimate is a function of age and mileage and carries little independent health signal.
- **EIV correction.** It uses classical regression calibration with Model H's range as the error variance, as the plan asks. That is conservative where the error is closer to Berkson.
- **Stability rule.** Fixed before any data: same sign in every rolling split, and a coefficient of variation below 0.5. "Beats the rule" means the paired bootstrap interval of the error improvement excludes zero, matching rule 9.
- **Region.** Region is the dealer, because no dealer region field exists yet.
- **Calendar.** Calendar month is a seasonal dummy plus a linear time trend, so held-out months that are unseen in training still predict.
- **Solver.** The first pure-Python solver (normal equations) disagreed with statsmodels and missed a rank deficiency on a synthetic check. It was replaced with Householder QR, which now matches statsmodels to about 1e-14. The collinearity it exposed (per-model health slopes for every model plus a pooled slope) is fixed in `spec_for`.
- **LightGBM.** Parameters were fixed before any data. It is kept only if it beats OLS with an interval excluding zero.
- **One commit.** The Turn 8 code is one commit: the data layer, pricing, desk and API changes share files (`main.py`, `pricing.py`) and tests.
- **README fix.** The README said the market calibration switches at 30 deals; the code has required 300 since Turn 4. Fixed.

### Needs the team
- **Pilot policy.** Measure every EV trade-in at pilot dealers (TECH_PLAN Model P selection bias). Then sign the dealer data agreement and record the pooled-training consent, so trade-ins count.
- **Real replacement costs.** Enter per-model replacement costs with real sources, such as dealer service quotes.

## Before Turn 9: local model (Ollama) check on EV-2508 (15 Dec 2026)

**Real-model run: not done; Ollama is not on this machine.**
- There is no `ollama` binary, no Ollama.app and no `~/.ollama`.
- Nothing is listening on port 11434, and the repo has no `.env`.
- So the number-match check has still not been tried on a real draft.
- To run it:
  1. Install Ollama and run `ollama pull qwen3-vl:2b-instruct`.
  2. Put `AI_BASE_URL=http://127.0.0.1:11434/v1` and `AI_CHAT_MODEL=qwen3-vl:2b-instruct` in `.env`. Both are needed: `AI_CHAT_MODEL` alone selects nothing.
  3. Run `./scripts/start.sh`, reset the demo, and start an AI appraisal on EV-2508 (sf-08).
- The explain step in the trace shows `source` (`llm` or `template`) and any `fallback_reason`.

**Fallback check: run for real, and it found a bug.** The run was the real agent on EV-2508 (sf-08) through the API, with `AI_CHAT_MODEL=qwen3-vl:2b-instruct` and `AI_TIMEOUT_SECONDS=3`, against local stand-in endpoints.
- **Missing endpoint (closed port):** template, "LLM call failed: OpenAIConnectionError".
- **Slow endpoint (accepts, never answers):** template, "OpenAITimeoutError". But it took **10.4 s**: the LangChain clients retry twice by default, so the endpoint got 3 requests and the wait was 3 × the timeout.
- **Fix:** `max_retries=0` on both agent clients (`explain.chat_model`, also used by the RO extractor).
- **Rerun:**
  - The slow endpoint falls back in 3.1 s after 1 request.
  - The missing endpoint falls back in 0.07 s, or 1.2 s on the first call, including app warm-up.
- **Fast stand-in** that quotes only tool numbers ("$16,435 to $16,813, a 90% range"): accepted, `source: llm`. This is a stand-in server, not qwen, so it says nothing about qwen's drafts.
- **New test** `test_a_slow_or_missing_local_model_falls_back_within_the_timeout`: a silent server and a closed port with a 1 s timeout. It checks the template is used, the call finishes in under 1.9 s, and the server gets one request.
- `.env.example` and DEPLOY.md now say the agent makes one attempt.

**Decision:** no retries. A retry inside the timeout budget would mean shortening each attempt, and the template is always available.

**Needs the team:** install Ollama on the demo laptop (steps above) and do the real run before the presentation.

## Turn 9: Model H challengers and per-group reading correction (15 Dec 2026, branch `semifinal`, not pushed)

**Outcome: all six challengers lost rule 9.** Model H (linear) and its reading correction stay in use. The forecast prior, the agent and drift monitoring are unchanged. Every number below comes from the real runs in `docs/ml/reports/`, scored on the 549-car development test and in 5×3 grouped cross-validation (CV).

| Challenger (report) | CV error (in use) | CV width (in use) | CV coverage (in use) | Failed rule 9 because |
| --- | --- | --- | --- | --- |
| Quantile LightGBM (`h_lgbm`) | 2.05 (2.17) | 6.79 (7.10) | 80.8% (81.2%) | coverage lower overall and at 0–5 and 7+ |
| Quantile LightGBM + reading (`h_lgbm_reading`) | 1.30 (1.59) | 4.24 (4.87) | 80.2% (80.4%) | coverage lower overall and at 0–5 |
| Hierarchical Bayesian (`h_bayes`) | 2.13 (2.17) | 8.47 (7.10) | 87.0% | under 5% better; range wider |
| Hierarchical Bayesian + reading (`h_bayes_reading`) | 1.53 (1.59) | 5.95 (4.87) | 90.0% | under 5% better; range wider; 7+ lower |
| Reading correction per pack band (`reading_by_band`) | 1.51 (1.59) | 4.77 | 80.6% (80.4%) | coverage lower at 3–4 and 4–5 |
| Reading correction per age group (`reading_by_age`) | 1.46 (1.59) | 4.49 | 80.1% (80.4%) | coverage lower overall and at 3–5 |

### What changed
- **Quantile LightGBM** (`scripts/ml/train_h_lgbm.py`):
  - Quantiles 10/50/90. Monotonic: down in age and odometer, up in the BMS reading.
  - LightGBM refuses monotonic constraints with its built-in quantile objective, so the pinball loss is a custom objective starting from the training quantile (`base`).
  - Conformal margin per age group.
  - Trees export to JSON and are served by Model L's pure-Python walker (`ml/h_challengers.py`).
- **Hierarchical Bayesian** (`scripts/ml/train_h_bayes.py`, PyMC 6.5.0):
  - Fleet → powertrain (BEV, PHEV) → pack band, with noise per age group.
  - The file's 429 PHEV cars are used for training only.
  - Posterior summaries go to JSON for serving.
  - Small groups are reported in `h_bayes.json` → `small_groups`. For example, the 10-car PHEV 20+ kWh band has a posterior intercept sd of 1.22 points, against about 0.8 for the BEV bands.
  - The dev fit had r-hat 1.007 and 9 divergent draws of 2,000.
- **Reading correction per group** (`scripts/ml/train_h_reading.py`):
  - Bias and noise of the BMS reading per pack band or per age group, pooled below 100 cars.
  - Same objective as OKF, using Model L's Kalman update. The pooled fit reproduces −0.7 and 2.6 exactly.
- **Harness:**
  - All candidates are registered in the Turn 4 harness, with rule 9 applied automatically.
  - Passing needs both the development test and CV.
  - A winner would be exported to `apps/api/app/data/h_*.json`; a loser has no serving file.
  - `h_summary.py` writes the outcome and the gap analysis to `h_challengers.json`.
  - The registry gains 6 entries with plain-English failure reasons.
  - The Technology page lists the challengers.
- **Tekion service tests** (`ml/service_tests.py`, `export_service_tests.py`):
  - The first confirmed diagnostic test per car, read only with pooled consent.
  - Training export drops synthetic rows and anything reserved for the locked test. No VIN or dealer ID is written.
  - Today: 0 rows.
- **Locked US test** (`scripts/ml/locked_test.py`, `apps/api/app/data/locked_test.json`):
  - The first 200 consented real US tests, stored as hashed car IDs plus a SHA-256.
  - Frozen at 200.
  - `--release X` opens it once per release, only when full and untampered. The opening is recorded before scoring.
  - Today: 0 of 200, and opening is refused.
- **US validation line:** "US validation: N of 200 tests" appears on the Sources model-health card (`/api/ml/drift`) and the Technology page (public registry, counts only). The European development-test label stays.
- **Data, scripts and requirements:**
  - Registration year is derived as test date minus age. It matches the original file's `rok_registrace` for 2,627 of 2,742 cars; the rest come out one year earlier.
  - One command runs everything: `scripts/ml/run_h_challengers.sh`.
  - `pymc`, `pytensor` and `arviz` are pinned in `requirements-ml.txt`.

### Coverage gap (0–4 years, with a reading): not closed
- **Development test:**
  - 0–3 years: 44 of 62 inside (95% Wilson 58.7% to 80.8%, includes 80%).
  - 3–4 years: 97 of 133 (64.8% to 79.8%, just misses 80%).
- **In CV over all 2,742 cars**, the model in use covers 0–3 at 79.9% and 3–4 at 81.0%. So the 71–73% mostly belongs to the one 549-car split.
- **The BMS reading is most reliable on young cars:** sd against the independent test is 1.5 points at 0–3 years, rising to 4.2 at 7+, with near-zero bias under 3 years.
- **Per age group:** correcting per age group did not lift 0–3 on the development test.
- **What settles it:** the locked US test.

### Tests
- **New:** `test_h_challengers.py` (12):
  - tree-walker parity against LightGBM;
  - monotonicity;
  - crossed quantiles;
  - Bayesian JSON serving against PyMC means and predictive sd;
  - unseen band fallback;
  - group fusion against the incumbent;
  - only rule-9 winners served;
  - consent, US and synthetic filtering with reservation;
  - locked-test fill and freeze;
  - one opening per release, plus tamper checks;
  - opening recorded before scoring;
  - the US validation endpoint.
- **Browser:** the Sources and Technology checks cover US validation and "lost rule 9".
- **Results:**
  - pytest (SQLite): 280 passed, 1 skipped.
  - Playwright: 18 passed, 1 skipped (OCR).
  - ruff, typecheck, build and format:check pass.
  - Function size: 129.1 MB of 400 MB.

### Decisions
- **Passing rule 9** means passing on both the development test and CV. This was fixed before any run.
- **Hierarchy groups** are powertrain and pack band, because the data has no make or model. The turn allows this; the report says so.
- **Ranges per challenger:**
  - LightGBM uses the harness's conformal step instead of MAPIE (no new dependency).
  - The Bayesian model uses its own posterior range, with no conformal step, so its small-group ranges are the model's own. It over-covers (87%).
- **Sampler:** `target_accept` was raised from 0.9 to 0.95 after the first fit showed 46 divergences. That's a sampler setting, not a model choice.
- **OKF:** the OKF package can't express a one-step update with a bias term and a per-car prior variance, so its objective is minimised by the incumbent's exact grid.
- **"US" dealer** means a US time zone, because the platform stores no country.
- **Reserved US tests:** while the locked set fills, every US test that could join it is kept out of training.
- **The README's 0–4 year gap** wording now cites CV coverage. The "71–73%" figure stays, labelled as the development split.

### Needs the team
- **Dealer country:** record each dealer's country at onboarding, to replace the time-zone stand-in.
- **US tests:** get pilot dealers capturing diagnostic tests on every EV, so the locked US test fills (200 cars). Then run `python -m scripts.ml.locked_test --release <version>` once.
- **Rerun:** run `./scripts/ml/run_h_challengers.sh` again when Tekion VIN-linked tests add make and model. That is the information the plan says can beat the linear model.

## After Turn 9: real local-model run on EV-2508 (15 Dec 2026)

Ollama 0.40.22 is now installed with `qwen3-vl:2b-instruct`. `.env` (gitignored) sets `AI_BASE_URL=http://127.0.0.1:11434/v1`, `AI_CHAT_MODEL=qwen3-vl:2b-instruct` and `AI_TIMEOUT_SECONDS=25`, with no Anthropic key. The run was one agent appraisal on EV-2508 (sf-08) through the API, on a disposable copy of the demo database.

**First run: the number-match check accepted the draft. That acceptance was wrong.**
- **Run:** 11.4 s; the run paused at `awaiting_approval` with a draft offer of $16,624 (range $16,435 to $16,813). `source: llm`, no fallback.
- **The draft:**
  > The vehicle is a 2021 Chevrolet Bolt EV Premier with 47,600 miles and original pack. It is within the model's training range, so the fleet prior is used. Remaining life comes from the forecast because Model L is not shipped yet. The price comes from Model P since the "applied" is "model_p". The offer is $16,624, based on the forecast pricing rule. The manager approves the offer.
- **Every number matched a tool output, but three statements were false:**
  - Model P did not set the price; the dealer pricing rule did.
  - "Inside the training range, so the fleet prior is used" contradicts itself.
  - Internal field names leak into the text.

**Fix: a claim check after the number check** (`explain.contradictions`). A draft falls back to the template if it:
- says Model P priced the car when the rule did, or the reverse;
- says the fleet prior is used for a car inside the training range;
- quotes internal field names (`model_p`, `"applied"`, `price_model`, ...).

The template is asserted never to trip the check, the same guard as for numbers.

**Second run, same model and settings (temperature 0):**
- qwen produced the identical draft.
- It was rejected in 6.2 s with "LLM draft contradicted the tool outputs: it quotes internal field names; it says Model P set the price, but the pricing rule did; it says the fleet prior is used, but the car is inside the model's training range".
- The manager sees the template, which says "The price comes from the dealer pricing rule because Model P is not shipped yet."
- The run stays at `awaiting_approval` with the same $16,624 draft offer. The offer never depended on the LLM.

**Tests** (in `test_agent.py`):
- `test_a_draft_with_matching_numbers_but_false_claims_falls_back`, using the real draft verbatim.
- `test_claim_check_follows_the_tool_outputs`.
- A test isolation fix: the dealer-scoping test signed in through `/api/session`, which set a second session cookie. That broke the next test to start a run, so it now clears cookies first.
- **Results:** pytest 282 passed, 1 skipped. Playwright 18 passed, 1 skipped. ruff, typecheck, build and format:check pass.

**Decisions:**
- The claim check covers only the statements the prompt requires (price source, prior, Model L). Free-form wording is not judged.
- A 2B model at temperature 0 repeats itself, so on this car the explanation will be the template. A larger local text model (for example `qwen3:4b`, which `.env.example` already suggests) may pass. That is untested here.

**Needs the team:** optionally pull a larger text model for the chat and agent, and repeat this run before the presentation. The outcome shows in the run's explain step.

## After Turn 9: real-LLM check with qwen3:4b on EV-2508 (15 Dec 2026)

`.env`: `AI_CHAT_MODEL=qwen3:4b`, vision stays on `qwen3-vl:2b-instruct`, `AI_TIMEOUT_SECONDS=25`. Each run was one agent appraisal on EV-2508 (sf-08) through the API, on a throwaway copy of the demo database.

**Thinking.**
- Ollama's `qwen3:4b` is Qwen3-4B-Thinking-2507 (`/api/show`: finetune "Thinking", version 2507), so thinking cannot be turned off:
  - `/no_think` in the prompt still produced 240 reasoning tokens;
  - `think: false` is ignored on the OpenAI-compatible endpoint;
  - `reasoning_effort: "none"` only moves the reasoning into the answer text.
- Ollama returns the reasoning in a separate `reasoning` field, which the client does not put in the answer.
- **New:** `explain.strip_reasoning` removes inline `<think>...</think>` (and anything after an unclosed `<think>`) before both checks, for servers that inline it. Tested.

**Real run with the real settings: timed out, template kept.**
- 26.6 s in total; "LLM call failed: OpenAITimeoutError" at the 25 s timeout. No draft came back.
- The manager sees the template ("The price comes from the dealer pricing rule because Model P is not shipped yet").
- Offer $16,624, range $16,435 to $16,813, `awaiting_approval`.

**Diagnostic only (not the app's settings): the same path with a 300 s timeout and 3,000 tokens.**
- 245.0 s; 2,076 output tokens, almost all reasoning; finish "stop"; no `<think>` tags in the answer.
- Draft:
  > 2021 Chevrolet Bolt EV Premier (47600 miles) health range 78-84%. Remaining life forecast (Model L not shipped). Price from dealer rule: $16624. Offer amount $16624. Manager approves the offer.
- **Both checks accepted it.** Every number matches a tool output and no claim contradicts them.
- One weakness neither check catches: it calls the $16,624 midpoint "Price from dealer rule", where the rule gives a range.

**Result:** neither check was weakened, and the timeout was not raised. On this machine qwen3:4b cannot answer inside 25 s, so the template stays.

**Needs the team:** for an AI-written explanation in the demo, try a non-thinking model such as `qwen3:4b-instruct-2507` (not tested here; pulling it is the team's call). Then repeat this check.

**Turn 9 wording, brought up to date with its results.**
- The Technology page called Model H "quantile health model, with a hierarchical Bayesian challenger". It now reads "linear health model; quantile LightGBM and hierarchical Bayesian challengers".
- Build task 12 was "planned". It now says "waits", with "Turn 9: six challengers ran and lost the selection rule; the locked US test is built and waits for 200 Tekion tests".
- TECH_PLAN's serving table no longer says LightGBM can't be exported to JSON.

Checks: pytest 283 passed, 1 skipped; Playwright 18 passed, 1 skipped; ruff, typecheck, build and format:check pass.

## Turn 10: scale profile, security, observability and release (15 Dec 2026, branch `semifinal`, not pushed)

**Outcome:** the pilot stays the default (one database, one API, one worker). Every scale
tool is a configuration change that ran locally against real containers. Security scans
are recorded with the high findings fixed. The app has metrics, JSON logs, alert rules
and a staff access log. `PLAN_COMPLETION.md` lists every TECH_PLAN item with status,
evidence and the real metric. `origin/main` had no commits that `semifinal` lacks, so
there was nothing to merge.

### What changed
- **10.1 Scale profile** (`docker-compose.scale.yml`, `docs/scale.md`, `requirements-scale.txt`):
  - **Queue:** `platform/queue.py` uses Postgres by default and Kafka or Redpanda with
    `QUEUE_BACKEND=kafka`. The raw events table stays the source of truth, and the
    5-minute full drain catches a lost signal.
  - **Lakehouse:** `scripts/platform/lakehouse_export.py` writes the Iceberg table
    `voltvault.raw_events` (SQL catalog in Postgres, files on S3-compatible storage).
  - **dbt** (`dbt/`): 9 models, with tests that mirror the mapping tests.
    `scripts/scale/dbt_parity.py` compares dbt with the Python worker.
  - **Jobs:** one list in `scripts/jobs.py`, run by cron (`crontab()`) or by Airflow DAGs
    generated from that same list.
  - **MLflow:** `scripts/ml/mlflow_sync.py` pushes the registry and checks it back.
    `model_registry.json` stays the serving source.
  - **ONNX:** `scripts/scale/export_onnx.py`. The model service in `apps/model_service/`
    has the same band API and a bearer token.
  - **Drift report:** `scripts/ml/drift_report.py` (Evidently).
- **10.2 Security:**
  - **Upgrades:** FastAPI 0.115 to 0.168.1, Starlette to 1.10.0, python-multipart 0.0.31,
    pillow 13.0.0.
  - **Fixes:** bandit high B324, B310, and a defensive check on the lock wait.
  - **Staff access log:** an `access_log` row for every staff read of VIN-level data,
    written in the request's own transaction.
  - **Webhooks:** rejections are logged.
  - **Docs:** `docs/security/` (README, secrets and rotation, pen-test scope, SOC 2
    readiness, raw scan output). `scripts/security/run_scans.sh`, with `FUZZ=1` and
    `ZAP=1` stages.
- **10.3 Observability:**
  - **Logs:** JSON lines with an `X-Request-ID` on every request.
  - **Metrics:** `/api/metrics` in Prometheus format behind `METRICS_TOKEN` (404 without
    it). It covers the request histogram, model H, L and P timings, agent runs and
    platform gauges.
  - **Alerts:** `deploy/monitoring/alerts.yml` (each threshold cites its source), with
    runbook sections.
  - **Load test:** `scripts/perf/appraisal_load.py`.
- **10.4:** `docs/semifinal/PLAN_COMPLETION.md`.
- **10.5 Release docs:**
  - **Technology page:** a "Scale profile and production checks" list.
  - **Demo script:** every figure re-read on the 17 Dec clock.
  - **README:** a Turn 10 section.
  - **Jury answers:** on scale and security.
  - **Counts:** updated everywhere.
  - **Handover:** `docs/semifinal/PR_DESCRIPTION.md`.

### Results (real runs)

**Queue and dbt**

| Check | Result |
| --- | --- |
| Queue, Redpanda | Tests on Postgres and Redpanda: 6 passed |
| dbt parity | `QUEUE_BACKEND=kafka`, 132 synthetic sandbox events. Identical on all 5 tables: vehicles 28, service_visits 84, battery_readings 46, deals 20, odometer_events 112 |
| dbt build | 9 models, 28 tests passed |

**Iceberg and Trino**

| Check | Result |
| --- | --- |
| Iceberg export | 132 rows in 2 partitions. A rerun kept 132 rows and 132 distinct IDs (6 snapshots) |
| Trino 479 | Read the same table through the JDBC catalog: parity-a 66, parity-b 66, no duplicate event IDs, 6 snapshots |

**Models and jobs**

| Check | Result |
| --- | --- |
| MLflow 3.6 | 15 registered models pushed. `pull --check` found 0 differences. One training run logged 20 metrics |
| Airflow 3.1.5 | All 10 DAGs loaded, no import errors |
| ONNX model service | Within 0.01 points of in-process Model H on 546 of 549 held-out cars. 3 differ, worst 0.374 (float32 inputs). p50 3.5 ms, p95 4.5 ms. No token gives 401 |
| Evidently | 0 real tests in the demo store, so "Not yet evaluated". Synthetic pipeline test (106 rows) labelled not performance |

**Load test**

`appraisal_load.py`, 400 requests, 8 concurrent, 38 vehicles, 0 errors in every run.

| Setup | p50 | p95 | p99 |
| --- | --- | --- | --- |
| PostgreSQL 16.2, current code (access log included; 407 access rows written) | 68.4 ms | 88.2 ms | 201.2 ms |
| Earlier code: SQLite | — | 191.7 ms | — |
| Earlier code: PostgreSQL in Docker | — | 192.3 ms | — |

The current-code PostgreSQL run is the figure the app and README quote.

**Security**

| Scan | Result |
| --- | --- |
| pip-audit | First run: 3 advisories. After the upgrades: none |
| npm audit | 0 |
| bandit | 0 high after the fix |
| semgrep | 29 findings, all reviewed |
| schemathesis | 55 of 62 operations, 2,291 requests. No crash, no auth bypass |
| OWASP ZAP 2.17.1 baseline, production build | 0 failures, 0 high, 60 passed. 2 medium and 4 low, all missing security headers (see Decisions) |

### Tests
- **New (35):**
  - `test_scale_queue.py` (6)
  - `test_model_service.py` (5)
  - `test_scale_profile.py` (9)
  - `test_access_log.py` (9)
  - `test_observability.py` (6)
- **Changed:**
  - `test_reliability.py`: clears cookies before setting an expired one (Starlette 1.x
    TestClient).
  - `tests/plan.spec.ts`: checks the new Technology page list.
- **Final verification after the dependency upgrade:**

| Check | Result |
| --- | --- |
| pytest, SQLite | 316 passed, 3 skipped: row-level security (PostgreSQL only), ONNX parity and Redpanda (scale environment only) |
| pytest, PostgreSQL 16.2 | 317 passed, 2 skipped (ONNX, Redpanda; both passed in the scale environment) |
| Playwright, Chromium | 18 passed, 1 skipped (OCR) |
| Playwright, WebKit mobile | 1 passed |
| axe | 0 violations on 7 views |
| App on PostgreSQL via `./scripts/start.sh` | `/api/health` showed `"database": "postgresql"` and `"persistent": true` |
| `smoke_deploy.py --write --reset` | 13 passed, 0 failed |
| Demo script click-through in Playwright on the 17 Dec clock | Every figure in `docs/demo-script.md` was shown, plus VIN match, charge screen rejected, health OCR 84, appraisal saved, Send to Tekion, public report with no prices, a masked VIN and a PDF |
| ruff, typecheck, build, format check | Pass |
| Function size | 136.6 MB of 400 MB (was 129.1 MB after Turn 9; the upgrades added about 7.5 MB) |
| TECH_PLAN rule 13, `facts.ts`, README | 316 + 18 = 334 |

### Decisions
- **Demo clock:** the demo script now uses 17 Dec 2026. That is what production runs
  (`ASSESSMENT_DATE=2026-12-17` in DEPLOY.md) and what the local `.env` uses. The old
  figures were from a 16 Nov clock and no longer matched the screen. The seed dates move
  with the clock, but the sample health photo stays dated 16 Nov, so the reading span is
  389 days. EV-2505 now drops to the bottom of "Test these next" (+5 pts) rather than
  leaving the queue. No model or rule changed.
- **MinIO image:** the upstream `minio/minio` images are no longer pullable, so the
  compose file uses Chainguard's MinIO build pinned by digest. Buckets are created with
  pyarrow (`scripts/scale/buckets.py`).
- **ONNX precision:** the model service takes float32, the only input onnxmltools 1.17
  emits for LightGBM. The parity test allows at most 1% of rows to differ by more than
  0.01 points. The in-process JSON model stays the serving default.
- **Model service limit:** the `bms` input limit is 120, because training data reaches
  103.3.
- **Evidently** needs pandas below 3, so it is pinned to 2.3.3 in `requirements-scale.txt`.
  Nothing in `api/requirements.txt` changed for it.
- **Access log:** written inside the request's own database transaction, only when the
  route returns normally. A separate connection deadlocked on SQLite (5.3 s per view)
  during development; that was caught by the browser suite and fixed before commit.
- **Security headers:** not changed before the demo. A Content-Security-Policy must allow
  in-browser OCR, model downloads and the camera, and it can only be checked on a Vercel
  deployment. The proposed headers are in `docs/security/README.md`.
- **ZAP target:** ZAP scanned `vite preview` of the production build. A Host-header
  rewrite was needed because Vite only answers `localhost`. The dev-server run is not
  recorded because its extra findings were dev-only.
- **Load test figure:** re-measured after the access-log change. The app and README quote
  the current code on PostgreSQL.
- **`apps/api/requirements.lock`** had not been updated since Turn 4. It lacked the agent
  and platform packages (langgraph, langchain, psycopg, tzdata) and still pinned the
  vulnerable versions, so the README's fresh setup could not run the app. It is now the
  full dependency set of `api/requirements.txt` plus pytest, pinned to the tested
  versions. A clean install from `requirements-dev.txt` passed `pip check`, gave 316
  passed and 3 skipped on SQLite, and 317 passed and 2 skipped on PostgreSQL.
- **Local demo clock:** the code default stays 16 Nov, because the browser tests use it.
  The checklist, demo script and README say to set `ASSESSMENT_DATE=2026-12-17` in `.env`
  for a local demo and to load `.env` before a local reset.

### Needs the team
- **Vamika:**
  - Add `sneharc16` as a collaborator; then Sneha pushes `semifinal`.
  - Open the PR with `docs/semifinal/PR_DESCRIPTION.md`, follow its Vercel steps
    (`pip install -r api/requirements.txt` is fresh: FastAPI and Starlette changed), and
    reset production.
- **Security headers:** after the demo, add the proposed `vercel.json` headers on a
  preview first, starting with the CSP in report-only mode.
- **External pen test:** `docs/security/pen-test-scope.md`. SOC 2 is readiness only
  (`soc2-readiness.md`); no audit has been done.
- **Tekion APC:** partner application and agreement (build task 7). Shadow mode needs a
  pilot dealer (task 10).
- **Metrics:** optional `METRICS_TOKEN` in Vercel, plus a Prometheus scraper or Grafana
  Cloud to load `deploy/monitoring/alerts.yml`.
- **Scale profile hosting:** only when a trigger in `docs/scale.md` is hit.

## 16 Dec 2026: Technology page rework

- **Layout:** each tab now holds everything about its model: the question it answers,
  a visual, what goes in, test results and the plan. No model or figure changed.
- **Visuals:** `apps/web/src/TechVisual.tsx`, one per tab. The example life curve is
  labelled as an example, not a real car.
- **Public page:** shares the landing page's bar, hero style and footer. Signed-in staff
  see it inside the dashboard with the sidebar.
- **Wording:** two model registry notes are in plainer English; no numbers changed.
- **Tests:** 315 backend tests passed, 4 skipped (ONNX, PostgreSQL row-level security,
  Redpanda, and the Zenodo check because its raw file was not downloaded). 20 browser
  tests passed, including OCR. ruff, typecheck, build and format check passed.

## 16 Dec 2026: README for the judges and the "How?" popover fix

- **README:** rewritten around the brief: the problem, the dealership flow, one worked
  example, test results, Tekion status and limits. The long detail moved to
  `docs/models.md` and `docs/development.md`. New screenshots are in `docs/images/`.
- **Fix:** the "How?" popover was cut off on the Circularity strip, the dashboard's AI
  panel and the vehicle health card. `tests/semifinal.spec.ts` now opens every "How?" on
  four staff pages and checks that nothing clips it.
- **Tests:** 315 backend tests passed, 4 skipped; 20 browser tests passed. ruff,
  typecheck, build and format check passed.

## 17 Dec 2026: data plan step 1, correct data and safety net

No model, threshold or price changed.

- **A BMS value can no longer become a label** (TECH_PLAN rule 1). Tekion tool reports were
  called a BMS estimate in the app but used as true health in training rows, drift
  monitoring, the US test count and "measured" trade-ins. One definition now decides it for
  all four: `apps/api/app/measurement.py`.
- **Readings say how they were made and on which pack.** `battery_readings` has `method` and
  `pack`; `service_visits` has `pack_replaced`. Existing tool reports become `bms_estimate`.
- **Replaced packs.** A repair order that says the pack was replaced starts a new pack in the
  app, in whatever order the events arrive. Tests on the new pack are left out of training.
- **One car, one key** (rule 2). The same car at two dealers is now one car. The key is an
  HMAC of the VIN with `CAR_KEY_SECRET`; the export and the locked test refuse real cars
  without it.
- **Nothing from after the day** (rule 1). Mileage and trade-in health can no longer come
  from a later date. A trade-in with no mileage in the 90 days before it is skipped with the
  reason.
- **Row checks:** Pydantic contracts for the clean tables. A bad row goes to the dealer's
  error list.
- **Alembic:** a baseline and this change, tested for upgrade, downgrade, kept rows, and an
  exact match with what the app builds at start-up.
- **CI:** `.github/workflows/ci.yml` runs the backend on SQLite and PostgreSQL 16, the
  migrations, the web checks and the browser tests. All of it passed on GitHub on
  17 Dec 2026, after two fixes: the Postgres image comes from a mirror, and the Tekion sync
  test now waits for the page. Photo OCR is skipped there (19 browser tests passed).
- **Bug found:** `scripts/train_health_model.py` crashed, because a variable reused the name
  of the model's coefficients. So the model in use could not be rebuilt. Fixed; the rebuilt
  file equals `health_model.json` exactly, and a test now checks that.
- **Tests:** 344 backend tests passed on SQLite, 4 skipped (PostgreSQL row-level security,
  ONNX, Redpanda, and the Zenodo check without its raw file). 20 browser tests passed. ruff,
  typecheck, build and format check passed.
- **On PostgreSQL 16.15:** 345 passed, 3 skipped (ONNX, Redpanda, Zenodo), including
  row-level security. `alembic upgrade head`, `downgrade base` and `upgrade head` passed.
- **dbt parity on PostgreSQL:** `dbt build` passed (41 of 41) and its five clean tables are
  identical to the Python worker's. The check now adds synthetic pack replacements, so
  readings before, on and after one are compared.

### Decisions
- **Tool reports are BMS estimates** until Tekion says how its tools work. This is the
  safer reading: a real test is left out rather than a BMS value let in.
- **Unknown is not a label.** In the app, "Independent test" with the method left on "BMS
  capacity estimate" counts as a BMS estimate.
- **Pack replacement wording:** the operation's whole description must say the high-voltage,
  traction, drive or EV battery was replaced. A module, a 12 V battery or a recommendation
  does not count. On the day of the replacement the pack is unknown.
- **90 days** is the oldest mileage used, the same window as a trade-in's battery test.
- **Trade-ins with only a BMS reading** use Model H's estimate without that reading for now.
- **Rule 9 replacement** is in TECH_PLAN as a proposal. The scripts still use the old rule.

### Needs the team
- **Sneha and Vamika:** agree or change the proposed rule 9 before step 3.
- **Either:** ask the Zenodo authors whether the labels are Aviloo PREMIUM or FLASH tests.
  The record does not say, and FLASH is rated at about 3% either way against PREMIUM.
- **Before step 2:** done on 17 Dec 2026. Neon project `voltvault-ml` and a private Backblaze B2 bucket
  (Backblaze replaced Cloudflare R2, which bills past its free limit).
- **Tekion:** does a diagnostic report carry the test method, and how does a repair order
  record a pack replacement?

## 17 Dec 2026: data plan steps 2 to 6 and 10 (Vamika's part)

Details, decisions and requests for Sneha are in [PROGRESS_MODELS.md](PROGRESS_MODELS.md).

- **Built:** the training database and file store, the new health and life models, the price rule
  with replacement risk, `POST /api/predict`, the agent on those outputs, and the car adverts.
- **In the app today:** the price rule, the chances by year, the prediction API and the agent.
  The new health and life models and the car value model are tested but off, because each fails
  the selection rule in force (rule 9).
- **Final review:** every demo car through the prediction API, the car and Technology pages by
  eye, and a read of all changed app code. Fixed: two tested models were missing from the
  Technology page, and the "ask for a measured test" message did not fit a car whose timeline
  shows an independent test recorded as a BMS estimate.
- **Tests:** 426 backend tests passed on SQLite, 11 skipped; 20 browser tests passed; ruff,
  typecheck, build and format check passed. 67 training tests passed on a throwaway Neon database.
- **Left:** steps 7, 8, 9, 11 and 12 (Sneha).

### Needs the team
- Agree or reject the new rule 9. It decides whether the new health model can be switched on.
- A written quote for a replacement pack, per model.
- Legal advice on the car adverts before any commercial use.
- A separate database for Vercel previews before anyone opens a preview link.
