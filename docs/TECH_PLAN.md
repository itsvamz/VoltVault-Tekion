# VoltVault technology plan

Three trained models answer the three questions in the problem statement: battery health, remaining life and fair trade-in price. A LangChain / LangGraph agent ties them into one appraisal that a person approves. Every model is trained on real data and tested on cars it has never seen. A model ships only if it beats the simpler one already in use. Tekion data flows in through a data platform built to handle many dealers, and approved appraisals flow back into Tekion.

As of 14 Dec 2026. The app's `/technology` page (`apps/web/src/TechPlan.tsx`) shows the same plan.

## The three models

| Use case | Model | Trained on (real data) | Output | Status |
| --- | --- | --- | --- | --- |
| Battery health | **H: quantile health model**, with a hierarchical Bayesian challenger | Baseline: 2,742 used EVs with independent battery tests (Zenodo). Challengers: make, model and chemistry from the original Zenodo record if it has them, otherwise Tekion service tests | Health % with an 80% range (90% for pricing) | Baseline trained and live (linear + conformal). Data check done: the original record has no make or model, so the challengers train on the available features until Tekion VIN-linked tests arrive. |
| Remaining life | **L: state-space degradation model** (Kalman filter with learned noise) | Field data with real capacity tests (9-vehicle commercial fleet); other field sets for the spread of ageing rates only; Tekion repeat tests | Years and miles to 80% and 70%, with ranges | To build. Today's version is a Bayesian line with no real-data validation. |
| Fair trade-in price | **P: hedonic trade-in value model** | Tekion trade-ins (actual cash value and wholesale disposal price) joined to VoltVault health readings | Battery adjustment to trade-in value; 90% offer range | To build. Today's version is a rule (pack kWh × $/kWh). |
| All three | **Appraisal agent** (LangGraph on LangChain) | No training; calls H, L and P as tools | Drafted offer and explanation; a person approves | To build |

## Where the health model stands today

The health baseline is trained and live. It is a linear regression on age, odometer and pack-size band, with conformal ranges calibrated separately for each age group, plus a learned correction for dashboard (BMS) readings. Code:
- training: `scripts/train_health_model.py` (runs in about 5 s, deterministic);
- serving: `apps/api/app/health_model.py`;
- results: `apps/api/app/data/health_model.json`.

Results on 549 held-out cars, 80% range target:

| Model | Average error (points) | Coverage of the 80% range | Range width (points) |
| --- | --- | --- | --- |
| Fleet-average curve | 3.75 | 90% | 14.6 |
| Age bins | 2.61 | 81% | 7.9 |
| **Linear, no reading (in use)** | **2.22** | **81%** | **7.1** |
| Gradient boosting, no reading | 2.21 | 81% | 7.3 |
| Previous app version, with reading | 2.10 | 79% | 6.3 |
| **Linear + learned reading correction (in use)** | **1.69** | **77%** | **4.8** |

Coverage by age group, 80% target:

| Age group (years) | Test cars | No reading | With reading |
| --- | --- | --- | --- |
| 0–3 | 62 | 85% | **71%** |
| 3–4 | 133 | 86% | **73%** |
| 4–5 | 148 | 81% | 78% |
| 5–7 | 182 | **74%** | 80% |
| 7+ | 24 | 92% | 88% |

**What these numbers do and don't show:**
- **Age and mileage explain most of it.** Age bins alone reach 2.61 points of error, and gradient boosting gained nothing over linear. Better health accuracy has to come from new information (model, chemistry, readings, usage), not a more complex model on the same inputs.
- **The ranges miss their target in three places.** With a reading, coverage is 77% overall and 71–73% for cars under 4 years. Without a reading, the 5–7 year group is at 74%.
- **Small groups are noise.** With 24 cars, a coverage figure is uncertain by about ±15 points. The 7+ year numbers prove nothing yet.
- **Not validated on US cars.** The data comes from Czechia, Slovakia and Poland.
- **The label has its own error.** The target is an Aviloo battery test, not a teardown, so its error is a floor on the accuracy we can prove. Aviloo sells a full-discharge test (PREMIUM) and a three-minute one (FLASH) that it rates at about ±3% against the full test. The Zenodo record does not say which produced these labels (checked 17 Dec 2026), so assume the label error may be that large until the authors answer.
- **The test cars are no longer untouched.** These 549 cars were used to choose linear over gradient boosting, so they now count as development data. The clean test is the US set (rule 6).
- **The data is thin on features.** Our processed copy has six columns: test date, age, odometer, battery test result, BMS reading and capacity band. It has no make, model, chemistry or climate.

## Is it practical?

Yes, but each part arrives at a different speed. Engineering isn't the hard part. Two things set the pace: Tekion's approval, and how many battery measurements dealers capture.

| Part | Practical now? | What sets the pace |
| --- | --- | --- |
| Model H challengers, evaluation harness | Yes | Engineering time only; public data is in hand |
| Appraisal agent (LangGraph + LangChain) | Yes | Engineering time only; it calls the models that exist today |
| Data platform, pilot size | Yes | Engineering time; managed cloud services |
| Live Tekion feeds | After approval | APC partner approval and the signed data agreement |
| Model H validated on US cars | After the pilot | About 200 diagnostic tests on US cars at pilot dealers |
| Model L on real trajectories | Partly now | Public field data has few cars (7, 9 and 300 vehicles), and chemistries differ from US fleets. Repeat Tekion tests come 6–12 months apart, so US trajectories take a year or more to build up |
| Model P learned from trade-ins | Last | 300+ trade-ins whose battery was measured, and 50 per model for model-specific effects. Until then, the rule-based adjustment stays, clearly labelled |

**Practical risks to manage:**
- **Dealers must measure batteries.** If health isn't captured at trade-in and service, Models L and P don't get labels. Capture has to be fast enough to happen on every EV.
- **Repair-order notes are messy.** Extraction must be measured before it feeds training (see "Battery results inside repair orders").
- **Hosting changes.** The models and data platform run outside Vercel, which adds a cloud account and running costs. The web app can stay on Vercel.

