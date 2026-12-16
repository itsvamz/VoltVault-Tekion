# Turn 8: Model P, fair trade-in price (hedonic trade-in value model)

Read `CLAUDE.md`, `docs/TECH_PLAN.md` (section "Model P") and PROGRESS.md. Branch `semifinal`.

The pipeline must run end to end today. It trains on whatever measured trade-ins exist in the clean `deals` and `battery_readings` tables (Turn 6), so it learns from Tekion data as it arrives.

- Until the plan's thresholds are met (300 pooled measured trade-ins, 50 per model), the rule-based adjustment stays in use, and the UI shows "Model P: N of 300 measured trade-ins".
- Synthetic sandbox deals may exercise the pipeline in tests. They are never reported as performance (CLAUDE.md rule 10).

## Build

- **Data:** extend the Tekion deals import and the sandbox mapping with these columns: ACV at trade-in, trade allowance, reconditioning cost, wholesale or auction disposal price, retail price, and dates. Join each trade-in to the VoltVault reading at trade-in time; with no reading, use Model H's estimate with its range.
- **Target:** log trade-in value. ACV is the primary target; wholesale disposal price is the alternative; retail minus reconditioning is a cross-check only.
- **Model:** `scripts/ml/train_model_p.py` (statsmodels OLS) fits log value on age, mileage, model, region, month and health.
  - Report the health coefficient as the value of one health point per car, with its CI.
  - Export the coefficients to JSON for `apps/api/app/ml/model_p.py` (pure Python).
- **Errors-in-variables:** where health is a Model H estimate, correct the attenuation using Model H's range (regression calibration). Report results with and without the correction.
- **Selection bias:** model the propensity to be measured (logistic regression on age, mileage and model) and reweight. Report weighted and unweighted results side by side.
- **Challenger:** LightGBM for non-linear effects, such as near the warranty threshold. Export trees to JSON and keep it only if it passes rule 9.
- **Offer:** a 90% range (rule 10). Thin evidence widens it and adds an uncertainty discount from the conformal residuals. No separate mileage discount for battery wear (double-count rule).
- **Validation:** `scripts/ml/evaluate_model_p.py` holds out the latest 3 months (time split).
  - It checks the health coefficient's sign and size stability across rolling splits.
  - It reports error against the rule-based adjustment, and 90% coverage.
  - It applies the ship rules from TECH_PLAN and writes `docs/ml/reports/model_p.json` and the registry entry.
- **Replacement cost:** the per-model replacement cost table from Turn 4 feeds the rule. Each entry stores a source, such as a dealer service quote.

## Wiring

- The agent `price` node, the appraisal desk, the outbox payload and the decision snapshot use Model P when it is in use, and the rule otherwise. The desk shows which one applied, and why.
- The Tekion card shows the training-data progress and the last report.

## Tests

- Coefficient recovery on a synthetic fixture with a known effect.
- The EIV correction moves the estimate toward the truth on a fixture.
- The IPW weights sum correctly; the time-split leakage guard works; the threshold gating works.
- JSON serving matches statsmodels predictions on fixtures.

## Acceptance

- [ ] All suites pass; the pipeline runs from a single command.
- [ ] Commits on `semifinal`. PROGRESS.md updated.
