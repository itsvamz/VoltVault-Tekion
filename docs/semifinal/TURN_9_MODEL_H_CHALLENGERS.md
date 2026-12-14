# Turn 9: Model H challengers and per-make reading correction

Read `CLAUDE.md`, `docs/TECH_PLAN.md` (section "Model H"), `docs/ml/zenodo-columns.md` (from Turn 4) and PROGRESS.md. Branch `semifinal`.

## Build

- **Challenger 1:** `scripts/ml/train_h_lgbm.py`, quantile LightGBM (10/50/90) with monotonic constraints on age and mileage.
  - Features: every feature Turn 4 found (make, model, chemistry if present), plus climate when a region is available.
  - Ranges: conformal calibration per age group, using MAPIE or the harness.
  - Export the trees to JSON and serve them with the pure-Python tree walker from Turn 7.
- **Challenger 2:** `scripts/ml/train_h_bayes.py`, a hierarchical Bayesian model in PyMC (model → make → fleet) when make or model exist. Otherwise group by capacity band and BEV/PHEV, and say so.
  - Export posterior summaries to JSON for pure-Python serving.
  - Report the small-group ranges honestly.
- **Reading correction:** OKF (`Optimized-Kalman-Filter`) generalises today's learned bias (−0.7) and noise (2.6) per make or group, and shares code with Model L.
- **Training sources:** Zenodo now; Tekion VIN-linked service tests from the Turn 6 clean tables, only where consent allows pooled training.
- **Evaluation:**
  - Run both challengers and the incumbent through the Turn 4 harness: grouped CV, CIs, per-age-group coverage, baselines.
  - Apply rule 9 automatically, and write `docs/ml/reports/h_lgbm.json`, `h_bayes.json` and the registry entries.
  - A winner replaces the incumbent everywhere it is used (forecast prior, agent, drift). A loser stays listed (rule 12).
- **Coverage gaps:** report whether the 0–4 year with-reading gap (71–73%) is closed. If it isn't, write the explanation in the report.
- **Locked test mechanism (rules 6 and 7):**
  - A `locked_test` set is defined by a stored list of car IDs and a hash.
  - It can be opened once per release with `python -m scripts.ml.locked_test --release X`, which records the opening.
  - It is populated automatically from the first 200 consented US diagnostic tests in the clean tables.
  - Until it fills, the UI says "US validation: N of 200 tests" and keeps the European label.

## Tests

- Monotonicity holds.
- Tree-walker parity.
- Posterior JSON serving matches PyMC means on fixtures.
- The locked test cannot be opened twice per release.
- Consent filtering is respected.

## Acceptance

- [ ] All suites pass; reports come from real runs.
- [ ] Commits on `semifinal`. PROGRESS.md updated.
