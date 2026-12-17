# VoltVault: production data platform and the health, life and price models

> Approved 17 Dec 2026. Step 1 is done, by Vamika. The other steps are split between Vamika
> and Sneha, each on their own branch: see [HANDOVER_SNEHA.md](HANDOVER_SNEHA.md). Where the
> two files differ, follow the handover.
>
> Changed later on 17 Dec 2026: file storage is Backblaze B2, not Cloudflare R2. Everything must
> be free, and R2 bills past its free limit.

## Context
Goal: the best working product, at real engineering level, for three questions: battery health, remaining life, fair trade-in price. Focus: data, database, backend, models, architecture.

Why now: a better health model exists but is unused; life ranges are unreliable; price ignores remaining life; training data sits in files; the schema is demo level; open data and Tekion data take different paths.

**Out of scope:** sign-in (the three demo roles stay as they are) and demo polish.

## Rules
- Work on the `semifinal` git branch. The live site deploys from `main` and stays untouched. No commit, push or live database change without a separate yes.
- Amend `docs/TECH_PLAN.md` before changing a model or rule, and log it in `docs/semifinal/PROGRESS.md`.
- **Model rule** (replaces TECH_PLAN rule 9; Sneha to agree): at least 5% lower error with an interval excluding zero; range no wider; coverage within 3 points of target overall and within 5 points in every age group with 100+ cars. Life is judged on coverage and interval score, because its ranges are known to be too narrow.
- If a model fails, today's method stays. Training packages never enter `api/requirements.txt`.
- New settings go in `.env.example` and `docs/semifinal/DEPLOY.md`. Keys are entered by the team, never pasted in chat or committed.

## Architecture
```
 OPEN DATA                                    TEKION (synthetic sandbox today)
 Zenodo, RWTH, car listings                   webhook > FastAPI: signature, contact fields removed
        |                                            |
 B2: original file, by checksum               Neon app DB: raw_event (queue) > worker
        |                                            |
 Iceberg on B2: full tables                   Neon app DB: core tables (system of record)
        |                                            |
        +------> one adapter per source <------------+  (only with pooled consent)
                        |
        Neon ML DB: health_test, price_example > dbt tests > dataset_version
                        |
        LightGBM, PyMC, OKF, statsmodels > MLflow > approved model JSON
                        |
        FastAPI: Model H > Model L > Model P  (also POST /api/predict)
                        |
        LangGraph agent > manager approves > outbox > Tekion
                        |
        prediction > later test or sale > prediction_outcome > drift check > retrain
```

| Layer | Technology | State |
|---|---|---|
| API and models | FastAPI on Vercel, models as JSON in pure Python | Live |
| Databases | Neon Postgres: app project (existing) and a separate ML project | ML project is new |
| Files | Backblaze B2, private buckets: originals, photos, archive, run files, backups | New |
| Lake | Apache Iceberg on B2, with its catalog in the ML database, written with PyIceberg | Code ran locally; hosting is new |
| Schema changes | Alembic | New |
| Data checks | Pydantic per row, dbt tests per table, rejects kept with a reason | dbt exists |
| Jobs | `scripts/jobs.py`, run by GitHub Actions | CI is new |
| Experiments | MLflow, writing to the ML database and B2 | Ran locally |
| Agent | LangGraph and LangChain | In the app |
| Monitoring | `ml/drift.py`, Evidently, Prometheus metrics | Exists |

**Switch on when needed (already in the repo):** Redpanda when events wait over 5 minutes; Trino when training queries slow the database; Airflow at more than about 10 dependent jobs. Spark only when training data no longer fits on one machine.

**Scale today:** about 370,000 listings (about 10,000 EVs) and 2,742 battery tests. The design is big-data style; the volume is not big yet.

**Cost:** $0 at this size. Neon free: 1 GB per project, 6-hour restore; a real pilot needs the paid plan (up to 7 days). B2: 10 GB free and no card needed, shared by all our buckets; uploads stop at 8 GB. GitHub Actions is free for this public repo, so Tekion data must never run there: it needs a private worker.

