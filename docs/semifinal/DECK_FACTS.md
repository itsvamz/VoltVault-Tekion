# Deck facts (17 Dec 2026)

`semifinal` plus PR #3, which now includes the Sources text fix and the security headers. "This run" means the release check on that code today. New settings were off.

## Say these

- **503 backend tests and 19 browser tests pass** (this run). On PostgreSQL, 576 backend tests pass.
- **1.69 points** average error with the car's own reading, and **2.22** from age and mileage alone, on **549 held-out cars**. A fleet average gets 3.75.
- **50 events a second for 10 minutes** on one laptop: 30,000 of 30,000 processed, longest wait 5.39 seconds.
- A backup restored into an empty database, then passed **13 of 13** checks.

## Tests

| Check | Result | Source |
| --- | --- | --- |
| pytest, SQLite | 503 passed, 0 failed, 84 skipped | This run |
| pytest, PostgreSQL 17.5 with MinIO | 576 passed, 0 failed, 11 skipped | This run |
| Playwright, Chromium | 19 passed, 0 failed, 1 skipped | This run |
| Smoke, PostgreSQL, production-like settings | 13 of 13 | This run |
| ruff, typecheck, build, format check | Pass | This run |
| Vercel function size | 137.6 MB of our 400 MB budget | This run, `scripts/check_function_size.py` |

Do not add the two pytest numbers: they are the same tests on two databases. The landing page still says 446.

## Battery health models

549 held-out used EVs from Czechia, Slovakia and Poland, of 2,742. This is a development test: it was already used to choose a model. It is not a US test (0 of 200 US tests so far). Error is in points of health. "Inside" is how often the true value fell in the 80% range.

| Model | Error | Inside | Range width | In the app | Source in `docs/ml/reports/` |
| --- | --- | --- | --- | --- | --- |
| **Linear, age and mileage** | 2.22 | 80.9% | 7.07 | **On** | `linear.json` |
| **Reading correction** | 1.69 | 77.0% | 4.79 | **On** | `linear_reading.json` |
| Fleet average (baseline) | 3.75 | 90% | 14.6 | Off | `fleet_average.json` |
| Gradient boosting | 2.21 | 81.4% | 7.25 | Off | `gradient_boosting.json` |
| LightGBM | 2.07 | 81.4% | 7.17 | Off | `h_lgbm.json` |
| LightGBM with reading | 1.35 | 81.6% | 4.37 | Off | `h_lgbm_reading.json` |
| LightGBM under 7 years, linear from 7, with reading | 1.44 | 80.9% | 4.56 | Off | `h_hybrid_reading.json` |
| Bayesian | 2.17 | 88.2% | 8.65 | Off | `h_bayes.json` |
| Bayesian with reading | 1.66 | 86.7% | 5.86 | Off | `h_bayes_reading.json` |
| Reading correction per pack size | 1.58 | 80.3% | 4.74 | Off | `reading_by_band.json` |
| Reading correction per age group | 1.60 | 77.6% | 4.47 | Off | `reading_by_age.json` |

**If asked why the lower-error models are off:** a new model must beat the one in use on error, range width and coverage, overall and for each large age group. LightGBM with a reading has lower error, but in cross-validation its range held slightly less often (80.2% against 80.4%). Source: `apps/api/app/data/model_registry.json`.

## Remaining life

9 fleet cars in Germany with repeat capacity tests, each car's last test hidden. Source: `docs/ml/reports/model_l.json`.

| Model | Error | Inside its 80% range | In the app |
| --- | --- | --- | --- |
| **Bayesian forecast** | 4.38 | **4 of 9** | **On** |
| Version 2, learned wear rate | 3.26 | 7 of 9 | Off: 9 cars cannot rule out luck, and its range is wider |
| Kalman filter | 5.43 | 7 of 9 | Off |
| Lab-cell model | Not yet evaluated | Not yet evaluated | Off |