## Robustness rules (apply to H, L and P)

**Data**
1. **Independent target.** Train on a measured capacity test or a real sale price, never on the car's own BMS number. A BMS reading is an input, with learned bias and noise.
   - Every reading carries a method: `independent_test`, `measured_capacity`, `bms_estimate` or `unknown` (`apps/api/app/measurement.py`). Only the first two can be a label, count towards the 200 US tests, or make a trade-in "measured".
   - A dealer tool report counts as `bms_estimate` until Tekion's documentation says how the tool works. Most tools repeat the car's own BMS value.
   - Only tests on the original pack count. A test after a pack replacement says nothing about the car's age, so it is left out.
   - A row uses only facts dated on or before its test or sale. Mileage comes from the test's own record, else the latest value in the 90 days before.
2. **Split by car.** No car appears in more than one split. Data from a car's repeat visits stays together, also when the visits are at different dealers: a car is known by one keyed hash of its VIN (`CAR_KEY_SECRET`).
3. **Licences checked before use.** Record each dataset's licence in `docs/data-licences.md`. Non-commercial data (CC BY-NC) is for research only and never trains a shipped model.
4. **Training domain stored.** Every model stores its training range: ages, mileage, markets, models. Outside that range, the app falls back to the prior and says so.

**Evaluation**

5. **Repeat cross-validation, grouped by car**, for development: 5 folds × 3 repeats. Every metric is reported with a 95% bootstrap confidence interval.
6. **A locked final test set, opened once per release.** It is never used to choose between models.
   - The Zenodo test split (seed `20261204`) has already been used to choose a model, so it now counts as development data.
   - The locked set is the first 200+ US cars with an independent or measured capacity test (rule 1) from Tekion service.
   - Each later quarter's new tested cars form the next locked set.
7. **External validation before any claim to US dealers**: at least 200 US cars with diagnostic capacity tests from Tekion service. That's enough to know coverage within about ±6 points.
8. **Baselines in every report**: the fleet-average curve, age bins, linear regression and the model in use.
9. **Selection rule.** A new model replaces the current one only if all three hold:
   - its average error is at least 5% lower, and the confidence interval of the improvement excludes zero;
   - its range is no wider;
   - coverage is no lower overall, and no lower in any age group with 100+ test cars;
   - smaller age groups are reported with confidence intervals, and none may drop by more than 5 points.

   **Proposed replacement (17 Dec 2026), in force only once both team members agree.** The scripts still apply the rule above.
   - Average error at least 5% lower, and the confidence interval of the improvement excludes zero.
   - Range no wider.
   - Coverage within 3 points of the target overall, and within 5 points in every age group with 100+ test cars.
   - Model L is judged on coverage and interval score instead of average error, because its known fault is ranges that are too narrow.

   Why: the rule above rejects a better model for any loss of coverage, even 0.2 points, which is smaller than the chance variation between two test samples. The target is what the range promises, so closeness to the target is the fairer test. It must be agreed before step 3 scores any model with it.
10. **Coverage target by use.** Health and life displays use 80% ranges. Pricing uses **90% ranges**, because money decisions care about the low tail. Report coverage overall and per age group.

**Honesty**

11. **Held-out numbers only.** The UI's "How?" panels and the Sources page quote held-out results, never training accuracy. Until the US locked test exists, they quote the European development test and label it as such ("549 held-out cars from Czechia, Slovakia and Poland").
12. **Failures are reported.** A model that loses the selection rule is still listed in the results, as gradient boosting is today.
13. **Tests stay green.** All 426 backend tests and 20 browser tests pass (data plan steps 1 to 6 and 10, 17 Dec 2026, SQLite; 11 skipped there: 9 that need a training database or numpy, the PostgreSQL-only row-level security test and the Redpanda round trip). The training-database tests pass on a throwaway Neon database, and GitHub runs the suite on SQLite and on PostgreSQL 16:

    ```
    .venv/bin/python -m pytest -q apps/api/tests
    npx playwright test
    ```

## Model H: battery health

**Output:** health % today, with an 80% range for display and a 90% range for pricing.

**Inputs:**

| Input | Source | Required |
| --- | --- | --- |
| Age, odometer | VIN decode, dealer record | Yes |
| Make, model, pack kWh, chemistry (NMC or LFP) | NHTSA vPIC, EPA | Yes |
| Dashboard (BMS) health reading | Photo or OBD tool, read by OCR | Optional |
| Diagnostic capacity test | Tekion service | Optional; also used as a label |
| Climate region | ZIP code | Optional |

**Before building the challengers, check the data.** Both challengers need make, model and chemistry, and our processed Zenodo copy has none of them (see the caveats above).
- Check whether the original Zenodo record has make and model.
- If it does, add them to the processed copy and derive chemistry from make, model and year.
- If it doesn't, the challengers wait for Tekion service tests, which carry the VIN.

**Data check result (14 Dec 2026):** the original file has 15 columns and no make, model or chemistry (`docs/ml/zenodo-columns.md`). The challengers therefore train on the available features (age, odometer, pack-size band, registration year, BMS reading) until Tekion VIN-linked service tests arrive.

**Models, in order:**

