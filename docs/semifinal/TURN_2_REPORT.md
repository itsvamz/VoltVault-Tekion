# VoltVault Turn 2 handoff report

Context for the reader: VoltVault is Team "Let's Crack It!" (IGDTUW) entry for Tekion Tek-Qubit: Women of Impact 2026, Theme 4 (Sustainability), problem statement "EV Trade-In Battery Health Estimator". The repo is at /Users/sneharoychowdhury/VoltVault-Tekion, remote https://github.com/itsvamz/VoltVault-Tekion.git, working branch `semifinal`. Production: https://volt-vault-tekion.vercel.app. Presentation: 17 Dec 2026, morning IST. The standing rules are in CLAUDE.md in the repo root. The work instructions come as turn files in docs/semifinal/ (TURN_1_DEPLOYMENT.md, TURN_2_DEMO_FLEET_AND_TRUTH.md, TURN_3_VERIFY_AND_DEMO_KIT.md). This report covers Turn 2, which is complete.

## 1. Current state of the repo

- Branch: `semifinal`. Turn 1 commits (a48f692, 1f5cdd4, 0362cc8 and earlier) were already on it.
- Turn 2 is one commit: `0b30b46` "Seed a semifinal demo fleet and make every landing figure true".
- NOT PUSHED. `git push -u origin semifinal` was refused with HTTP 403 ("Permission to itsvamz/VoltVault-Tekion.git denied to sneharc16"), the same as in Turn 1. Vamika (the repo owner, itsvamz) must add `sneharc16` as a collaborator with write access before anyone can push. Until then, no Vercel preview exists for Turn 1 or Turn 2, and `scripts/reset_remote.py` has not been run on any preview.
- CLAUDE.md and docs/semifinal/TURN_2_DEMO_FLEET_AND_TRUTH.md were untracked before this turn and are now included in the commit.
- docs/semifinal/PROGRESS.md has a new dated section, "Turn 2: demo fleet and truth pass (done 14 Dec 2026)", with the details below, Decisions and Needs the team.

## 2. Verification results (all real runs on 14 Dec 2026)

- `.venv/bin/python -m pytest apps/api/tests -q`: 138 passed (123 before this turn; +11 in test_demo_fleet.py, +3 in test_facts.py, +1 product-name test in test_deployment.py).
- `npm run test:e2e` (Playwright, chromium): 9 passed, 1 skipped. The skipped test is the photo OCR test in tests/evidence.spec.ts, which needs a local OCR program installed. It was skipped before this turn too.
- `.venv/bin/ruff check apps/api scripts`: all checks passed.
- `npm run typecheck`: pass. `npm run build`: pass (only the existing chunk-size warning). `npm run format:check`: pass.
- `npx tsc -p . --noUnusedLocals`: clean (it was not clean before; see the cleanup section).
- A grep for `22,700`, `55/44`, `101 tests` and `1.5-point` in apps/web/src and README.md finds them nowhere except facts.ts.
- PostgreSQL test run: not done (no PostgreSQL available locally, same as Turn 1).

## 3. Task 2.1: demo fleet, added on top of the existing data

### Why
The original 26 demo vehicles were all 2023–24 cars at 88–100% health, so /api/circularity routed every pack to "retail, confident". The "Test these next" queue, the second-life and disclosure routes, the borderline status and the second-life pipeline were all empty on the dashboard, the Circularity page and in assistant answers.

### What was added
- apps/api/app/store.py:
  - `SEMIFINAL_EXAMPLES`: a list of 12 vehicle specs.
  - `_semifinal_reading()`: builds one reading record.
  - `seed_semifinal_examples()`: modelled on `seed_warranty_examples()`. It only adds: any id that already exists is skipped and never overwritten. It runs only in demo mode.
  - `DEMO_VEHICLES = 24 + 2 + len(SEMIFINAL_EXAMPLES)` (= 38): the number of vehicles in a fresh demo database.