### Agent
- LangGraph (`agent/graph.py`): gather > read_screen > health > life > price > explain > approve > send. `approve` pauses for a manager; state is saved in the database.
- LangChain: eight tools (`agent/tools.py`), the LLM connection (`agent/explain.py`), and structured reading of technician notes (`platform/ro_extract.py`).
- Change: `model_h`, `model_l` and `model_p` return the new outputs; update the prompt and claim checks. The LLM never produces a number.

## Database schema

### App database, schema `core`
Replaces both the JSON `records` copies and the platform clean tables, so each fact has one home. The worker and the app write it; dbt does not.

Every table has `id UUID`, `dealer_id`, `created_at`, `updated_at`, `source`, `raw_event_id`, `synthetic`, `extra JSONB`. Foreign keys include `dealer_id`. Row-level security on every table. Money NUMERIC(12,2) with currency; times TIMESTAMPTZ.

| Table | Main columns | Rules |
|---|---|---|
| `dealer` | name, timezone, country, currency, mode, enabled | - |
| `vehicle` | vin, stock, make, model, trim, year, in_service, power_kw, market, revision | Unique (dealer, vin) |
| `vehicle_valuation` | vehicle, amount, kind, effective_at | Add-only, so the value on any date is known |
| `battery_pack` | vehicle, kwh, chemistry, installed_on, removed_on, is_original, evidence | One active pack per car |
| `battery_reading` | vehicle, pack, measured_at, health, method (bms_estimate, measured_capacity, independent_test, unknown), tool, odometer_km, state, attachment, visit, superseded_by | Health 0 to 100; corrections add a row |
| `odometer_event` | vehicle, read_at, km | Index (dealer, vehicle, read_at) |
| `service_visit` | vehicle, ro_number, opened_on, closed_on, op_codes | Unique (dealer, ro_number) |
| `deal` | kind, traded vehicle, sold vehicle, acv, allowance, recon_cost, sale_price, closed_on | - |
| `prediction` | vehicle, model, model_version, dataset_version, inputs, estimate, low, high, coverage, predicted_at | Never changed |
| `prediction_outcome` | prediction, actual, method, observed_at | Links a later test or sale |
| `appraisal` | vehicle, policy_version, base, offer_low, offer_high, accepted, reason, approver, decided_at, snapshot | Every decision; `main.reproduce` still works |
| `appraisal_prediction` | appraisal, prediction | Which predictions made the offer |
| `report` | vehicle, token, snapshot, integrity, status, expires_at | Snapshot never changes; masked VIN |
| `attachment` | sha256, object_key, mime, bytes | Image in B2, served only through the signed-in API |
| `consent`, `audit_log`, `access_log` | scope and dates; who, what, when | Logs are add-only |

`raw_event` keeps its design, with JSONB and TIMESTAMPTZ. `public_tokens` stays outside row-level security because a buyer link is opened before the dealer is known. Policies, settings, drafts, tasks and caches stay in `records`, as JSONB.

### ML database, schema `ml`
| Table | Main columns |
|---|---|
| `source`, `raw_object` | licence, allowed use, attribution; object key, sha256, bytes, fetched_at |
| `health_test` | source, car_key, test_date, age_years, odometer_km, make, model, pack_kwh, pack_band, registration_year, measured_health, measured_method, bms_health, country, synthetic |
| `price_example` | source, car_key, observed_on, price, currency, price_type (asking, trade_in, wholesale, retail), make, model, year, odometer_km, power_kw, range_km, pack_kwh, health, health_method, country, synthetic |
| `reject` | source, row reference, reason |
| `dataset_version` | checksums, filters, row counts, consent snapshot, created_at |
| `dataset_member` | dataset_version, health_test or price_example (exactly one), split |
| `model_version` | model, version, dataset_version, mlflow_run, metrics, status, approved_by |

**Rules the database and adapters enforce**
- Only `independent_test` or `measured_capacity` may fill `measured_health`. A BMS value fills `bms_health` only. Unknown methods are never labels. Tekion tool readings count as BMS until Tekion's documentation says otherwise, so they do not count towards the 200 US tests.
- `car_key` is a keyed hash of the VIN, the same at every dealer. No VIN or dealer name here. One car stays in one split.
- A row uses only facts dated on or before its test or sale.

