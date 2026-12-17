# VoltVault: models and test results

The detail behind the short version in the [README](../README.md). Accuracy figures come from real cars the models did not see; anything run on synthetic data says so.

## Is the forecast accurate?

**The health model.** `scripts/train_health_model.py` (pure Python, about 5 seconds) trains on 2,742 used battery-electric cars tested at resale in Czechia, Slovakia and Poland. Each has an independent Aviloo battery test, which is the target, plus the car's own BMS reading. The split is 60% train, 20% calibration and 20% test (549 cars never seen in training).

- **Benchmarked, simplest kept:** quantile gradient boosting, age-group percentiles, a linear model and the Geotab fleet prior were scored on the same test cars. Boosting did not beat the linear model by the pre-set 5% margin on both error and range width, so the linear model ships: 0.80 points a year plus 0.69 per 10,000 miles.
- **Calibrated range:** the 80% range uses Mondrian (per age group) conformal prediction. A single band covered only 31% of 1–2 year old cars, so the promise is now made per age group.
- **Learned reading model:** the bias and noise of the car's own BMS reading are fitted the way an Optimized Kalman Filter fits its noise (minimising the fused estimate's error, Greenberg et al. 2023). Dashboards read 0.7 points low with ±2.6 noise.

| On 549 held-out cars | Average error | 80% range width | Inside range |
|---|---|---|---|
| Fleet prior, no reading (previous) | 3.75 pts | 14.6 pts | 90% |
| **Health model, no reading** | **2.22 pts** | **7.1 pts** | 81% |
| Fleet prior + reading (previous) | 2.10 pts | 6.3 pts | 79% (57% for 5–7 yr cars) |
| **Health model + learned reading** | **1.69 pts** | **4.8 pts** | 77% (71–88% by age group) |

**Challengers (Turn 9), all on the same 549 cars plus 5×3 grouped cross-validation, judged by rule 9:** `./scripts/ml/run_h_challengers.sh` runs them. None passed, so the models above stay in use.

| Challenger | Cross-validated error (in use) | Range width | Coverage (in use) | Why it lost |
|---|---|---|---|---|
| Quantile LightGBM, no reading | 2.05 (2.17) | 6.8 | 80.8% (81.2%) | Coverage lower overall and in 4 age groups |
| Quantile LightGBM + reading | 1.30 (1.59) | 4.2 | 80.2% (80.4%) | Coverage lower overall and in 3 age groups |
| LightGBM + reading under 7 years, linear from 7 | 1.36 (1.59) | 4.3 | 80.0% (80.4%) | Coverage lower overall and in 2 age groups |
| Hierarchical Bayesian (PyMC), no reading | 2.13 (2.17) | 8.5 | 87.0% | Under 5% better; range wider |
| Hierarchical Bayesian + reading | 1.53 (1.59) | 6.0 | 90.0% | Under 5% better; range wider; 7+ yrs lower |
| Reading correction per pack band | 1.51 (1.59) | 4.8 | 80.6% | Coverage lower at 3–5 yrs |
| Reading correction per age group | 1.46 (1.59) | 4.5 | 80.1% | Coverage lower overall and at 3–5 yrs |

The data has no make or model, so the Bayesian hierarchy is fleet, powertrain (BEV/PHEV), pack band. The 0–4 year with-reading gap (71–73% on the 549 cars) is not closed. In cross-validation over all 2,742 cars the model in use covers those groups at 79.9% and 81.0%, so the gap mostly belongs to that split (`docs/ml/reports/h_challengers.json`). **US validation: 0 of 200 tests.** The locked US test fills from the first 200 consented US diagnostic tests and opens once per release (`python -m scripts.ml.locked_test`).

Limits: the cars are European and anonymised (no make or model), mostly under 8 years and 160,000 km. Estimates outside that range are flagged. The model describes a typical EV of a given age and mileage, not a specific model.

