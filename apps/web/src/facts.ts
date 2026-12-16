/**
 * Every number the landing page claims, in one place, each with its source.
 * apps/api/tests/test_facts.py checks the model figures against health_model.json.
 * Live fleet figures (routes, queue, CO2e) come from /api/public/demo-highlights.
 */

// apps/api/app/data/health_model.json: split.train + split.calibration + split.test
export const MODEL_CARS = 2742;
// apps/api/app/data/health_model.json: split.test (cars the model never saw)
export const HELD_OUT_CARS = 549;
// apps/api/app/data/health_model.json: test_results.no_reading.linear.coverage (0.809)
export const HELD_OUT_COVERAGE_PCT = 81;
// apps/api/app/data/health_model.json: test_results.with_reading.model_plus_learned_reading.mean_abs_error
export const ERROR_WITH_READING = 1.69;
// apps/api/app/data/health_model.json: test_results.no_reading.linear.mean_abs_error
export const ERROR_NO_READING = 2.22;
// TECH_PLAN rule 11: the label every held-out figure carries until a locked US test exists.
export const HELD_OUT_LABEL =
  "549 held-out cars from Czechia, Slovakia and Poland";
// docs/ml/reports/linear.json dev_test.mean_abs_error_ci (95% bootstrap, 1,000 resamples)
export const ERROR_NO_READING_CI = [2.04, 2.41] as const;
// docs/ml/reports/linear_reading.json dev_test.mean_abs_error_ci
export const ERROR_WITH_READING_CI = [1.54, 1.82] as const;
// apps/api/app/health_model.py: the ranges are 80% ranges (Z80)
export const RANGE_TARGET_PCT = 80;
// Data plan step 1, 17 Dec 2026: 344 passed in `.venv/bin/python -m pytest apps/api/tests -q`
// on SQLite (4 skipped: the row-level security test needs PostgreSQL, the ONNX parity and
// Redpanda tests need the scale environment, the Zenodo check needs its raw file) plus 20
// passed in `npm run test:e2e` (Chromium). Skipped tests are not counted.
export const BACKEND_TESTS = 344;
export const BROWSER_TESTS = 20;
export const TESTS_PASSING = 364;

// apps/api/app/forecast.py PRIOR (Geotab study): 22,700+ EVs, 2.3%/yr average,
// about 1.5%/yr mostly AC and 3.0%/yr heavy DC fast charging.
export const GEOTAB_EVS = "22,700";
export const GEOTAB_LOSS_PER_YEAR = 2.3;
export const AC_LOSS_PER_YEAR = 1.5;
export const DC_LOSS_PER_YEAR = 3.0;
export const COMPARE_YEARS = 5;

// apps/api/app/domain.py POLICY.pack_cost_per_kwh (BNEF 2025 average pack price)
export const PACK_COST_PER_KWH = 108;
// apps/api/app/circularity.py CAPACITY: Chevrolet Bolt EV 2020+ pack
export const EXAMPLE_PACK_KWH = 65;
// apps/api/app/circularity.py EMBODIED (IVL 2019): kg CO2e per kWh of capacity
export const EMBODIED_KG_PER_KWH = [61, 106] as const;
// apps/api/app/circularity.py SECOND_LIFE_LEVEL and RETAIL_LEVEL
export const SECOND_LIFE_WINDOW = [70, 80] as const;

export const fmt1 = (x: number) => x.toFixed(1);
