# Turn 7: Model L, remaining life (state-space degradation model)

Read `CLAUDE.md`, `docs/TECH_PLAN.md` (section "Model L"), `docs/data-licences.md` and PROGRESS.md. Branch `semifinal`. Training code and its packages live in `scripts/ml/` and `requirements-ml.txt`. Serving is pure Python from JSON.

## 7.1 Field data (task 4)

`scripts/ml/fetch_field_data.py` downloads into `data/raw/field/` (gitignored, with checksums), for every dataset in TECH_PLAN's Model L table plus the INL/DOE courier-fleet capacity tests (OSTI 1876633):
- Use the public files or APIs; where a dataset needs a form or login, write the exact manual steps in `data/raw/field/README.md`.
- Record each dataset's licence in `docs/data-licences.md` before using it.
- CC BY-NC datasets (TUMFTM, EVBattery) are benchmark-only and never train the shipped model.

`scripts/ml/build_trajectories.py` produces one table: `vehicle_id, dataset, date, km, value, kind (capacity_test | bms | estimated), chemistry, model`. Mark each dataset "tested" or "BMS-only". Record counts per dataset in `docs/ml/trajectories.md`.

## 7.2 Model (task 5)

`apps/api/app/ml/model_l.py` (pure Python serving) and `scripts/ml/train_model_l.py`:
- **State:** a two-state Kalman filter per car (health, ageing rate per year), with process noise on both.
- **Prior:** from Model H (health now, its range) plus the typical ageing rate and its spread for the car's model or chemistry, from the trajectory table.
- **Observation noise per reading kind,** learned with OKF (`Optimized-Kalman-Filter`) on labelled trajectories only (rule 1). BMS and estimated datasets shape only the prior spread of ageing rates.
- **Usage adjuster:** a LightGBM model on fast-charging share, miles a year and climate adjusts the prior rate. Export its trees to JSON and serve them with a pure-Python tree walker. It is kept only if it passes rule 9.
- **Outputs:**
  - years and miles to 80% and 70%, each with a range;
  - route probabilities (retail, disclose, second life);
  - "readings span" and "evidence weight".
  - Next to every remaining-life number, the note: "noise learned from N labelled vehicles".

## 7.3 Testing

`scripts/ml/evaluate_model_l.py`:
- held-out by vehicle: hide each car's last reading and predict it from earlier ones;
- report error and coverage with bootstrap CIs, plus years-to-80% coverage where the crossing is observed;
- compare against the three baselines (fleet-average slope, today's Bayesian line, a per-car straight line);
- apply rule 9.

Write `docs/ml/reports/model_l.json` and update `model_registry.json`.

**If it passes rule 9:**
- Model L replaces the forecast crossing times in the vehicle page, buyer report, PDF, circularity planner and agent `life` node.
- The demo fleet tests are updated with reasons.

**If it doesn't pass:**
- It is registered as a challenger, shown on the Technology page with its real results.
- The forecast stays in use (rule 12).

## 7.4 Knee research track

`scripts/ml/research/knee_benchmark.py`:
- runs Microsoft BatteryML baselines and a PBT/BatteryLife-based knee prior on the lab data;
- writes `docs/ml/reports/knee_research.json`.

It enters Model L only if it improves held-out error on the field data. Mark it research in the registry either way.

## Tests

- Kalman update maths against a hand-computed case.
- A noisy reading moves the estimate less than a clean one.
- A replacement pack restarts the state.
- Tree-walker parity with LightGBM predictions on fixtures.
- The licence guard.
- Serving needs no numpy (import test in a clean environment).

## Acceptance

- [ ] All suites pass, and the report is generated from a real run.
- [ ] Commits on `semifinal`. PROGRESS.md updated.