### Getting data in
1. Fetch job stores the original in B2 at `raw/<source>/<sha256>/`, with licence, URL and date. Sources that block scripts (RWTH, Munich) are uploaded once by hand.
2. Small sources go straight to Postgres. Full listings go to Iceberg, and only their used EV rows go to Postgres (549 MB unpacked) (step 10).
3. `scripts/ml/sources/{zenodo,rwth,listings,tekion}.py` return the same Pydantic row types. Adding a source means adding one file. Tekion reads go through `governance.training_rows`.
4. dbt tests run; a failure stops training. Then a dataset version is recorded.

The Zenodo CSV leaves the repo once `realworld.py` (which will read stored results) and the training scripts use the new path. Small labelled fixtures stay for tests.

## Problems this fixes (found in the code)
| # | Problem | Where | Step |
|---|---|---|---|
| D1 | Tekion tool readings are called a BMS estimate in the app but used as true health in training, drift and the US test | `platform/projection.py`, `ml/service_tests.py`, `ml/drift.py` | 1 |
| D2 | Platform readings have no method or pack, so a new battery can be judged by the old car's age | `platform/schema.py` | 1 |
| D3 | Open and Tekion data take different paths, and Tekion rows drop the BMS reading | `scripts/ml/h_common.py` | 2 |
| D4 | One car at two dealers counts as two cars | `ml/service_tests.car_id` | 1 |
| D5 | A later mileage can be used for an earlier test or trade | `ml/trade_ins.py`, `ml/service_tests.py` | 1 |
| D6 | Staff readings never reach training; most predictions are not saved | `main.confirm` | 7, 8 |
| D7 | No single dataset version behind each model | `scripts/ml/` | 2 |
| D8 | Deleting a dealer leaves agent runs and archive copies | `governance.delete_dealer` | 12 |
| D9 | One write lock for all dealers | `store.serialize_write` | 7 |
| D10 | App data is JSON in one table, without row-level security; all of a dealer's readings are loaded to find one car's | `store.py` | 7, 9 |
| D11 | Dates as text, money as 4-byte REAL, no foreign keys, missing VIN indexes | `platform/schema.py` | 7, 9 |
| D12 | Names typed inside technician notes are not removed | `apc.strip_pii` | 12 |
| D13 | No retention rule, backup schedule or tested restore | `docs/security/soc2-readiness.md` | 12 |
| D14 | Photos stored as base64 text in Postgres | `adapters/files.py` | 9 |
| D15 | No CI; tests run mostly on SQLite | no `.github/workflows` | 1 |

## Models

### Model H: health
| Item | Choice |
|---|---|
| Algorithm | LightGBM quantile boosting (10/50/90), health never rising with age or km; conformal range per age group |
| Inputs | Age, km, pack band, registration year, BMS reading |
| Data | Zenodo 22643868: 2,742 cars with an Aviloo test; 60/20/20 split and 5x3 cross-validation |
| When used | Under 7 years with a BMS-type reading; otherwise today's linear model. At 7+ the app asks for a measured test |
| Code | `scripts/ml/train_h_lgbm.py` > `data/h_lgbm.json` > `ml/h_challengers.lgbm_band`; `domain.py` and `forecast.py` use the reading's `method` and never count one reading twice |
| Evidence | Cross-validation error 1.59 to 1.27, width 4.87 to 4.14, coverage 80.1%. The 7-year cut was chosen on these cars, so new cars must confirm it |
| Limit | European, no make or model, 111 cars aged 7+. Check whether the labels are Aviloo's full test or its quick one, which is itself a model |

Enough data? Quick check: error 1.35 with 548 training cars, 1.23 with 1,096, 1.14 with 2,193. More of the same adds little; older cars, make and model would help.

### Model L: remaining life
| Item | Choice |
|---|---|
| Algorithm | Two-state Kalman filter, health and wear rate (`ml/model_l.py`, pure Python) |
| Wear rate and its spread | PyMC hierarchical regression on the 2,742 cars by pack band, spread growing with age. Today's spread came from 9 cars (5.34 points a year), which made ranges 17.3 wide |
| Test noise | Optimized-Kalman-Filter on the 9 RWTH repeat-test cars |
| Starts from | Model H's estimate and range |
| Output | Chance of staying above 80% and 70% by month; years and miles; 80% range for display, 90% for pricing |
| Test | Leave one car out on the 9 cars, against today's line (4 of 9 inside its range) |
| Why a straight line | A curve was no better: 2.18 error against 2.17 |
| Limit | Different cars at one moment are not one car over time, and 9 cars cannot prove accuracy. The app says so. Munich (1845276) and INL (1876633) are the next sources |