| Role | Model | Stack | Why |
| --- | --- | --- | --- |
| Baseline (in use) | Linear regression + conformal ranges per age group | Pure Python | Simple, monotonic, already beats age bins |
| Challenger 1 | Quantile LightGBM, conformal ranges. Trains on the available features now; model, chemistry and climate features once Tekion VIN-linked tests arrive | [LightGBM](https://github.com/microsoft/LightGBM), [MAPIE](https://github.com/scikit-learn-contrib/MAPIE) | Uses information the baseline lacks; monotonic constraints on age and mileage |
| Challenger 2 | Hierarchical Bayesian model: model → make → fleet. Trains on the available features (pack-size band → fleet) now; model and make levels once Tekion VIN-linked tests arrive | [PyMC](https://github.com/pymc-devs/pymc) | Rare models borrow strength from their make; honest ranges for small groups |
| Reading correction | Kalman filter with learned noise settings | [Optimized Kalman Filter](https://pypi.org/project/Optimized-Kalman-Filter) | Combines the model's estimate with the BMS reading. Today this is a learned bias (−0.7) and noise (2.6); OKF generalises it per make. |

**Training data:**

| Dataset | Size | Licence | Use |
| --- | --- | --- | --- |
| [Used-EV state-of-health tests, Zenodo](https://doi.org/10.5281/zenodo.22643868) | 2,742 cars, Aviloo test + BMS value; no make or model in our copy | CC BY 4.0 | Training, calibration, development testing |
| Tekion service capacity tests | Grows with each service visit; VIN gives make, model and chemistry | Dealer data agreement | Locked US test (rules 6 and 7), then training |

**Turn 9 result (15 Dec 2026):** all six challengers lost rule 9, so the linear model and its reading correction stay in use, and nothing changes in the forecast prior, the agent or drift monitoring.
- Quantile LightGBM, with and without the reading: lower error, but coverage lower by 0.2 to 1.6 points.
- Hierarchical Bayesian (fleet, powertrain, pack band): under 5% better; ranges wider.
- Reading correction per pack band or per age group: lower error, but coverage lower at 3 to 5 years.
- The 0–4 year with-reading gap is not closed. In 5×3 cross-validation the model in use covers 0–3 at 79.9% and 3–4 at 81.0%, so the 71–73% mostly belongs to the 549-car split. On that split the 3–4 group's 95% interval (64.8% to 79.8%) still misses 80%.
- The locked US test stands at 0 of 200 (`docs/ml/reports/h_challengers.json`, `scripts/ml/locked_test.py`).

**Ship when:**
- the challenger passes rule 9 against the linear baseline;
- the 0–4 year with-reading coverage gap is closed or explained;
- US validation (rule 7) is done before accuracy is quoted to dealers.

**Next version (approved plan, step 3).** One model reads age, mileage, pack band and the BMS reading together, instead of a correction added afterwards: quantile LightGBM under 7 years, the model in use from 7 years (`scripts/ml/train_h_hybrid.py`).
- **No registration year.** With the age, it gives away the test date, and all the tests were done in about two years. Moving it on by one year cut the coverage of a model that uses it from 81.7% to 73.3% (`docs/ml/reports/h_app_path.json`).
- **In the app,** the forecast takes over the model's range as one observation that moves the prior exactly that far, so age, mileage and the reading are never counted twice.
- **Judged by rule 9, it stays a challenger.** In cross-validation its error is 14% lower (1.363 against 1.587) and its range narrower, but its coverage is 80.0% against 80.4%. The app switches to it only when a training run passes the rule in force.
- **From 7 years** the forecast asks for a measured capacity test when the car has none, because only 111 of the 2,742 cars are that old.

## Model L: remaining life

**Output:** years and miles until health reaches 80% and 70%, each with a range; also the route (retail, second life or recycle).

**Why a new model is needed.** Today's "ageing rate" comes from comparing cars of different ages at one point in time. That mixes ageing with differences between model years, so it cannot predict how one car will age. Remaining life must be learned from cars measured repeatedly over time.

**Inputs:**

| Input | Source | Required |
| --- | --- | --- |
| Repeat health readings with dates | VoltVault readings, Tekion service | At least 2. The model leans on its prior until the readings span about 2 years (see the note below) |
| Odometer at each reading | Tekion service | Yes |
| Health estimate today | Model H | Yes (the prior) |
| Fast-charging share, miles a year, climate | Connected-car API, ZIP code | Optional |

**How much data a per-car slope needs:**
- Readings carry about 2.6 points of noise. Three readings spread over 6 months pin a car's ageing rate only to about ±7 points a year, but real ageing is about 1–2 points a year. That's noise, not a trend.
- Readings over about 2 years, or lab-grade tests with about 1 point of noise, are needed before a car's own slope carries real weight.
- The state-space model handles this on its own, because each reading moves the estimate only as much as its noise allows.
- **Code change needed:** the live app calls a trend trustworthy after 3 dates over 6 months (`domain.py`, `remaining_life()`). That rule overstates confidence and should be tightened to match.

**Model:** a state-space model that tracks two hidden values per car: health and its ageing rate.
- Each reading updates both, weighted by that reading's learned noise.
- The prior for a new car comes from Model H, plus the typical ageing rate for its model.
- The noise settings are learned with [OKF](https://pypi.org/project/Optimized-Kalman-Filter), only on trajectories that have real capacity tests (rule 1).
- Datasets with BMS values or capacity estimated from charging data shape the prior spread of ageing rates, never the labels.
- A LightGBM model on usage features (fast-charging share, climate, miles a year) adjusts the prior ageing rate. It is kept only if it passes rule 9.

**Training data (real field data, multi-year):**

| Dataset | What it has | Real capacity tests? | Licence | Use |
| --- | --- | --- | --- | --- |
| [BEVs in commercial fleets](https://publications.rwth-aachen.de/record/979878/) (RWTH-2024-01907; [paper](https://www.sciencedirect.com/science/article/pii/S2352152X24006145)) | 9 vehicles, ~3 years, 1-second data, periodic dynamometer capacity tests | **Yes** | CC BY 4.0, open access; cleared to train (docs/data-licences.md) | The only labelled trajectories: learning noise and testing |
| [TUMFTM electric-vehicle UDS dataset](https://github.com/tumftm/electric-vehicle-uds-dataset) | 7 production cars (VW ID.3, CUPRA Born), multiple years, 72,000+ km | BMS values; check | Check before use | Ageing-rate spread; the BMS-reading model |
| [300 mass-produced vehicles, IEEE DataPort](https://ieee-dataport.org/documents/real-world-battery-dataset-comprising-operational-data-battery-packs-300-mass-produced) | 300 vehicles, 104,621 charge cycles, 30M+ km | Estimated from charging data; check | Check terms | Ageing-rate spread |
| [Changan field data (Nature Communications)](https://www.nature.com/articles/s41467-025-56485-7) | Field data from production EVs | Check | Check terms | Ageing-rate spread |
| [EVBattery](https://arxiv.org/pdf/2201.12358) | Hundreds of EVs, several years | Check | CC BY-NC-SA: **research only** | Benchmark only; never trains a shipped model |
| Tekion repeat service tests | US cars, repeat visits | Yes, when a diagnostic tool is used | Dealer data agreement | Locked US test, then training |

Only 9 vehicles have real capacity tests today, so Model L's noise settings rest on very little labelled data until Tekion repeat tests build up. Report this next to every remaining-life number.

**How it's tested:**
- On held-out vehicles, hide each car's last reading and predict it from earlier readings; report error and coverage.
- Compare against three baselines: the fleet-average slope, today's Bayesian line and a per-car straight line.
- Every claim about years left must come from this real-data test, not the synthetic demo fleet.

**Research track, not a build step:** the capacity "knee" (the late-life drop) from lab-cell foundation models, [PBT](https://github.com/Ruifeng-Tan/PBT) and [BatteryLife](https://github.com/Ruifeng-Tan/BatteryLife) (990 lab batteries). Lab cells are cycled under controlled conditions, not driven on roads. A knee prior can enter Model L only after it improves held-out error on the real field data above. [Microsoft BatteryML](https://github.com/microsoft/BatteryML) supplies the standard remaining-life baselines for that comparison.

**Ship when:**
- the model beats all three baselines on held-out vehicles (rule 9);
- years-to-80% coverage is within 5 points of target;
- the model is validated on Tekion repeat readings.

**Watch item (decided 15 Dec 2026):** the forecast's ranges may be too narrow on real repeat tests. On the RWTH held-out test (9 cars, 2014 to 2016 European fleet; `docs/ml/reports/model_l.json`), the forecast in use put 4 of 9 hidden tests inside its 80% range (95% Wilson interval 18.9% to 73.3%); Model L put 7 of 9 (45.3% to 93.7%). Nine cars cannot support a model change (rule 9 and the small-group rule), so nothing changes now. Re-check when the drift monitor has 200 real diagnostic tests. Widening the ranges needs a plan change recorded here.

**Version 2 (approved plan, step 4, 17 Dec 2026).** Same two-state filter, with these changes:
- It starts from Model H's estimate and range. Health today and wear rate are correlated: a car below average today has probably worn faster.
- The wear rate and how much it differs between cars come from a PyMC regression on the 1,645 training cars by pack band (`scripts/ml/train_wear_rate.py`): 0.4 to 0.7 points a year, against 5.34 from 9 cars in version 1.
- Only the test noise is learned from the 9 repeat-test cars. Each car's wear rate is held constant, because in version 1 leaving one car out moved the learned wander from 0.002 to 57.
- Result on the 9 cars: error 3.26 against 4.38 for the line, 7 of 9 hidden tests inside the range against 4, interval score 17.3 against 27.1. It fails rule 9: the range is wider (12.9 against 5.9) and the improvement's interval includes zero. So the line stays in use.
- The chance of staying above 80% and 70% by month is in the app now, from the method in use, with its 4 of 9 result beside it.

## Model P: fair trade-in price

**Output:** the value of one health point for this car, the battery adjustment and a 90% offer range.

**The target is trade-in value, not retail price.** The problem statement asks for a fair trade-in price. A model trained on retail sale prices learns retail value, which is trade-in value plus reconditioning and margin. Model P learns from what the dealer actually paid and received for traded EVs:
- the **actual cash value (ACV)** booked at trade-in;
- the **wholesale or auction price** when the dealer disposes of the car;
- the **retail sale price minus reconditioning cost**, as a cross-check only.

**The data problem, stated plainly.** No public dataset pairs used-EV prices with measured battery health; we searched. The health effect on value can only be learned from trade-ins where health was measured. So Model P is trained on Tekion trade-in and deal records joined to VoltVault readings, and it needs enough of them first.

**Inputs:**

| Input | Source |
| --- | --- |
| ACV at trade-in, wholesale disposal price, retail price, reconditioning cost, dates | Tekion deal and inventory records |
| Year, make, model, trim, mileage, region | Tekion record, VIN decode |
| Measured health at trade-in | An independent or measured capacity test on that car in the 90 days up to the trade, never after it (Model H's estimate with its range when there is no reading) |
| Pack kWh | EPA |

**Model:**
- A hedonic regression: log trade-in value on age, mileage, model, region, month and health.
- The health term gives the value of one health point.
- Fitted with [statsmodels](https://github.com/statsmodels/statsmodels), so each coefficient and its uncertainty are readable.
- A LightGBM challenger tests for non-linear effects, such as a steeper drop near the warranty threshold.
- Where health is a model estimate rather than a measurement, the errors-in-variables bias is corrected using Model H's range.
- The offer uses the 90% range (rule 10). Thin evidence widens it and adds a discount.

**Selection bias.** Dealers tend to measure batteries on cars they're unsure about, so measured cars aren't typical. Two fixes:
- **Pilot policy:** measure every EV trade-in at pilot dealers.
- **Weighting:** reweight the measured cars by how likely each car was to be measured, given age, mileage and model. Report results with and without the weighting.

**Data volume:**
- At least **300 trade-ins with measured health** before a pooled health effect (value per point per kWh) is used.
- At least **50 per model** before a model-specific effect is used. Below that, the model uses the pooled effect.
- **Code change needed:** the current calibration code switches at 30 sales; raise it to these thresholds.

**Until then (in use):**
- Value of one point = pack kWh × replacement cost per kWh ÷ 100.
- Use the **retail replacement cost** per kWh, not BNEF's $108/kWh pack price, which understates what a buyer would pay. Source replacement cost per model from dealer service quotes.

**The rule in use since step 5 (17 Dec 2026, `forecast-pricing-v3`).** Battery adjustment = value of lost capacity + (chance of falling below 70% within 3 years and outside warranty × pack replacement cost), minus the same for a typical car.
- The same loss is never priced twice: capacity counts only down to 70%, and the risk term is the pack cost beyond that. A rate learned from real sales gets no risk term.
- The chance comes from the life method in use. Only a warranty verified for the car counts, up to its time, mileage and capacity floor.
- Replacement cost: no manufacturer price was found for the packs in the app, and published estimates for one model differ by two to three times. The $108 per kWh default stays, labelled a lower bound, until a dealer enters a quote with its source.
- Decisions saved under the earlier rule still recompute with that rule.

**How it's tested:**
- Hold out the latest 3 months of trade-ins (a time split).
- Check that the health coefficient's sign and size stay stable across splits.
- Compare error against the rule-based adjustment.

**Ship when:**
- the health coefficient is stable across time splits, and its confidence interval excludes zero;
- error on held-out trade-in values beats the rule;
- 90% offer-range coverage is within 5 points of target.

**Avoid double counting.** The "typical car" line is already specific to the car's mileage. Do not apply a separate mileage discount for battery wear.

**Status (Turn 8, 15 Dec 2026):** the pipeline runs end to end (`scripts/ml/run_model_p.sh`) on consented Tekion trade-ins in the clean tables. Model P: 0 of 300 measured trade-ins, so it is not fitted and the rule stays in use. The 300/50 thresholds gate both the market calibration and Model P.

**Car value reference (data plan step 10, 17 Dec 2026): tested, not shown.** LightGBM quantiles on the log of the asking price, against a statsmodels regression, on used-EV adverts (dataset `adverts-ev`). It would only ever be a reference beside the manager's own starting value, never an input to an offer. It is judged by rule 9 with the regression in the place of the model in use. It fails on coverage, so nothing is shown. Before a later version is shown it also needs prices from the dealer's own country and a recent date: prices learned in 2023 were 22.3% too high in 2025.

**Battery value from adverts: the one retry is done.** The first try used the range each advert states and found nothing. The retry compares pack sizes inside one model and finds 0.36% more price for 1% more capacity (90% interval 0.25 to 0.53). It is evidence that the $108 per kWh rule is a lower bound. It does not change the rule, because it measures new-pack size, asking prices and partly the trim, not capacity lost with age.

## Appraisal agent: LangChain and LangGraph

**Role:** turn the three models into one appraisal that a person approves. The agent does not compute numbers.

**Built with:**
- [LangGraph](https://github.com/langchain-ai/langgraph) for the stateful workflow and the human approval step;
- [LangChain](https://github.com/langchain-ai/langchain) for tool definitions, model calls and the repair-order extraction.

**Why LangGraph, when the steps run in a fixed order.** A plain function could call H, L and P in sequence. LangGraph is here for three other reasons:
- **Durable pause:** an appraisal can wait hours for a manager's approval. The checkpoint survives restarts, and the run resumes exactly where it stopped.
- **Branches:** a missing reading leads to a capture request. An out-of-range car falls back to the prior. A rejected offer leads to an edit and a re-run.
- **Tracing:** every step's inputs and outputs are recorded for the audit trail.

The LLM is used only for drafting text and extracting data from notes, never for numbers.

**Graph:**
1. **Gather:** pull the VIN decode, the Tekion record and the readings.
2. **Read screen (optional):** read the photo with Qwen3-VL via [Ollama](https://github.com/ollama/ollama), with [Tesseract.js](https://github.com/naptha/tesseract.js) as the fallback. A technician confirms the value; a charge-level number is rejected as health. Qwen3-VL needs a GPU server, which has a running cost. Tesseract.js runs in the browser at no cost, so it is the default in the pilot.
3. **Health:** call Model H.
4. **Life:** call Model L with Model H's output as its prior.
5. **Price:** call Model P.
6. **Explain:** draft the offer explanation from the tool outputs.
7. **Approve:** a person accepts, edits or rejects, and the reason is recorded.
8. **Send:** post to Tekion only after approval.

**Rules:**
- **No LLM in the number path.** Every number comes from a call to H, L or P, and the LLM drafts text only. A test checks that each number in the explanation matches a tool output.
- **No false claims about the source.** A draft that says Model P priced the car when the rule did (or the reverse), says the fleet prior was used for a car inside the training range, or quotes internal field names falls back to the template. Added 15 Dec 2026 after a real qwen3-vl 2B draft on EV-2508 passed the number check while saying Model P set the price.
- **A person approves every offer** before it reaches Tekion.
- **Every run is traced:** inputs, tool calls, model versions, approver and timestamp.

## Tekion data platform

Tekion data trains all three models, and VoltVault's appraisals flow back into Tekion. The platform has to work for many dealers at once, and it can't break as data volume grows.

### What Tekion offers, and what we don't know yet

- **Access:** Tekion's [Automotive Partner Cloud (APC)](https://tekion.com/products/apc) gives approved partners access to dealership data through APIs and webhooks. Its Systems Integration Program also uses FTP feeds.
- **Approval:** access requires Tekion's approval and a signed licence and data-sharing agreement.
- **Not public:** endpoint paths, webhook event names, payload formats and rate limits sit behind the partner documentation. This plan does not guess them. Every Tekion-specific field below is mapped once that documentation is available.

The repo already has the two ends of this connection:
- **In:** manual CSV import of inventory and closed-deal reports, with loose column matching. Rows missing a VIN, year, make, model, odometer or value are reported, not guessed.
- **Out:** a versioned `voltvault.battery-appraisal.v1` payload kept in a per-dealer outbox, posted to APC only when credentials are set.

See `docs/integration-boundaries.md` and `apps/api/app/adapters/tekion.py`. The platform below replaces the CSV import with streaming and bulk feeds and keeps the outbox.

### Architecture

```mermaid
flowchart LR
  subgraph Tekion["Tekion (APC)"]
    WH[Webhooks<br/>deals, service ROs, inventory]
    API[APIs<br/>backfill + nightly reconcile]
    APCIN[Appraisal write-back]
  end
  subgraph Ingest
    RX[Webhook receiver<br/>verify, store, ack]
    W[Worker<br/>EV filter, mapping, dedupe]
  end
  subgraph Store["Postgres (pilot) / lakehouse (scale)"]
    B[Raw events]
    S[Clean tables<br/>data contracts]
  end
  subgraph ML["Nightly jobs"]
    TR[Train + test H, L, P]
    MON[Drift check]
  end
  subgraph Serve
    MS[Model service]
    AG[LangGraph agent]
    APP[VoltVault app]
    OB[(Outbox)]
  end
  WH --> RX --> B
  API --> W
  B --> W --> S --> TR --> MS
  S --> MON
  MS --> AG --> APP
  APP -->|approved appraisal| OB --> APCIN
  APCIN -.->|trade-in sold: value| WH
```

The loop at the bottom is what makes the system learn:
1. An approved appraisal goes to Tekion.
2. When the traded car is sold or wholesaled, that value comes back.
3. That value becomes a training label for Model P.
4. Each service visit with a battery test does the same for Models H and L.

### Layers and tools

The pilot uses as few systems as possible. Every pilot piece maps one-to-one onto a scale piece, and the data contracts stay the same, so scaling swaps engines rather than rewriting the pipeline.

| Layer | Pilot (1–20 dealers) | Scale (hundreds of dealers) | Move when |
| --- | --- | --- | --- |
| Webhook receiver | FastAPI endpoint: verify the signature, write the raw event to Postgres, return 200 | Same, autoscaled containers | Always the same |
| Queue | The raw events table, processed by one worker with `SELECT … FOR UPDATE SKIP LOCKED` | [Apache Kafka](https://github.com/apache/kafka) or Amazon SQS | Worker lag above 5 minutes at peak |
| Backfill and reconcile | Worker jobs paging APC APIs within published rate limits | Same, parallel per dealer | Always the same |
| Storage | Postgres: raw events + clean tables; raw events copied nightly to S3 | S3 + [Apache Iceberg](https://github.com/apache/iceberg), queried with [Spark](https://github.com/apache/spark) or [Trino](https://github.com/trinodb/trino); Postgres keeps only what the app shows | Training queries slow down the app database |
| Transforms and data tests | Python mapping code with tests in `apps/api/tests` | [dbt](https://github.com/dbt-labs/dbt-core) with dbt tests | More than about 20 clean tables, or analysts join |
| Scheduling | Scheduled container jobs (cron) | [Apache Airflow](https://github.com/apache/airflow) | More than about 10 jobs with dependencies |
| Model versions | Model files in git plus a JSON test report, as today | [MLflow](https://github.com/mlflow/mlflow) registry | Several models retrained on a schedule |
| Model serving | Pure-Python models inside the API (JSON coefficients) | FastAPI + [ONNX Runtime](https://github.com/microsoft/onnxruntime) service; batch scoring for whole inventories | A model that can't be exported to JSON (LightGBM trees and PyMC posterior summaries already are) |
| Drift monitoring | A nightly job comparing predictions with confirmed tests; email alert | [Evidently](https://github.com/evidentlyai/evidently) reports | Many models and dealers |
| Write-back | Outbox table + worker: retries with backoff, one idempotency key per appraisal version | Same | Always the same |

**Pilot footprint:**
- one Postgres database;
- one API service;
- one worker;
- one S3 bucket;
- scheduled jobs.

At pilot volume, EV-only events are small: a few thousand a day across 20 dealers, under the sizing assumptions below. Postgres handles that easily.

### Data contracts

Each source maps into these tables. Every row carries `dealer_id`, `source`, `received_at`, and the raw event's ID for tracing.

| Table | Key fields | Feeds |
| --- | --- | --- |
| `vehicles` | VIN, year, make, model, trim, pack kWh, chemistry, in-service date | All three models |
| `odometer_events` | VIN, date, km, source | H, L |
| `battery_readings` | VIN, date, value, kind (tool report, technician note), method, pack, confirmed by, repair order ID | H (labels by method only, rule 1), L |
| `service_visits` | Dealer, repair order ID, VIN, date, operation codes, pack replaced, extracted battery result | H, L |
| `deals` | Dealer, deal ID, VIN, date, trade-in ACV, trade allowance, reconditioning cost, disposal price, retail or wholesale | P |
| `appraisals` | Appraisal ID, VIN, model versions, inputs, offer range, approver, outcome | P labels, audit |
| `data_consent` | Dealer, scope (own use, pooled training), signed date | Training filters |

A row is checked against `platform/contracts.py` before it is stored. A row that fails goes to the dealer's error list with the reason. Schema changes are Alembic migrations in `apps/api/migrations/versions/`.

### Where data lives (approved plan, built in steps 2 to 12)

| Data | Home | Rule |
| --- | --- | --- |
| Dealer records | App database (Postgres) | The system of record. Training has no access to it; consented rows are exported |
| Training rows | A separate ML database: one health-test table and one price table for open data and Tekion data alike | Every model names the dataset version it was trained on |
| Original files, photos, backups | Private object storage, filed by checksum | A dataset is never rebuilt from a file on someone's laptop |
| Full listing history | Iceberg tables on the same object storage | Only used-EV rows go to Postgres |

Built so far (step 2, 17 Dec 2026): the ML database (Neon, schema `ml`), the originals in Backblaze B2, dataset versions with checksums, and run tracking in MLflow on the same database. Training scripts read dataset versions only. Step 10 (17 Dec 2026) added the full listing tables in Iceberg, with their catalog in the ML database (schema `lake`). The app tables, photos and backups come in steps 7 to 12 (`docs/semifinal/PROGRESS_MODELS.md`).

### Battery results inside repair orders

Battery test results often live in technicians' free-text notes, not in structured fields. A **LangChain structured-extraction step** pulls the test value, unit, tool and date from each note into a candidate reading.

Rules for this step:
- Candidates are **never used as labels** until a person confirms them or they match a diagnostic tool report.
- A charge-level number is rejected as health, the same rule the photo reader follows.
- Extraction precision and recall are measured on 500 hand-labelled repair orders before it runs at scale. Re-check them on a fresh sample every quarter.

### Multi-dealer rules

- **Isolation:** `dealer_id` on every row; row-level security in Postgres; per-dealer partitions in the lakehouse.
- **Consent decides training:** a dealer's data trains a pooled model only if `data_consent` allows pooled training. Otherwise it is used only for that dealer's own calibration.
- **Customer data removed at ingestion:** names, phone numbers, emails and addresses are dropped in the clean layer. VINs are kept, because every join needs them, but access to them is restricted.
- **Deletion requests:** a dealer leaving has their rows (pilot) or partitions (scale) deleted. Models trained on that data are retrained at the next scheduled cycle.

### Sizing

Tekion's real volumes come from the partner documentation, so this sizing is an assumption to check, not a fact.

| Design target | Value |
| --- | --- |
| Dealers | 1,000 |
| Peak events, before the EV filter | 50 events a second |
| History backfill | 5 years per dealer |
| Event-to-app delay | Under 5 minutes |
| Appraisal response | Under 2 s, models only; the agent's text can follow |
| Retraining | Weekly per-dealer calibration; quarterly global models |

Each move from a pilot piece to its scale piece is triggered by the measured condition in the "Move when" column, not by a date.

### The limit is labels, not volume

Most Tekion events contain no battery measurement. Volume of repair orders and deals is easy to handle. The scarce thing is **measured battery health**:
- diagnostic tests for Model H;
- repeat tests on the same car for Model L;
- tests on cars that later sell for Model P.

So the platform's first job is to make each battery test easy to capture and connect, through photo capture, repair-order extraction and the appraisal flow. That pipeline decides how fast the models improve.

## For Tekion's engineers: integration contract

This is how VoltVault behaves as an APC partner. Field names and endpoints are filled in from Tekion's partner documentation. Nothing here assumes them.

### Dealer control and data minimisation
- **The dealer turns it on.** The dealer enables VoltVault in APC and can turn it off at any time. Turning it off stops reads and writes for that dealer within a minute.
- **Narrow scopes:** read inventory, service repair orders and deals; write the appraisal. Nothing else is requested.
- **EV-only storage:** records for non-EVs are dropped at the receiver and never stored. This keeps data small and reduces what a breach could expose.
- **No customer contact data stored:** names, phones, emails and addresses are removed before anything is written to clean tables.

### Load on Tekion
- **Webhooks first.** We poll only for the initial backfill and one nightly reconcile that catches missed events.
- **Rate limits respected.** Backfill and reconcile pull only records changed since the last cursor, stay within APC's published rate limits, and run off-peak for each dealer's time zone.
- **No read amplification.** Each record is fetched once per change and cached; the app never calls Tekion during an appraisal.

### Reliability
| Failure | What happens |
| --- | --- |
| VoltVault is down | Tekion retries webhooks under its own policy; the nightly reconcile fills any gap. The dealer's workflow in Tekion is unaffected. |
| Tekion is down or rate-limits us | The outbox retries with exponential backoff. The appraisal shows "waiting to sync" in VoltVault. No data is lost. |
| A duplicate or out-of-order event | The event ID is stored once (idempotency). Updates apply only if Tekion's modified time is newer. |
| A record that can't be mapped | It goes to a per-dealer error list with the reason. It is never guessed. Dealers and support see the list. |
| A bad model release | Model versions are pinned per release and rolled back with one config change. Every offer records which version produced it. |

- **Response times:** the receiver acknowledges in under 1 second, after one durable write.
- **Targets to agree with Tekion:** event-to-app delay under 5 minutes; write-back within 1 minute of approval; 99.5% monthly availability in the pilot.

### Contract versioning
- The appraisal payload is versioned (`voltvault.battery-appraisal.v1`).
- Changes within a version only add optional fields.
- A breaking change ships as v2, with v1 kept in parallel until Tekion confirms the switch.

### Security
- **Authentication:** OAuth client credentials, with secrets kept in a cloud secrets manager and rotated, never in code.
- **Encryption:** TLS in transit and encryption at rest.
- **Access:** row-level security per dealer; staff access logged.
- **Verification:** webhook signatures verified; requests that fail are rejected and logged.
- **Before general availability:** an external penetration test, and a SOC 2 Type I audit started. We don't claim either today.

### Rollout
1. **Sandbox.** Run against Tekion's partner sandbox until every mapping test passes.
2. **Shadow mode, 1 dealer, 4 weeks.**
   - Read-only: VoltVault computes appraisals but posts nothing.
   - Compare with the dealer's own appraisals and with later sale values.
3. **Write-back, 1 dealer.** Approved appraisals post to Tekion, with a manager approving every one.
4. **Pilot, 5–20 dealers.** Expand only after the reliability targets hold for 4 weeks.
5. **General availability.** Only after the pen test, the locked US test of Model H and Tekion's partner review.

### Observability
Each dealer gets a status view:
- event delay;
- unmapped records;
- outbox backlog;
- last successful sync;
- model versions in use.

Alerts page the on-call engineer when delay or backlog crosses its threshold. A runbook covers the common failures above.

## Shared stack

| Layer | Tool | Role |
| --- | --- | --- |
| API | [FastAPI](https://github.com/fastapi/fastapi) | Serves the app and the models |
| Training | Python, [LightGBM](https://github.com/microsoft/LightGBM), [PyMC](https://github.com/pymc-devs/pymc), [MAPIE](https://github.com/scikit-learn-contrib/MAPIE), [statsmodels](https://github.com/statsmodels/statsmodels), [OKF](https://pypi.org/project/Optimized-Kalman-Filter) | The three models and their ranges |
| Model serving | JSON coefficients or trees; [ONNX Runtime](https://github.com/microsoft/onnxruntime) in a separate service | See the constraint below |
| Agent | [LangGraph](https://github.com/langchain-ai/langgraph), [LangChain](https://github.com/langchain-ai/langchain) | Appraisal workflow with human approval |
| Screen reading | Ollama + Qwen3-VL, Tesseract.js | Reads diagnostic screens |
| Reference data | [NHTSA vPIC](https://vpic.nhtsa.dot.gov/api/), [EPA](https://www.fueleconomy.gov/feg/ws/) | VIN decode, recalls, pack size |
| Connected cars | [Smartcar](https://smartcar.com/docs), [Enode](https://developers.enode.com) | Charge level, odometer, charging sessions (usage features for Model L) |

**Serving constraint.** The Vercel Python function has no numpy, scikit-learn or LightGBM. Each model must ship one of these ways:
- as JSON (coefficients or trees) read by pure-Python code;
- as ONNX in a separate service;
- run offline, with results written to the database.

Do not add numeric packages to the Vercel function.

**Not in the plan:** health from charging-voltage curves (physics-informed models such as [PINN4SOH](https://github.com/wang-fujin/PINN4SOH)). It needs detailed voltage and current curves, which connected-car APIs generally do not expose. Revisit it only if a data source with raw curves is confirmed.

## Production requirements

| Requirement | What it means |
| --- | --- |
| Model version on every offer | Each appraisal stores the versions of H, L and P, the inputs and the ranges used, so any offer can be reproduced |
| Drift monitoring | Each confirmed Tekion test is compared with Model H's prediction. Alert when rolling coverage over the last 200 cars falls below 75%, or average error rises 20% above the locked-test value |
| Scheduled retraining | Retrain quarterly, or when drift fires. The new version must pass the selection rule against the live one before it replaces it |
| Domain guard | Inputs outside the training range fall back to the prior, and the UI says so |
| Data agreements | Written permission from each dealer before Tekion data trains a model; customer details are removed before training |
| Dataset licences | Recorded per dataset; non-commercial data never trains a shipped model |
| Audit trail | The agent's traces, the approver and the reason are kept for every offer sent to Tekion |

## Build order

Three tracks run in parallel. Models and the data platform don't wait on each other, because the models start on public data.

| # | Track | Task | Depends on | Done when |
| --- | --- | --- | --- | --- |
| 1 | Models | Evaluation harness: grouped CV, bootstrap intervals, baseline table | none | One command reports every metric for any candidate model |
| 2 | Models | Data check: does the original Zenodo record have make and model? | none | Columns confirmed; processed copy updated, or challengers moved to wait for Tekion data |
| 3 | Models | Tighten the live app's trend rule and the price threshold (30 → 300 pooled, 50 per model) | none | Tests updated; "How?" panels match |
| 4 | Models | Model L: field datasets downloaded, labels and licences recorded | none | One trajectory table, each dataset marked tested or BMS-only |
| 5 | Models | Model L: state-space model with learned noise | 1, 4 | Beats the three baselines on held-out labelled vehicles |
| 6 | Agent | Appraisal agent (LangGraph + LangChain) on today's models | none | Graph pauses for approval and resumes after restart; number-match test passes |
| 7 | Platform | APC partner application and data-sharing agreement | none | Signed agreement; partner documentation and sandbox access received |
| 8 | Platform | Pilot platform: receiver, raw events table, worker, clean tables, outbox, CSV import moved onto it | none | Today's CSV imports land in the clean tables with tests passing |
| 9 | Platform | APC mapping, backfill, nightly reconcile, dealer status view | 7, 8 | Sandbox mapping tests pass |
| 10 | Platform | Shadow mode at 1 dealer for 4 weeks | 9 | Reliability targets met; appraisal comparison report |
| 11 | Platform | Repair-order battery extraction (LangChain) | 9 | Precision and recall measured on 500 labelled repair orders |
| 12 | Models | Locked US test of Model H; challengers if the data allows | 10, 11; 200+ tests | Coverage and error on US cars, with confidence intervals |
| 13 | Models | Model P on trade-ins joined to readings | 10; 300+ measured trade-ins | Ship criteria met, with and without bias weighting |
| 14 | Platform | Write-back on, pilot to 5–20 dealers; pen test | 10, 12 | 4 weeks within targets; pen test findings closed |

**For each task:**
1. Put the training script in `scripts/`.
2. Write the trained output to `apps/api/app/data/`.
3. Add tests to `apps/api/tests/`.
4. Update the matching entry in `apps/web/src/explain.tsx`, so its "How?" panel shows the new held-out numbers.

## Sources

- Health model results: `apps/api/app/data/health_model.json`. The source is Zuvala, Bucsuhazy, Kadula & Dedek (2026), [State of Health of used EVs in Czechia, Slovakia and Poland](https://doi.org/10.5281/zenodo.22643868), CC BY 4.0.
- Field datasets: [TUMFTM UDS](https://github.com/tumftm/electric-vehicle-uds-dataset), [BEVs in commercial fleets](https://publications.rwth-aachen.de/record/979878/), [300-vehicle dataset](https://ieee-dataport.org/documents/real-world-battery-dataset-comprising-operational-data-battery-packs-300-mass-produced), [Changan / Nature Communications](https://www.nature.com/articles/s41467-025-56485-7), [EVBattery](https://arxiv.org/pdf/2201.12358).
- Tekion integration: [Automotive Partner Cloud](https://tekion.com/products/apc), [APC 2.0 announcement](https://www.tekion.com/blog/a-new-era-of-dealer-controlled-tech-automotive-partner-cloud-2-grows-40x-since-launch). Endpoint details are partner-gated and not assumed here.
- Used-EV price research, for methods only (no public data with measured health): [EV resale value in the US](https://www.researchgate.net/publication/379919327_Battery-powered_bargains_Assessing_electric_vehicle_resale_value_in_the_United_States), [Pfann & Pownall, quality uncertainty for used BEVs](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6528691).