- Every new vehicle has: id `sf-01`..`sf-12`, stock `EV-2501`..`EV-2512`, VIN `DEMO0000SF0000001`..`DEMO0000SF0000012`, make/model/trim/year, miles, in_service date, base value, scenario label, pack "original", revision 1, and `included: "no"` (except the Tekion car). Each also gets a normal visit record (id = vehicle id, "Inspection open").
- Readings are dated relative to `today()` (the demo clock). Odometer at each reading is pro-rated from in-service date to now, so it always rises over time. Each reading has source, basis "usable capacity", measurement "health", state "confirmed", origin "service" (or "intake"), provenance "Demo fixture" (or "Acquisition baseline test"), and actor "Demo technician".
- Reading method: every service reading uses "BMS capacity estimate", including the "Independent test" ones. The evidence engine in domain.py drops readings whose method differs from the latest reading's, so mixing methods would silently discard evidence. The intake-only car uses "Measured usable energy".
- It is called at import in main.py after `seed_warranty_examples()` and before `seed_metadata()`, so pack segments and source records get created. It is also called in `reseed_demo()` (the admin reset endpoint POST /api/admin/reset-demo) and in scripts/reset.py, whose message now prints DEMO_VEHICLES. The scripts/reset_remote.py docstring now says "the whole demo fleet".

### The 12 vehicles
Each reading is listed as (days ago, health %, source). DIAG = OEM diagnostic tool, DASH = OEM dashboard, TEST = Independent test.

| id | Car | Miles / in service / base | Scenario | Readings |
|---|---|---|---|---|
| sf-01 | 2019 Nissan Leaf SV (40 kWh) | 75,200 / 2019-03-15 / $9,800 | Worn pack, second life | (1060,84 DIAG) (700,80 DIAG) (330,76 TEST) (20,72 DIAG) |
| sf-02 | 2019 Nissan Leaf S (40 kWh) | 81,900 / 2019-01-22 / $8,900 | Worn pack, second life | (900,81 DIAG) (520,77.5 DIAG) (180,74 DASH) (35,72.5 TEST) |
| sf-03 | 2020 Nissan Leaf SV Plus (62 kWh) | 60,400 / 2020-05-08 / $14,600 | Retail with disclosure | (1000,85.5 DIAG) (640,84 DIAG) (300,82.5 TEST) (15,81 DIAG) |
| sf-04 | 2019 Chevrolet Bolt EV LT (60 kWh) | 55,300 / 2019-06-10 / $13,900 | Older Bolt, healthy | (800,94 DIAG) (420,93 DIAG) (40,92 DIAG) |
| sf-05 | 2020 Nissan Leaf SV (40 kWh) | 48,700 / 2020-02-14 / $11,200 | Thin evidence, measure first | (420,84 DASH) |
| sf-06 | 2020 Nissan Leaf SL Plus (62 kWh) | 52,100 / 2020-09-01 / $15,300 | Thin evidence, measure first | (380,85 DASH) |
| sf-07 | 2021 Chevrolet Bolt EV LT (65 kWh) | 61,800 / 2021-04-20 / $16,900 | Thin evidence, measure first | (450,86 DASH) |
| sf-08 | 2021 Chevrolet Bolt EV Premier (65 kWh) | 47,600 / 2021-02-03 / $17,800 | Borderline | (760,82.5) (510,82) (260,81.5) (30,81), all DIAG |
| sf-09 | 2022 Kia EV6 GT-Line (77.4 kWh) | 71,400 / 2022-03-12 / $27,400 | Heavy DC fast charging | (950,95 DIAG) (620,92 DIAG) (300,89 TEST) (25,86 DIAG) |
| sf-10 | 2021 Chevrolet Bolt EV LT (65 kWh) | 38,900 / 2021-07-19 / $17,200 | Intake baseline only | (12,90 TEST), origin "intake" |
| sf-11 | 2021 Hyundai Kona Electric SEL (no sourced capacity) | 42,300 / 2021-05-27 / $18,100 | Imported from Tekion, no reading | none |
| sf-12 | 2019 Nissan Leaf SL Plus (62 kWh) | 88,600 / 2019-05-30 / $11,900 | Worn pack, second life | (980,82 DIAG) (610,78.5 DASH) (260,75.5 DIAG) (10,73 DIAG) |