### Model P: price
| Part | Choice |
|---|---|
| Battery adjustment | Lost capacity value + chance of falling below 70% within 3 years and outside warranty x pack replacement cost, minus the same for a typical car. From Model L, `warranty.py` and `circularity.capacity`. The same loss is never priced twice; capped by policy |
| Replacement costs | Per model, each with a source. Where none exists, the $108 per kWh figure stays and is labelled a lower bound |
| Car value | LightGBM quantiles on log price against a statsmodels regression: make, model, age, km, power, country, date. Data: AutoScout24 Nov 2025 (4,128 used EVs) and Germany 2023 (5,967 EVs, new cars to be removed); Craigslist as a US check. Shown to managers as a reference; their starting value stays |
| Learned battery value | Existing hedonic Model P (`ml/hedonic.py`) takes over at 300 measured trade-ins, 50 per model |
| One retry | Battery value from listings failed its first check: 1% more range went with 0.03% more price (90% interval -0.04 to 0.09). Try once more with spec-sheet ranges on cars sold with two pack sizes; if the interval includes zero, stop |
| Limit | No accuracy claim until shadow mode (`platform/shadow.py`) has real sales |

Listings were scraped by the uploaders (marked MIT and CC0). Record this in `docs/data-licences.md` and log it under "Needs the team".

## Moving the app to the new schema
1. Alembic adds `core` beside the old tables.
2. `store.put` writes both; `get` and `all_records` keep their shape, so routes do not change. Code that touches `records` directly is updated by hand: demo reset, calibration clear, dealer deletion, worker projection, drift.
3. Backfill, then compare every record and screen until there are 0 differences.
4. Switch reads one type at a time behind a setting, with instant switch back. Add an indexed lookup by car.
5. Photos move to B2 through signed HTTPS requests with `httpx`, so `boto3` stays out of the Vercel function.
6. Drop old copies only after a stable period and a separate yes.

Development and CI use Postgres. SQLite stays only for quick unit tests.

## Taking care of data
- **Access:** separate database users for app, worker, training and migrations. Training has no access to the app database; the worker exports consented rows.
- **Privacy:** contact fields dropped before storage, notes redacted, private buckets, VIN reads logged.
- **Deletion:** one job covers core tables, agent runs, B2 and Iceberg snapshots, marks models for retraining and writes a receipt.
- **Retention (dealers to agree):** raw events 90 days in Postgres, then archive; access logs 1 year.
- **Backups:** Neon restore plus a nightly encrypted dump to B2, with a monthly restore test.
- **Lineage:** offer > prediction > model version > dataset version > original file.

## Build order
Nothing is dropped. Each step is small enough for full attention, and ends with tests, a logged result and a stop for review. Correct data comes first, then better answers, then the larger platform.