**Weakest point in the deck:** do not claim that remaining life is proven. 4 of 9 is well below the 80% target. Say "early evidence, shown as a forecast".

## Price and the rest

| Model | Result | In the app | Source |
| --- | --- | --- | --- |
| **Price rule v3** | Not yet evaluated: a dealer policy rule, not a trained model | **On** | Model registry |
| Trade-in price model | Not yet evaluated: 0 of 300 measured trade-ins | Off | Model registry |
| Car value from adverts | 7.4% median error, against 9.0% for plain regression, 8,262 used EVs, European asking prices | Off | `car_value.json` |
| Appraisal agent | Not a model. It computes no numbers and waits for a manager | **On** | `apps/api/tests/test_agent.py` |
| Repair-order reader | **Synthetic notes, upper bound.** 500 notes, 398 of 410 values found, none wrong, 0 charge levels taken as health | On for Tekion events | `ro_extraction.json` |

## Scale

30,000 **synthetic** events from 24 synthetic dealers, 4 workers, on an Apple M1 with 8 GB. Source: `docs/scale.md`, run earlier today.

| | Postgres (in use) | Redpanda (tested, off) |
| --- | --- | --- |
| Processed a second | 49.9 | 48.7 |
| Wait for a worker: typical, 95th percentile, longest | 1.24 s, 2.44 s, 5.39 s | 1.08 s, 2.69 s, 11.03 s |

- Postgres stays. We would switch only if waits passed 5 minutes. Some webhooks stalled with Redpanda; the cause is not known.
- The nightly job chain ran in Airflow on light data: 14 of 14 tasks in 85 seconds. Three are empty slots for training jobs.
- This is a laptop result, not the live site.

## Data care

Built and tested locally. Off, or run by hand, on the live site. Source: `docs/semifinal/PROGRESS_APP.md`, step 12.

| What | Result |
| --- | --- |
| Remove a dealer | One job cleared records, agent runs, photos, archive and the Iceberg copy. The other dealer kept everything |
| Encrypted backup | Restored into an empty database: same row count in all 38 tables, smoke 13 of 13 |
| Names in technician notes | Removed. All 500 labelled synthetic notes kept their readings and part numbers |
| Database users | App, worker, training and migrations are each refused what they should not do |
| Retention | Raw events archived after 90 days, access logs deleted after 1 year |

## Security scan

| OWASP ZAP baseline, local production build | Before the headers | After |
| --- | --- | --- |
| High | 0 | 0 |
| Medium | 2 | 1 |
| Low | 6 | 4 |

The medium one left is the content policy, which only reports for now. Source: this run, `docs/security/README.md`.

## Demo figures

After the demo reset and the new EV-2505 reading. Source: this run, `docs/semifinal/FINAL_FIGURES.md`. The inventory is synthetic.

| Figure | Value |
| --- | --- |
| Test next, at the start | EV-2505 (+14 pts, 33%), EV-2507 (+13, 29%), EV-2506 (+10, 25%) |
| EV-2505 health now | 85%, likely 82–88% |
| EV-2505 reaches 80% | About 2.5 years (1.1–4.3), 9k–33k miles |
| EV-2505 battery adjustment | -$473 to -$194 |
| EV-2505 suggested offer | $10,727 – $11,006, from $11,200 |
| EV-2501 | 69–75% health, offer $8,300, second-life route |
| Fleet | 38 packs: 31 kept on the road, 3 worth measuring, 1 borderline, 3 second life |
| Battery capacity kept in use | 2–2.25 MWh |
| Manufacturing CO₂e kept in use | 134–262 t (not avoided emissions) |
| Second-life supply by 2036 | 1.18 MWh (1.00–1.35) |

## Going live

- Tested on a local PostgreSQL database that was seeded and used by the code live today, **not on a copy of the live database**. Start-up added 4 columns. All 20 tables kept every row unchanged.
- The old code also runs on the upgraded database, so you can go back.
- Run the demo reset after the deploy.