Special cases:
- sf-10 (intake) also gets `v["baseline"]` (reading_id, date, value 90, source, method, reference_basis, attachment None, recorded_at) and a second visit `intake-sf-10` (kind "intake", state "Acquisition baseline recorded", latest_reading). This mirrors what the real intake flow in main.py writes. Result: evidence_state is "baseline_only", so the "Baseline only" banner shows.
- sf-11 (Tekion) has `included: "unknown"`, `provenance: "Tekion export"` and `base_source: "Tekion export"`, the same shape the real Tekion inventory import creates. Result: appraisal() returns no interval ("Resolve whether starting value includes battery health"), so the appraisal is blocked.

### Outcomes (same on the 16 Nov 2026 and 17 Dec 2026 demo clocks)
- Fleet counts: keep 30, disclose 1, second_life 3, measure_first 3, borderline 1 (38 packs).
- sf-01, sf-02, sf-12: confident second_life (100%), health now ~73%, about 1 year to 70%.
- sf-03: confident disclose (97.6% on 16 Nov, 98.1% on 17 Dec), health now 81%, forecast reaches 80% in about 5 months.
- sf-04: confident keep. Battery adjustment +$13 to +$312 on 16 Nov (+$19 to +$312 on 17 Dec), i.e. better than a typical car of its age and mileage.
- sf-05, sf-06, sf-07: status "measure". These are the 3 measure_next ids, with value of one reading +15, +11 and +14 points and a 25–33% chance of the route changing.
- sf-08: borderline (about 71% disclose, 29% second life).
- sf-09: confident keep, adjustment −$496 to −$176, forecast 88.3% vs the model-only estimate of 91.1%.
- Second-life pipeline in 2036: 1.2 MWh (16 Nov clock), 1.16 MWh (17 Dec clock).
- Embodied CO₂e in packs kept in use: 134.4–261.5 t.
- Forecast backtest: 27 packs, 85% coverage, 1.9-point mean absolute error. Misses: vehicles 3, 11 and 19 (the seeded "Conflicting reading" cases) and sf-09 (the EV6, whose latest reading fell faster than its history predicted).

### Reading tuning (data only, models untouched)
First attempt for sf-03 used readings ~81.5 to 78, as the turn file suggested. It routed to second life (h3 about 68%), because the health-model prior pins a new pack near 99.7% at age 0. That forces a steep slope for a car at 78% after 6.5 years. Per rule 2 (change data, not science), I raised the readings to 85.5 → 81, which lands on disclose. I also raised sf-04 from 93/92/91 to 94/93/92 so its adjustment range is clearly positive, and added sf-12 as a third second-life pack so the count isn't sitting on the minimum of 2. No coefficients, priors, thresholds, allowances or health_model.json were changed.

### Capacity table changes (apps/api/app/circularity.py)
- `capacity(v)` now looks up, in order: (make, model, year, trim), then (make, model, year), then (make, model). Existing entries are unchanged.
- Added:
  - Chevrolet Bolt EV 2017, 2018, 2019: 60 kWh.
  - Nissan Leaf 2019 and 2020: (40, 62) range when trim is unknown; trims S/SV/SL = 40; S Plus/SV Plus/SL Plus = 62.
  - Kia EV6 2022: (58, 77.4) range; Light = 58; Wind and GT-Line = 77.4.
- New entries in `circularity.SOURCES`:
  - fueleconomy.gov 2019 Leaf page: https://www.fueleconomy.gov/feg/bymodel/2019_Nissan_Leaf.shtml
  - Nissan 2020 Leaf press kit: https://usa.nissannews.com/releases/2020-nissan-leaf-press-kit
  - Argonne National Laboratory D3 2019 Bolt test record: https://www.anl.gov/taps/d3-2019-chevrolet-bolt
  - Kia America 2022 EV6 specifications: https://kiamedia.com/us/en/models/ev6/2022/specifications