Data: Zuvala, Bucsuhazy, Kadula & Dedek (2026), *State of Health of used EVs in Czechia, Slovakia and Poland: Aviloo test and BMS values*, Zenodo, [doi:10.5281/zenodo.22643868](https://doi.org/10.5281/zenodo.22643868), CC BY 4.0. The cars are in the training database (`docs/ml/README.md`), loaded from the published file. The app holds only the stored results of the checks (`realworld_validation.json`).

**On the demo fleet.** `GET /api/forecast/backtest` (shown on the Sources page) hides each pack's latest reading, refits on earlier readings only, and checks whether the hidden reading falls inside the 80% range. On the synthetic demo fleet (27 packs with three or more reading dates, run on 14 Dec 2026 with the demo clock at both 16 Nov and 17 Dec 2026): 85% coverage (target 80%) and a 1.9-point average error. The four misses are the three seeded "conflicting reading" cases the evidence engine flags and the heavy DC fast-charging Kia EV6, whose latest reading fell faster than its history predicted. This is a method check, not field validation.

## The price rule

The battery adjustment compares this pack with a typical car of the same age and mileage over the next 3 years:

- **Capacity lost, down to 70%,** × the value of one health point (pack kWh × replacement cost per kWh ÷ 100).
- **The chance of falling below 70% without warranty cover** × what a new pack costs beyond that lost capacity. So the two parts together never exceed the price of one pack. Only a warranty verified for this car counts as cover.

A rate learned from real sales (below) already contains the replacement risk, so nothing is added to it. The dealer's cap still applies, and the appraisal also shows the figure without the cap.

**Replacement cost.** We found no manufacturer price for these packs, and published estimates for one model differ by two to three times. So the default stays BNEF's $108 per kWh, labelled as a lower bound, until the dealer enters a quote with its source.

## Prediction API

`POST /api/predict` with `{"vehicle_id": "..."}` returns health, remaining life and price for one car, each with its range, model version and inputs. The numbers are the ones on the car's page. Only managers get the price.

## Market-calibrated pricing

The default value of a health point is a policy (pack kWh × $/kWh). Once a dealer imports at least 300 closed EV deals with a recorded battery health (50 per model for a model's own offset), `calibration.py` fits sale price on age, mileage, model and battery health by least squares and reads off the value of one health point with an 80% range. Appraisals switch to that market rate only when the range excludes zero; otherwise the policy rate stays and the Sources page says why. A manager can return to the policy rate at any time. Endpoints: `GET /api/pricing/calibration`, `POST /api/integrations/tekion/deals`, `POST /api/pricing/calibration/clear`.

Each per-model replacement cost the dealer enters stores its source, such as a dealer service quote, and the appraisal shows it.

**Model P (hedonic trade-in value, Turn 8).** The target is what the dealer paid: log ACV at trade-in, from Tekion deals joined to the VoltVault reading at trade-in time (Model H's estimate, with its range, when there is no reading). It fits age, mileage, model, region, month and health with statsmodels:
- propensity weighting, because measured cars are not typical;
- an errors-in-variables correction for estimated health;
- a LightGBM challenger;
- a 90% offer range from conformal residuals.

`./scripts/ml/run_model_p.sh` runs export, evaluation (latest 3 months held out), training and the registry in one command. **Today: Model P: 0 of 300 measured trade-ins**, so it is not fitted and the pricing rule stays in use. The appraisal desk, the AI appraisal and the Tekion card say which one applied and why. Synthetic sandbox deals exercise the pipeline in tests but never count.

**Car value from adverts (data plan step 10). Tested, not used.** The manager still enters the car's starting value. Two open files hold 369,461 car adverts from AutoScout24 (Germany, June 2023; seven European countries, November 2025). 8,262 used electric cars were used. Scores are from 5-fold cross-validation repeated 3 times, on cars the model had not seen:

| Method | Median price error | Adverts within 10% | 80% range holds |
|---|---|---|---|
| Plain regression (statsmodels) | 9.0% | 54.4% | 80.0% |
| Quantile LightGBM | 7.4% | 62.4% | 79.9% |

LightGBM has the lower error and the narrower range, but its range holds slightly less often, mainly for cars under 4 years, so it fails rule 9 and is not shown. Two more reasons to keep the manager's value: these are European asking prices, not US trade-in values, and they age fast. A model trained on the 2023 adverts prices the November 2025 German adverts 22.3% too high at the median (801 cars), and its range holds for only 36.7% of them. Report: `docs/ml/reports/car_value.json`.

**What sellers ask for battery capacity.** Nine models are sold with two or more pack sizes (538 adverts). Inside one model, 1% more capacity goes with 0.36% more price (90% interval 0.25 to 0.53), about €202 per kWh (€144 to €300). Part of that is the better trim that often comes with the bigger pack. The app's $108 per kWh stays what it says it is: a lower bound. Only 61 adverts state a battery health, too few to learn from. Report: `docs/ml/reports/pack_value.json`.

## Remaining usable life

The appraisal and buyer report also project how long the pack is expected to stay above **80% (retail confidence)** and **70% (warranty floor reference)**, with a mileage range from the observed annual mileage. The times come from the Bayesian forecast, which weighs the pack's confirmed readings against what its age and mileage predict. The pack's own slope appears only as an "observed trend" line, once its readings span at least 2 years with no conflicts. Without a current reading it says "insufficient evidence". A dealer-only 90% pricing reference appears solely in the manager appraisal, never in the buyer report or PDF. It is an illustrative estimate, not a failure prediction or warranty determination.

**Tested on real repeat capacity tests (Turn 7).** The only open labelled trajectories are 9 fleet cars in Germany with chassis-dynamometer capacity tests, 2014 to 2016 (RWTH Aachen, CC BY 4.0). Each car's last test was hidden and predicted from its earlier tests, leaving that car out of all fitting. On those 9 cars (9 cars, 2014 to 2016 European fleet; coverage as a count with its 95% Wilson interval):

| Method | Average error | Hidden tests inside the 80% range | Range width |
|---|---|---|---|
| Bayesian line (in use) | 4.38 pts | 4 of 9 (18.9–73.3%) | 5.9 pts |
| Kalman filter, noise learned with OKF (challenger) | 5.43 pts | 7 of 9 (45.3–93.7%) | 17.3 pts |
| Version 2: wear rate learned from 1,645 used EVs (challenger) | 3.26 pts | 7 of 9 (45.3–93.7%) | 12.9 pts |
| Fleet-average slope | 4.96 pts | 7 of 9 (45.3–93.7%) | 14.2 pts |
| Per-car straight line | 7.33 pts | 7 of 9 (45.3–93.7%) | 23.1 pts |

Neither version passed the selection rule, so the Bayesian line stays in use. Version 2 has the lowest error and the best interval score (17.3 against 27.1 for the line; lower is better), but its range is wider and the improvement's 95% interval (−0.15 to 2.46 points) includes zero. Nine cars cannot support a model change (rule 9 and the small-group rule), so the forecast is unchanged. **Watch item:** its ranges may be too narrow on real repeat tests; this is re-checked when the drift monitor has 200 real diagnostic tests, and widening them needs a plan change. No car fell below 80%, so years-to-80% could not be checked. Details: `docs/ml/reports/model_l.json`; trajectories and the label rule: `docs/ml/trajectories.md`.

## Models used (all optional; numbers never come from an LLM)

- In-house, pure Python: Bayesian degradation forecast, value-of-information test queue, circularity planner, forecast-based pricing.
- Open-source: Qwen3-VL via Ollama for diagnostic-screen reading and the grounded assistant (`AI_BASE_URL`, `AI_VISION_MODEL`, optional `AI_CHAT_MODEL`); Tesseract.js OCR and ZXing VIN scanning in the browser; Whisper (tiny.en) voice input and MiniLM help search in the browser via transformers.js.
- Public data: NHTSA vPIC (VIN decode), NHTSA recalls, EPA fuel economy records; the open used-EV battery test dataset above for validation.

Without an AI endpoint the app still runs end to end: capture, assessment, forecast, pricing, circularity and reports are deterministic.
