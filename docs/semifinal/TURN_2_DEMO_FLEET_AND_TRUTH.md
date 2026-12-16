# Turn 2: a demo fleet that shows every feature, and copy that matches the app (P1)

Read `CLAUDE.md`. Turn 1 must be merged into `semifinal` first.

## Why

- **The sustainability half of the product is invisible on the demo fleet.** With the current 26 vehicles (all 2023–24 models, health 88–100%), `/api/circularity` returns every pack as "retail, confident". The "Test these next" queue is empty, with zero disclose, zero second-life and zero borderline packs. So the dashboard AI copilot, the Circularity page and the assistant's "which battery should we test next?" answer all show nothing.
- **Several claims went stale when the trained health model became the forecast prior:**
  - The landing AI section hard-codes "2023 Hyundai Ioniq 5, Measure first, 55/44", which the app no longer produces.
  - `LandingAI.tsx` says "22,700-EV prior".
  - The help answers in `assistant-kb.ts` still say the forecast starts from the Geotab fleet average and describe the old flat appraisal.
  - The README says the backtest error is 1.5 pts; it now runs at 2.2.
- **The Technology page mixes shipped work and roadmap without saying which is which.** It lists LightGBM, MAPIE, PyMC, PINN4SOH, PBT, LangGraph and Smartcar as if in use. The shipped code is pure Python: a linear model with Mondrian conformal ranges, a closed-form Bayesian fit, an OKF-style learned reading correction, OLS calibration and a value-of-information planner.
- The landing hero says "Tekion DMS connected", but the connection is CSV export import plus an APC outbox.
- The old name "Battery Timeline" survives in the PDF footer (`report_pdf.py`), the FastAPI title, the `brand.tsx` aria-label, `package.json` and several docs.
- There is dead code and there are unused assets.

## Tasks

### 2.1 Add demo vehicles, additively

Add `seed_semifinal_examples()` in `store.py`, modelled on `seed_warranty_examples()`:

- Additive by id (prefix `sf-`); it never overwrites existing vehicles.
- Runs at startup in demo mode and inside the admin reset.
- Give each vehicle a scenario label, realistic odometer and in-service date, `base` value, `included: "no"`, and 2 to 5 readings with mixed sources ("OEM diagnostic tool", "OEM dashboard", "Independent test"). Readings are dated relative to `today()` like the existing seed.

Target mix: 10 to 14 vehicles, to land these outcomes. Tune the readings, never the models.

| Scenario | Example | What it should show |
|---|---|---|
| Worn pack, second life | 2019 Nissan Leaf 40 kWh, ~75k mi, readings falling from ~84 to ~72 | Confident second-life route, years-to-70% near now, embodied CO₂e |
| Retail with disclosure | 2020 Nissan Leaf 62 kWh, ~60k mi, ~81 to ~78 | Disclose route; remaining life to 80% at or near now |
| Older Bolt, healthy | 2019 Chevrolet Bolt EV, 60 kWh, ~55k mi, ~93 to ~91 | Retail; positive adjustment vs typical |
| Thin evidence, measure first (×3) | One old dashboard reading on a 2020–2021 car near a threshold | Appears in "Test these next" with a clear "+N pts" and reroute chance |
| Borderline | Readings around 80–81 with a gentle slope | Status "borderline" |
| Heavy DC-fast user | 2022 Kia EV6 77.4 kWh, high miles, faster-than-typical loss | Negative battery adjustment, forecast below the model-only estimate |
| Intake baseline only | 2021 car with one acquisition baseline | "Baseline only" banner, limited evidence |
| Tekion-imported, no reading | Provenance "Tekion export", `included: "unknown"` | Cold start; appraisal blocked until resolved |

Capacity table (`circularity.CAPACITY`):

- Add only nominal capacities you can source from EPA fueleconomy.gov or a manufacturer spec sheet, with the source in a comment and in `circularity.SOURCES`.
- Use year-specific keys where the pack changed. The 2017–2019 Bolt EV is 60 kWh, not the 65 used for later years. Leaf comes in 40 kWh and 62 kWh "Plus" variants; key by trim or year as the data allows. Kia EV6 is 58 or 77.4 kWh.
- If you cannot source a capacity, do not add that model.

Check the result by running `/api/circularity` and `/api/vehicles` locally. Add `apps/api/tests/test_demo_fleet.py` asserting:

- at least 2 confident `second_life` packs,
- at least 1 confident `disclose` pack,
- at least 3 ids in `measure_next`,
- at least 1 `borderline` pack,
- the last pipeline year has `mwh > 0`,
- the backtest still runs,
- every new vehicle has a sourced capacity or none.