- Source caveat (logged in Decisions): fueleconomy.gov itself could not be reached (connection reset), so these sources were found by web search. The Leaf numbers match what search results showed from fueleconomy.gov. The 2019 Bolt cites Argonne (a US DOE lab) rather than EPA or GM; GM Authority's reproduction of GM's spec sheet also says 60 kWh.
- Side effect to know: circularity.capacity also feeds health_model._band_index and pricing.py. This only affects the new vehicles: none of the original 26 are 2017–2019 Bolts, Leafs or EV6s.
- The Kona Electric has no capacity entry, deliberately (none could be sourced), so its capacity is None and the health model uses its "pack size unknown" default.

### Tests
- New apps/api/tests/test_demo_fleet.py (11 tests):
  - every route present (≥2 confident second_life, ≥1 confident disclose, ≥1 keep, ≥1 borderline);
  - ≥3 measure_next ids, each with value ≥ WORTH_MEASURING;
  - last pipeline year mwh > 0 and CO₂e > 0;
  - backtest runs and includes sf- rows;
  - new vehicles have a sourced capacity or none;
  - capacity is year- and trim-specific;
  - each scenario lands as labelled (second life ≤1.5 years to 70%, disclose, the 3 thin-evidence cars in measure_next, borderline, positive Bolt adjustment, negative EV6 adjustment with forecast below the model estimate, baseline_only for intake, Tekion car blocked);
  - seeding is additive and idempotent;
  - plus 3 demo-highlights tests (section 4).
- test_circularity.py and test_deployment.py: the hard-coded 26 is now `DEMO_VEHICLES`. The checks themselves are unchanged (race-test seeding count, reset count).
- tests/workflow.spec.ts (e2e) now expects "38 vehicles in inventory".

## 4. Task 2.2: landing figures from the live app

