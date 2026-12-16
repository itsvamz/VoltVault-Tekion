# Turn 4: plan foundations, model governance, small fixes

Read `CLAUDE.md`, `docs/TECH_PLAN.md` (the technology plan; it is the source of truth from now on) and `docs/semifinal/PROGRESS.md`. Continue on branch `semifinal`. Turns 4 to 10 together implement every item in `docs/TECH_PLAN.md`.

## 4.0 Update CLAUDE.md first

- **Replace rule 2 with:** "Do not tune models to change demo outcomes. Model, threshold or rule changes are allowed only when `docs/TECH_PLAN.md` requires them, and each one is recorded in `docs/semifinal/PROGRESS.md` with the plan section it implements."
- **Add rule 10:** "Synthetic data is allowed for tests, the APC sandbox and demo fixtures. It is always labelled synthetic, and it is never reported as model performance. Performance numbers in the UI, README and deck come only from held-out real data (TECH_PLAN rule 11)."
- **Add rule 11:** "Training and heavy numeric packages (numpy, pandas, LightGBM, PyMC, statsmodels, LangChain extras) go in `requirements-ml.txt` or a separate service, never in `api/requirements.txt`. Models ship to the Vercel function as JSON read by pure Python (TECH_PLAN serving constraint)."
- **Add rule 12:** "Before closing any turn, run the full pytest and Playwright suites and make sure the 'Tests stay green' line in TECH_PLAN rule 13 has the real counts."

## 4.1 Data licences (rule 3)

Create `docs/data-licences.md`. Record, for every dataset in TECH_PLAN:
- name, URL and licence;
- allowed use (train shipped model / benchmark only);
- whether it has independent capacity labels.

Check each licence at its source and quote nothing longer than needed. Mark the following:
- Zenodo: CC BY 4.0.
- TUMFTM UDS: CC BY-NC 4.0, benchmark only, no SOH values.
- EVBattery: CC BY-NC-SA, research only.
- INL/DOE "High-Mileage Courier Fleet Vehicle Laboratory Battery Pack Testing" (OSTI 1876633): US vehicles with repeated lab capacity tests. Find and record its terms.
- Fill in the rest.

Add a pytest that fails if a training script references a dataset missing from this file, or one marked benchmark-only.

## 4.2 Evaluation harness (build order task 1)

Create `scripts/ml/evaluate.py` and `apps/api/app/ml/metrics.py` (pure Python):
- repeated grouped K-fold (5×3, grouped by car id);
- 95% bootstrap CIs for error, coverage and width;
- coverage per age group;
- a baseline table (fleet-average curve, age bins, linear, model in use);
- the rule 9 selection check as one function, `selection_passes(candidate, incumbent) -> (bool, reasons)`.

One command reports every metric for any registered candidate:
```
python -m scripts.ml.evaluate --model <name>
```
It writes `docs/ml/reports/<model>.json`.

Tests: deterministic output for a fixed seed; the selection rule's edge cases, including 100+ vs small age groups and the 5-point drop limit.

## 4.3 Data check (task 2)

Download the original Zenodo file (`Data SO BEV,PHEV.xlsx`, record 22643868) into `data/raw/` (gitignored), with a checksum.
- Record its exact columns in `docs/ml/zenodo-columns.md`.
- **If make, model or chemistry exist:** extend `scripts/ml/prepare_zenodo.py` to write them into a new processed file next to the current CSV, and derive chemistry from make, model and year with a sourced lookup table.
- **If they don't:** record that, and mark the H challengers in TECH_PLAN as training on the available features until Tekion VIN-linked tests arrive.

Either way, Turn 9 builds the challengers.

## 4.4 Rule changes the plan requires (task 3, rules 4 and 10)

- **Trend gate (Model L note):**
  - The deterministic `remaining_life()` observed-trend gate needs readings spanning at least 2 years with no conflicts, not 3 dates over 6 months.
  - Until Model L ships (Turn 7), the life numbers shown come from the Bayesian forecast's crossing times (`forecast.py` thresholds), which weigh readings against the prior. The observed slope stays as an "observed trend" line only.
  - Update the buyer report, PDF, the "How?" panels and the tests.
- **Calibration thresholds:** at least 300 measured sales before a pooled value per point is used, and at least 50 per model before a model-specific effect. The "How?" panel and the Tekion card show "N of 300".
- **90% ranges for pricing (rule 10):** `pricing.py` uses z = 1.645 for `health_at_horizon` and the offer; displays stay at 80%. Label both.
- **Replacement cost:** rename the policy field's label to "Pack replacement cost per kWh (BNEF pack price is a lower bound)". It stays dealer-editable. Add an optional per-model override table in the policy.
- **Domain guard (rule 4):** when a car is outside the training domain stored in `health_model.json`, `car_prior` returns the fleet prior, and the UI says "Outside the model's training range (ages 0–8.3 yrs, up to 163,600 km): using the fleet prior".
- **Avoid double counting (Model P note):** add a test proving no separate mileage discount is applied.

## 4.5 Model registry and versions on every offer

- Create `apps/api/app/data/model_registry.json`. For each of H, L and P, plus the reading correction, it holds:
  - name, version, status (`in_use` / `challenger` / `retired`);
  - training data and its domain;
  - the report path and the held-out metrics with their CIs.
- Every appraisal decision stores the model versions, inputs and ranges used.
- The outbox payload gets an optional additive `models` field (contract versioning rule: v1 stays compatible).
- Test that an old decision can be reproduced from its stored inputs.

## 4.6 Drift monitoring (production requirements)

`apps/api/app/ml/drift.py` plus `GET /api/ml/drift` (manager) compare Model H's prediction at reading time with every confirmed diagnostic or independent test reading.
- They compute rolling coverage over the last 200 and the average error.
- An alert fires when coverage drops below 75% or error rises 20% above the locked-test value.
- Show it on Sources as "Model health", including the honest "n readings so far".

`scripts/ml/nightly.py` runs drift, then the evaluation report. It can run under cron locally, or on Vercel Cron if the plan allows; otherwise document the schedule.

## 4.7 UI alignment

- The Technology page (`TechPlan.tsx`) mirrors TECH_PLAN exactly:
  - the three models H, L and P plus the agent;
  - inputs, training data and status from `model_registry.json` via a public, read-only `GET /api/public/model-registry`;
  - the data platform diagram;
  - the robustness rules;
  - build-order progress.
  - PINN appears under "Not in the plan".
- The "How?" panels quote held-out numbers labelled "549 held-out cars from Czechia, Slovakia and Poland" (rule 11).

## Acceptance

- [ ] All suites pass, and new tests cover every item above.
- [ ] `python -m scripts.ml.evaluate --model linear` reproduces the numbers in `health_model.json` within rounding, now with CIs.
- [ ] Demo fleet tests from Turn 2 still pass, or are updated with a reason recorded in PROGRESS.md.
- [ ] Commit per item on `semifinal`; no push. Append to PROGRESS.md.