Update existing tests that hard-code 26 vehicles so they use the seeded count. Do not loosen what they check.

### 2.2 Landing figures from the live app

- Add `GET /api/public/demo-highlights`: no session, rate-limited with `consume_public_request` like the public reports, noindex/no-store headers.
- It returns route counts, up to 3 example packs (year, make, model, route label, route probabilities rounded to whole percent), the `measure_next` count, and the embodied CO₂e range. It returns no VIN, stock number, price or internal id.
- `LandingAI.tsx` fetches it and renders the route table from it. If the call fails, hide the figure; never show hard-coded numbers.
- Create `apps/web/src/facts.ts` holding every other number the landing page claims: 2,742 cars, 549 held out, 81% coverage, 1.69 / 2.22 pts error, test count. Each gets a comment naming its source file.
- Add a pytest that parses `facts.ts` with a regex and checks the model figures against `health_model.json`. The test count is set in Turn 3 from a real run.

### 2.3 Truth pass on copy

- **`LandingAI.tsx`:** "Health forecast with a range" becomes "Trained on 2,742 real EVs, updated by every reading".
- **Landing hero proof point:** "Tekion DMS connected" becomes "Works with Tekion DMS exports". Keep the footer disclaimer.
- **`assistant-kb.ts`:**
  - Rewrite the forecast answer: the health model trained on real used EVs is the prior, each confirmed reading updates it, dashboard readings are bias-corrected, and Geotab is the fallback for replaced packs or unknown mileage.
  - Rewrite the appraisal answer: (forecast health in 3 years minus a typical car of the same age and mileage) × value of one point, from pack kWh × $/kWh or the dealer's calibrated sales rate, capped by policy.
  - Add answers for: the Tekion connection (exports in, outbox, APC after partner approval), "which battery should we test next", and "is my data private".
- **Technology page (`TechPlan.tsx`):**
  - Add a `status: "shipped" | "roadmap"` field to every row and every shared-layer item, and render a clear chip with a text label, not colour only.
  - For shipped rows, list what actually runs, for example "Pure Python linear + Mondrian conformal". Move libraries that are not used into the roadmap rows.
  - Add a one-line legend.
- **Rename leftovers:** PDF footer to "VoltVault · Tek-Qubit concept"; FastAPI title "VoltVault"; brand aria-label "VoltVault logo"; package name `voltvault`.
- **README:** regenerate every number from real runs (health model results from `health_model.json`, backtest from `/api/forecast/backtest`, test counts from pytest). Remove claims that voice or the assistant are "deferred".
- **Docs:**
  - Mark `docs/build-status.md`, `docs/build-history.md`, `docs/remaining-5-percent.md` and `docs/interface-direction.md` as historical with a one-line header.
  - Update `docs/product-scope.md` and `docs/prd-addendum.md` to the current product.
  - Remove the `sneharc16/tekion` reference.

### 2.4 Clean up

- Remove dead code in `main.tsx`: `Sparkline`, `SDGWheel`, `PIPELINE`, the unused landing `FEATURES` constant if unused, and any other unused component. Remove the `LogoMark` export if unused.
- Delete unused images: `public/img/ev-charging.png`, `ev-green-car.png` and `sdg-goals.png`. Check with grep, including template strings such as `/img/sdg-${n}.png`, before deleting anything.
- Fix the 6 ruff findings (unused imports in tests; the `l` variable in `train_health_model.py`). Run prettier.
- Drop the vestigial `DELETE FROM records WHERE kind='session'` in logout, since sessions are signed cookies.

### 2.5 Fresh product screenshots

The landing `ProductPreview` uses `public/img/app-dashboard.jpg` and `app-appraisal.jpg`, captured when the queue had items.

- Add `scripts/capture_screenshots.ts` (Playwright, against the e2e server) that signs in as manager and captures the dashboard and a vehicle appraisal page at 1440 px.
- Write the images, then update the `points[].at` pin coordinates so each pin sits on its feature.
- Inspect the images yourself before committing.

## Acceptance

- [ ] `test_demo_fleet.py` passes; every pre-existing test still passes, with counts updated and none weakened.
- [ ] Manual check (screenshots in `docs/semifinal/`): the dashboard copilot shows 3 "Test these next" items, a non-zero second-life MWh and all four route colours. The Circularity page shows every route.
- [ ] No hard-coded performance numbers remain outside `facts.ts`; grep for `22,700`, `55/44`, `101 tests` and `1.5-point`.
- [ ] Technology page shows Shipped/Roadmap on every row.
- [ ] Ruff, typecheck, build and format check are clean. Pushed to `origin semifinal`. The preview deploys, and `scripts/reset_remote.py` on the preview seeds the new fleet.

Stop after this turn and report.