| # | Step | Build | Technology | Done when |
|---|---|---|---|---|
| 1 | **Correct data and safety net** | Fix D1, D2, D4, D5. Add method and pack to platform readings. Check which Aviloo test the labels come from. Amend TECH_PLAN. Set up CI | Alembic, Pydantic, pytest, GitHub Actions with Postgres | A BMS value cannot become a label; CI passes on Postgres; today's model scores are reproduced |
| 2 | **Training data platform** | `ml` schema, originals in B2, Zenodo, RWTH and Tekion adapters, dataset versions, run tracking | Neon (ML project), Backblaze B2, dbt, MLflow | Training tables rebuild from B2 with the same checksum; no training script reads a local dataset |
| 3 | **Model H: health** | Train, score by the model rule, export, connect to the app | LightGBM, conformal ranges | Passes the model rule on the whole app path, or today's model stays |
| 4 | **Model L: remaining life** | Wear rate and spread, test noise, Kalman filter starting from Model H | PyMC, ArviZ, Optimized-Kalman-Filter, PyTorch | Better coverage and interval score than today's line on the 9 cars, with limits shown |
| 5 | **Model P: battery price** | Lost capacity plus out-of-warranty replacement risk; sourced cost per model | Pure Python on Model L's output, `warranty.py` | Price differs by car for explainable reasons; every input has a source |
| 6 | **Prediction API and agent** | `POST /api/predict`; agent tools, prompt and claim checks; Technology page says what runs today | FastAPI, LangGraph, LangChain | One full appraisal runs to approval on the new models; sales sees no internal pricing |
| 7 | **App schema, part 1** | `dealer`, `vehicle`, `vehicle_valuation`, `battery_pack`, `battery_reading`, `odometer_event`, `prediction`, `prediction_outcome`, `appraisal`, `appraisal_prediction`. Write both, backfill, compare. Per-dealer locks | Postgres, Alembic, row-level security | 0 differences between old and new; cross-dealer access fails; two dealers write at once |
| 8 | **Learning loop** | Save every prediction, match it to later tests and sales, send confirmed staff readings to training, ask for a measured test where it changes the decision most, flag retraining | Postgres, `circularity.py` test queue, `ml/drift.py`, Evidently | A synthetic car goes from prediction to outcome to a new dataset version |
| 9 | **App schema, part 2** | `service_visit`, `deal`, `report`, `attachment`, `consent`, logs. Photos to B2. Switch reads one type at a time | Neon branch, B2, `httpx` | All screens match on a Neon branch; instant switch back works |
| 10 | **Lake and car value model** | Full listings in Iceberg, EV rows in Postgres, car value model, the one retry on battery value | Iceberg, PyIceberg, Trino for checks, dbt, LightGBM, statsmodels | Row counts match the source; licences recorded; model beats the regression on held-out listings, or is not shown |
| 11 | **Scale proof** | Load test at 50 events a second; Redpanda compared with the Postgres queue; full job chain | Redpanda, Airflow, Prometheus | Measured throughput and delay are written down; the Airflow chain runs end to end on light data |
| 12 | **Data care and go-live** | D8, D12, D13: deletion everywhere, note redaction, retention, backups with a tested restore. Then move the live site | Neon restore, encrypted dumps to B2 | A restored backup passes the smoke test; live switch only after a separate yes |

**Why this order:** models 3 to 5 depend on correct data (1) and repeatable training (2). Price (5) depends on life (4), which starts from health (3). The learning loop (8) needs the prediction tables (7). Scale (11) is tested on the final schema (7, 9).

**Needed from the team:** a second Neon project and a Backblaze B2 account by step 2. The Neon account is managed by Vercel, so the new project is created in Vercel's Storage tab. Real data goes only to the hosted services; Docker is for tests. Sneha's agreement on the model rule is needed before step 3.

## Verification
Each check runs in the step that builds it.
- **Platform:** a clean machine with the repo and keys rebuilds every training table; a rerun gives the same checksum and no duplicates; Alembic upgrade and downgrade pass; a failed dbt test stops training.
- **Data:** the Zenodo adapter gives the same 2,742 cars and reproduces today's linear scores; synthetic Tekion events pass the same contract; a BMS value cannot become a label; one car at two dealers stays in one split.
- **Schema:** cross-dealer reads and links fail; old and new reads match; query plans use the indexes; two dealers write without waiting; a restored backup passes the smoke test.
- **Load:** replay synthetic Tekion events at 50 a second across many dealers; report measured throughput and delay with the machine used. If the Postgres queue misses 5 minutes, repeat with Redpanda.
- **Models:** JSON matches the library; the 7-year switch; life ranges widen with time; warranty removes replacement risk; price differs by car; sales cannot see internal pricing in `/api/predict`.
- **Every step:** pytest on SQLite and Postgres, `ruff check apps/api scripts`, `npm run typecheck && npm run build && npm run format:check`, `npm run test:e2e`, with real counts logged in PROGRESS.md and TECH_PLAN rule 13.
- **In the app:** a young car with a BMS reading, a 7+ year car, one with no reading, one in and one out of warranty, and one full agent appraisal.