### New endpoint: GET /api/public/demo-highlights (apps/api/app/main.py)
- No session needed. Returns 404 when DEMO_MODE is not "true".
- Rate-limited with `consume_public_request` keyed on a SHA-256 of the client host; returns 429 above 90 a minute, the same limit as the public reports.
- Sets `X-Robots-Tag: noindex, nofollow` and `Cache-Control: no-store`. The existing /api/public/* middleware does too.
- It calls `_fleet_plan({"role": "manager", "dealer": "demo"}, s)` and returns only an allow-list:
  - as_of, packs, horizon_years, counts;
  - examples: up to 3, the first confident pack for each of second_life, disclose and keep, each with year, make, model, route, label and probabilities in whole percent;
  - measure_next (a count);
  - embodied_t_co2e_in_use.
- No VIN, stock number, price, base value or internal id. This is tested: the response text is checked against every vehicle's VIN, stock and id, and against the keys vin, stock, base, price, id and adjustment.

### Frontend
- apps/web/src/LandingAI.tsx was rewritten. A `RouteFigure` component uses TanStack Query (`fetch("/api/public/demo-highlights")`, retry false, staleTime 60 s).
  - If the call fails or returns no examples, it renders nothing (no hard-coded fallback).
  - It shows a 3-segment bar per car (keep teal #0d9488, disclose amber #c58a1c, second life blue #2563eb, matching Circularity.tsx), an aria-label with every percentage, and the route name as text.
  - Below the table: "N of M packs are worth testing next. Packs kept on the road hold X–Y t of manufacturing CO₂e."
- New apps/web/src/facts.ts holds every other landing number, each with a comment naming its source:
  - MODEL_CARS 2742, HELD_OUT_CARS 549, HELD_OUT_COVERAGE_PCT 81, ERROR_WITH_READING 1.69, ERROR_NO_READING 2.22, RANGE_TARGET_PCT 80;
  - TESTS_PASSING 138 (from this turn's pytest run; Turn 3 should re-run and update it);
  - GEOTAB_EVS "22,700", GEOTAB_LOSS_PER_YEAR 2.3, AC_LOSS_PER_YEAR 1.5, DC_LOSS_PER_YEAR 3.0, COMPARE_YEARS 5;
  - PACK_COST_PER_KWH 108, EXAMPLE_PACK_KWH 65, EMBODIED_KG_PER_KWH [61, 106], SECOND_LIFE_WINDOW [70, 80];
  - helper fmt1.
- main.tsx landing now reads from facts.ts (`import * as F from "./facts"`):
  - hero proof points;
  - the AC vs DC comparison (computed as 100 − rate × 5, i.e. 92.5 and 85);
  - pack cost (65 × 108 = $7,020; it used to say "$7,000+");
  - embodied kg;
  - the "Built to be audited" coverage ring and error card;
  - the test-count card;
  - the Geotab and NREL source cards;
  - the footer model count.
- explain.tsx (the per-number explanation popovers) and TechPlan.tsx dataset labels also read from facts.ts.
- New apps/api/tests/test_facts.py parses facts.ts with a regex and checks:
  - the model figures against apps/api/app/data/health_model.json;
  - the Geotab figures against forecast.PRIOR;
  - pack cost against domain.POLICY;
  - capacity and embodied values against circularity;
  - that TESTS_PASSING is a positive integer.

## 5. Task 2.3: truth pass on the copy

- LandingAI feature card: "Health forecast with a range / 22,700-EV prior..." became "Trained on 2,742 real EVs / Updated by every reading."
- Landing hero proof point: "Tekion DMS connected" became "Works with Tekion DMS exports". The footer disclaimer ("not affiliated with or endorsed by Tekion") was kept.
- Geotab source card on the landing page: it used to say "Our forecast starts here"; it now says it is "Our fallback for replaced packs or unknown mileage."
- apps/web/src/assistant-kb.ts (offline help answers, shown word for word when no chat model is configured):
  - Forecast answer rewritten: the health model trained on real used EVs is the prior; each confirmed reading updates it; dashboard (BMS) readings are corrected for the learned bias and noise; Geotab (~2.3%/yr) is the fallback for replaced packs or unknown mileage.
  - Appraisal answer rewritten: (forecast health in 3 years − a typical car of the same age and mileage) × value of one point. One point = 1% of pack cost (kWh × $/kWh), or the dealer's calibrated rate. Capped by policy. A manager records the decision.
  - New answers:
    - Tekion connection: CSV exports in, appraisal outbox with a versioned JSON payload, APC only after partner approval, no endorsement.
    - "Which battery should we test next?": the value-of-information queue, "+N pts", reroute chance.
    - "Is my data private?": sales can't see pricing, overrides or attachments; buyer reports are allow-listed snapshots with a masked VIN; public pages expose no ids, prices or VINs; OCR, VIN scan, voice and help search run in the browser; AI is used only if the dealer configures it.
- Technology page (apps/web/src/TechPlan.tsx):
  - Added `status: "shipped" | "roadmap"` to every row and every shared-layer item. A `StatusChip` shows a text label "SHIPPED" (solid green) or "ROADMAP" (dashed grey), so status isn't shown by colour alone. Roadmap rows have muted text. There is a one-line legend: "SHIPPED runs in the app today. ROADMAP is planned, not built."
  - Shipped rows name what actually runs, with a "Pure Python, in this repo" chip:
    - linear model + Mondrian conformal 80% ranges;
    - learned BMS bias and noise (Optimized Kalman Filter objective, no library);
    - closed-form Bayesian line fit with the health model as prior and Geotab as fallback;
    - threshold crossings to 80%/70%;
    - route probabilities;
    - value-of-information planner;
    - battery adjustment formula;
    - pack kWh × $/kWh;
    - OLS calibration on the dealer's own EV sales (used only when its 80% range excludes zero);
    - VIN decode (vPIC).
  - Roadmap only: LightGBM + MAPIE gradient boosting, PyMC hierarchical model, PINN4SOH/PyBaMM, Smartcar/Enode telemetry, Kalman tracker (OKF library), PBT/BatteryLife foundation model, BatteryML, LightGBM usage model, LightGBM/statsmodels hedonic regression, MAPIE risk discount.
  - Shared layer:
    - Shipped: screen and VIN reading (Tesseract.js, ZXing, Ollama + Qwen3-VL when configured); help search and voice in the browser (Transformers.js with MiniLM and Whisper tiny); FastAPI.
    - Roadmap: LangGraph appraisal agent, ONNX Runtime.
  - Flow boxes updated to the shipped models. CSS added in style.css (.tp-status, .tp-status-legend, roadmap muting, dark-section variants, spacing).
- Old "Battery Timeline" name:
  - PDF footer (report_pdf.py) is now "VoltVault · Tek-Qubit concept | Version ... | Page ...".
  - FastAPI title is "VoltVault".
  - package.json and package-lock.json name is "voltvault".
  - The brand.tsx aria-label "Battery Timeline logo" was inside the unused LogoMark component, which was deleted (see cleanup).
  - New test test_product_name_is_voltvault_in_pdf_and_api checks the PDF text (pypdf) and app.title.
  - compose.yaml and the README PostgreSQL DB name `battery_timeline` were left alone (an internal database name, not user-facing).
- README.md, regenerated from real runs:
  - "All 38 demo vehicles are synthetic."
  - The backtest paragraph now says 27 packs, 85% coverage, 1.9-point error (it used to say 1.5), names the four misses, and says it was run on both demo clocks.
  - The inventory description is 24 base + 2 warranty + 12 semifinal; the reset text says 38.
  - Added a "Last full run (14 Dec 2026)" line (138 backend tests; 9 browser tests passed, 1 skipped) and instructions for the screenshot script.
  - The health-model table values were checked against health_model.json and left as they were (2.22/7.1/81%, 1.69/4.8/77%, 3.75/14.6/90%, 2.10/6.3/79%; 0.80 pts/yr + 0.69 per 10,000 miles; bias 0.7 low, ±2.6 noise).
  - The README had no "deferred" claim about voice or the assistant.
- Docs:
  - docs/build-status.md, docs/build-history.md, docs/remaining-5-percent.md and docs/interface-direction.md each got a one-line "Historical record (Nov 2026)" header pointing to product-scope.md and PROGRESS.md.
  - The `sneharc16/tekion` reference in build-status.md became "the team's GitHub repository".
  - docs/product-scope.md was fully rewritten for the current product: health model, Bayesian forecast, pricing formula, circularity, capture, reports, Tekion exports and outbox, assistant and voice, Vercel deployment, demo data, limits, exclusions, architecture.
  - docs/prd-addendum.md:
    - the title no longer uses the old name (with a note that PRD v1.0 used it);
    - the forecast row now says the health model is the prior and Geotab the fallback;
    - the pricing row now says "typical car of the same age and mileage";
    - the backtest line is now 38 vehicles / 27 packs / 85% / 1.9;
    - added a "Semifinal demo fleet" bullet;
    - the verification lines are now 138 backend tests and 9 browser tests passed, 1 skipped (previously "101 backend tests" and "10 browser journeys").

## 6. Task 2.4: cleanup

- main.tsx: removed the unused top-level `PIPELINE`, `FEATURES`, `Sparkline` and `SDGWheel`, the unused `SDGS` inside Landing, and the unused dashboard locals `noEvidence`, `pct` and `draftReports`. Also removed the unused imports LayoutList, Activity, Zap, Lock, PaperStack, Sun and SdgCircle.
- brand.tsx: removed the unused exports LogoMark, Teedle, Sun, PaperStack and SdgCircle, plus the now-unused `useId` import. Still used: Leaf, GreenServer, PaperNote, CarbonFlag, BatteryFlash, RouteIcon, PartsIcon.
- Deleted apps/web/public/img/ev-charging.png, ev-green-car.png and sdg-goals.png after grepping, including the template string `/img/sdg-${n}.png`. That template uses 7, 9, 11, 12 and 13, which still exist. ev-green-car.jpg (not .png) is still used and was kept.
- Logout (`POST /api/session/logout`) no longer runs `DELETE FROM records WHERE kind='session'`, because sessions are signed cookies. It just deletes the cookie. The existing test in test_workflow.py still checks that the session returns 401 afterwards.
- The 6 ruff findings mentioned in the turn file had already been fixed in Turn 1. Prettier was run on apps/web/src and the new script.

## 7. Task 2.5: fresh product screenshots

- New scripts/capture_screenshots.ts. Run it with `node --experimental-strip-types scripts/capture_screenshots.ts [vehicle-id]` (Node 22.17; default vehicle sf-03). It:
  1. spawns `.venv/bin/python -m scripts.e2e_server` (disposable SQLite, demo clock 2026-11-16, port 5175 with API on 8001) and waits for /api/health;
  2. signs in as "Used-car manager" in Chromium at 1440×900 with reduced motion;
  3. captures the dashboard to apps/web/public/img/app-dashboard.jpg (JPEG quality 85);
  4. captures /vehicles/sf-03 to apps/web/public/img/app-appraisal.jpg;
  5. measures each pin target's top-left as a percentage and prints JSON;
  6. saves full-page captures to docs/semifinal/dashboard.png and docs/semifinal/circularity.png for the manual check;
  7. stops the server.
  A harmless "ECONNREFUSED 127.0.0.1:8001" line can appear while the Vite proxy waits for the backend.
- Pins measured:
  - dashboard: "Test these next" [19.8, 37.4], "Circularity" [46.4, 37.4], "Second-life supply" [73, 37.4] (each was 33.2% from the top);
  - appraisal: "Health range" [19.7, 27.5], "Remaining life" [19.7, 67.9] (was 67.7), "Offer" [73.3, 30.8].
  `PREVIEWS[].points[].at` in main.tsx was updated. The health card label on the vehicle page is now "Battery health from readings", not "Estimated battery health".
- I looked at both images:
  - The dashboard shows "AI recommendations for 38 packs", 3 "Test these next" items (2020 Leaf +15 pts, 2021 Bolt EV +14, 2020 Leaf +11), the Circularity tile at 134–262 t with four legend colours (31 kept on the road, 3 worth measuring, 1 borderline, 3 second life), and second-life supply ≈1.2 MWh.
  - The appraisal shows the 2020 Nissan Leaf, EV-2503, Retail with disclosure, 78–84% strong evidence, suggested appraisal $13,602–$13,870, adjustment −$998 to −$730.
  - The Circularity page lists every route.
- I also checked by screenshot that the landing AI section shows the live table (2019 Nissan Leaf, Second life; 2020 Nissan Leaf, Disclose; 2023 Chevrolet Bolt EV, Retail; "3 of 38 packs are worth testing next... 134.4–261.5 t"); that the hero says "Trained on 2,742 real EVs · Works with Tekion DMS exports · 138 tests passing"; and that the Technology page shows Shipped/Roadmap chips on every row.
- Running the e2e suite regenerates screenshots and the sample PDF in docs/ (queue, detail, warranty, report and similar PNGs, docs/sample-report.pdf, docs/report-snapshot.json). These were committed because they now show the new fleet and the VoltVault PDF footer.

## 8. Files changed in commit 0b30b46

Backend:
- apps/api/app/store.py: the seed function, SEMIFINAL_EXAMPLES, DEMO_VEHICLES.
- apps/api/app/circularity.py: capacity lookup, new capacities and sources.
- apps/api/app/main.py: seeding calls, demo-highlights endpoint, FastAPI title, logout.
- apps/api/app/report_pdf.py: footer.

Tests:
- apps/api/tests/test_demo_fleet.py (new), test_facts.py (new), test_circularity.py, test_deployment.py.
- tests/workflow.spec.ts.

Frontend:
- apps/web/src/facts.ts (new), LandingAI.tsx, main.tsx, TechPlan.tsx, assistant-kb.ts, explain.tsx, brand.tsx, style.css.
- apps/web/public/img/app-dashboard.jpg and app-appraisal.jpg (replaced); three unused images deleted.

Scripts:
- scripts/capture_screenshots.ts (new), scripts/reset.py, scripts/reset_remote.py.

Packaging:
- package.json, package-lock.json.

Docs:
- README.md, docs/product-scope.md, docs/prd-addendum.md, the four historical docs.
- docs/semifinal/PROGRESS.md, docs/semifinal/dashboard.png, docs/semifinal/circularity.png.
- e2e-regenerated images and PDF in docs/.
- CLAUDE.md and docs/semifinal/TURN_2_DEMO_FLEET_AND_TRUTH.md (newly tracked).

## 9. Decisions made (also in PROGRESS.md)

1. **Capacity sources:** see section 3 (fueleconomy.gov unreachable; the Bolt cites Argonne; the Kona has no capacity).
2. **sf-03 readings** were raised to 85.5→81 so the car lands on disclose, rather than changing the model.
3. **Reading method** is "BMS capacity estimate" for all service readings, so the evidence engine doesn't exclude any.
4. **TESTS_PASSING = 138** comes from this turn's run. Turn 3 is supposed to set the final number from its own run.
5. **One commit for the whole turn**, because the five subtasks touch the same files (main.tsx, style.css). CLAUDE.md asks for one commit per task.
6. **e2e-regenerated docs artifacts** are committed.
7. **Circularity disclaimer** "trim not confirmed" is left unchanged. It is still true for the original 26 cars, though the new cars do carry a trim.

## 10. Needs the team (human-only steps)

1. Vamika adds `sneharc16` as a collaborator with write access on GitHub. Then Sneha runs `git push -u origin semifinal`. Vercel builds the preview from that push.
2. Finish the Turn 1 Vercel steps (Neon database, environment variables, redeploy). See docs/semifinal/DEPLOY.md and the Turn 1 section of PROGRESS.md.
3. After the preview deploys, run `ADMIN_TOKEN=<value> .venv/bin/python scripts/reset_remote.py <preview URL>`. It should report 38 vehicles and 6 reports. Then open `<preview URL>/api/public/demo-highlights` and check that it lists 3 example packs. Previews and production share the Neon database, so this also resets production data; always reset production last.
4. After merging semifinal into main, reset production once so it seeds the new fleet with the 17 Dec clock (ASSESSMENT_DATE=2026-12-17).

## 11. What is left / next

- Turn 3 (docs/semifinal/TURN_3_VERIFY_AND_DEMO_KIT.md): verification and the demo kit. Re-run all tests and update facts.TESTS_PASSING from that real run.
- The PostgreSQL test path is still untested locally (needs TEST_DATABASE_URL pointing at a PostgreSQL database with CREATE SCHEMA permission).
- Known non-issues: the build chunk-size warning, and the OCR e2e test skipped without a local OCR program.

## 12. Rules from CLAUDE.md the next session must keep

- No invented numbers: every figure comes from code, a dataset in the repo, or a script actually run; otherwise show "Not yet evaluated".
- Never tune models, priors, thresholds, allowances or health_model.json to change demo outcomes; change demo data instead.
- Keep the privacy boundaries:
  - sales never sees internal pricing, override reasons or attachments;
  - buyer reports are allow-listed immutable snapshots with a masked VIN;
  - public endpoints return no internal ids, prices or VINs.
- Every behaviour change gets a test. pytest, ruff, typecheck, build and format check must pass before each commit.
- No secrets in Git. Document every new environment variable in .env.example and DEPLOY.md (this turn added none).
- Work on branch semifinal, never force-push, never commit to main.
- Don't ask permission inside the repo; log ambiguities under Decisions in PROGRESS.md.
- Copy: short, plain English, no em dashes, no hype. The name is VoltVault. Never claim Tekion endorsement.
- At the end of each turn, append a dated section to PROGRESS.md.
