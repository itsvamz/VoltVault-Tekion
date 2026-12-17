# Progress: models and training data (steps 2 to 6 and 10)

## 17 Dec 2026: step 2, first part

The training data now lives in its own database and file store, not in local files.

- **Where:** Neon project `voltvault-ml` (schema `ml`) and a private Backblaze B2 bucket. Both are on free plans. Uploads stop at 8 GB; the free limit is 10 GB.
- **Loaded:** the original Zenodo file is in B2, filed by its checksum. All 3,171 rows are in Neon: 2,742 BEV and 429 PHEV, none rejected.
- **Dataset versions:** `health-bev-6c39779101dc` (2,742 cars: 1,645 train, 548 calibration, 549 test) and `health-phev-a99078d0ef90` (428 cars, training only). A version is a fixed list of rows with a checksum, so a model can name exactly the cars it learned from.
- **Checked:** the rows in Neon have the same values, order and split as the CSV behind the model in use. A second run adds nothing and gives the same versions. A planted fault stopped the pipeline.
- **Rules in the database:** a saved row cannot be edited, a BMS value cannot be a label, and deleting a car's rows marks every version that used it as withdrawn.
- **Tests:** 352 backend tests passed, 4 skipped. The skipped database test passed on a throwaway Neon database, where the same files gave the same version ids. The browser tests were not rerun on the laptop, because the app did not change.
- **No model changed.**

### Commands

```sh
.venv-ml/bin/python -m scripts.ml.check_services   # are Neon and B2 reachable? prints no keys
.venv-ml/bin/python -m scripts.ml.pipeline all     # store, load, check, build
.venv-ml/bin/python -m scripts.ml.pipeline status
```

The settings are in `.env.ml` (never committed): `ML_DATABASE_URL`, `ML_STORE_URL`, `ML_S3_ENDPOINT`, `ML_S3_KEY_ID` and `ML_S3_SECRET`. Without `ML_STORE_URL`, files go to a local folder.

### Decisions

- **PHEV row 2,744** has `999999` as its BMS reading and 0 km at 650 days old. Both are stored as missing, so it is in the database but not in a dataset. A future run of the Bayesian challenger uses 428 PHEV cars, not 429. That challenger is not in use.
- `scripts/ml/prepare_zenodo.py` is replaced by `scripts/ml/sources/zenodo.py`.

## 17 Dec 2026: step 2, Tekion rows

- **Loader:** `python -m scripts.ml.pipeline tekion` reads consented dealers through `governance.training_rows` and fills `health_test` and `price_example`. It runs only on a private machine, with `DATABASE_URL` and `CAR_KEY_SECRET`. It refuses to run on GitHub. It changes nothing in the app database.
- **Not run on real data:** there is none. A synthetic sandbox dealer went through the real path (pull, worker, clean tables, loader): 5 trade-ins passed the row checks. Its battery readings are all BMS values, so none became a label. Synthetic rows are dropped before the training database.
- **Privacy:** no VIN, dealer id or deal id leaves the app, only keyed hashes.
- **Withdrawn consent:** each row lists every dealer whose records it was made from. When one withdraws, the row is deleted and each dataset version that used it is marked withdrawn. If the app database or the key looks wrong (every row would go), the loader stops and changes nothing.
- **Current version:** `ml.dataset_current` names the version in use for each dataset. The newest version is not always the right one.
- **Bug fixed: petrol cars in the price data.** A deal is stored when either car in it is electric, so a petrol car traded in for an EV became a price example with an estimated battery health. Now a trade-in counts only if the dealer's records show it as an electric car. No real rows were affected.
- **Tests:** 358 backend tests passed, 5 skipped. Two of the skipped tests need a database and passed on a throwaway Neon database. The browser tests were not rerun on the laptop; GitHub runs them.

### Decisions

- **Currency:** USD for dealers in a US time zone. Any other dealer's trade-ins are rejected, because the platform stores no currency.
- **Electric trade-ins that never reach the dealer's inventory, service or odometer records are left out.** Storing the trade-in's fuel type would bring them back (see below).

## 17 Dec 2026: step 2, scripts read the training database

- **Every training and evaluation script reads a dataset version** from Neon. The CSV of 2,742 cars is no longer in the repo.
- **Nothing changed in the results.** The rebuilt health model and the app's real-car page are identical to before. `health_model.json` now also names its dataset version.
- **Repeat tests (RWTH):** dataset `life-rwth-6870633f5192`, 27 tests on 9 cars. The stored originals are the two small derived tables, because the 320 MB archive has to be downloaded by hand and is not on this laptop.
- **Run tracking:** MLflow writes to the same Neon project (schema `mlflow`) and the same bucket. `ml.model_version` links each model to its dataset version and scores.
- **GitHub** rebuilds the tables from an empty database, then rebuilds the model in use and compares it with the shipped file.
- **Tests:** 359 backend tests passed, 8 skipped. The skipped ones that need a training database passed on a throwaway Neon database.

### For Sneha

- **The part of step 2 that step 8 needs is here.** When staff readings reach `battery_readings` with a real method and pooled consent, the loader picks them up with no change on this side.
- You do not need any keys for step 7 or step 8.
- **Request for your files:** store the trade-in's fuel type on `deals` (`apc.map_deal`, `dbt/models/clean/deals.sql`), and later a dealer's country and currency.
- At the next edit of your files: `.env.example` and `DEPLOY.md` need the five `ML_` names above, and `docs/security/README.md` should say `scripts/ml/sources/zenodo.py` instead of `prepare_zenodo.py`.

## 17 Dec 2026: steps 3 to 6

Scores are from real held-out cars. Every model was judged by the rule in force (TECH_PLAN rule 9). The proposed replacement rule was **not** applied to any model, because both of us must agree to it first.

| Step | Result | In the app today |
|---|---|---|
| 3. Health: LightGBM with the reading under 7 years, linear from 7 | Cross-validation error 1.363 against 1.587, narrower range (4.29 against 4.87), coverage 80.0% against 80.4%. Through the whole app on 549 cars: error 1.57 against 1.75 | **Off.** It fails rule 9 on coverage alone |
| 4. Life: version 2, wear rate from 1,645 used EVs | On the 9 repeat-test cars: error 3.26 against 4.38, 7 of 9 tests inside the range against 4, interval score 17.3 against 27.1 | **Off.** Range is wider, and 9 cars cannot rule out luck |
| 4. Chance of staying above 80% and 70% by month | Works with either life method | **On** |
| 5. Price rule: lost capacity plus the risk of an uncovered pack replacement | A rule, so there is no accuracy score. Healthy demo cars keep the same offer; badly worn ones reach the dealer cap | **On** |
| 6. `POST /api/predict`, and the agent on these models | Same numbers as the car's page. Sales and technicians get no price | **On** |

**Switching a model on.** A model is used when its training run passes the rule. The rule is one setting: `RULE` in `apps/api/app/ml/metrics.py`. After we both agree on the new rule, change it and rerun `run_h_challengers.sh`, `evaluate_model_l`, `train_model_l` and `build_registry`. Nothing else in the app changes.

**Found and fixed on the way**
- The LightGBM models use the registration year. With the age, that gives away the test date, so the model goes stale: one year later its coverage falls from 81.7% to 73.3%. The new health model does not use it.
- The model's range reaches further up than down. The app now carries over the range itself, not the middle value with an even range around it.
- Saved decisions did not store the trim or the warranty facts, so a Leaf's price could not be recomputed exactly. They do now. Older decisions still recompute with the older rule.

### Decisions

- **Price rule:** decisions record `forecast-pricing-v3`. Only a warranty verified for the car counts as cover.
- **Replacement costs:** no manufacturer price was found, and published estimates for one model differ by two to three times. The $108 per kWh default stays, labelled a lower bound.
- **Life version 2** holds each car's wear rate constant. Nine cars cannot show how it changes.
- **7 years and older:** the forecast asks for a measured capacity test when the car has none.

### For Sneha

- `predict.py` calls `predictions.record(s, dealer, vehicle_id, outputs)` as soon as your `apps/api/app/predictions.py` exists. Until then the response says `"saved": false`. The records have the agreed shape; a value can be null (for example, years beyond 20).
- `adapters/tekion.py` can add `replacement` and `uncapped` from the recommendation to the payload as optional fields.
- Extra fields to keep: `forecast.chances`, `forecast.needs_measured_test`, `recommendation.uncapped`, `recommendation.pricing.replacement`.

### Needs the team

- Vamika and Sneha: agree or reject the new selection rule (TECH_PLAN rule 9).
- A written quote for a replacement pack, per model, from a dealer's parts desk.

## 17 Dec 2026: step 10, car adverts

| Part | Result | In the app today |
|---|---|---|
| Lake | Both files are Iceberg tables on Backblaze: 118,382 and 251,079 rows, the same as the published files, read back from storage. 23 MB in total; the bucket holds 193 MB of its 8 GB limit | Not needed by the app |
| Price examples | 8,264 used EVs in Neon (`adverts-ev-0413e4fd4295`). The other 1,831 used-EV adverts are listed with a reason: under 1,000 km or no mileage, no model name, rented battery, or advertised twice | No |
| Car value: LightGBM against a regression | Median error 7.4% against 9.0%. Coverage 79.9% against 80.0% | **Off.** Fails rule 9 on coverage |
| Battery value, the one retry | 1% more capacity goes with 0.36% more price (90% interval 0.25 to 0.53) | Evidence only. The price rule is unchanged |

Run it with `python -m scripts.ml.pipeline listings`, then `check`, `build`, `python -m scripts.ml.train_car_value` and `python -m scripts.ml.evaluate_pack_value`. A second run loads nothing.

**Also done:** every older evaluation was rerun on the Neon datasets. The linear and LightGBM scores came out identical. The Bayesian ones moved in the third decimal, which is sampling noise. All 13 evaluated versions are in `ml.model_version` with their dataset.

### Decisions

- **Personal details stay in the stored original.** VINs, addresses, seller names and advert text are not copied to the lake or to Neon. Phone numbers, email addresses and links inside titles are replaced with `[removed]`.
- **Pack size instead of spec-sheet range** for the retry. The open spec sheet lists only cars on sale in 2025, so it could compare only one of these nine models (the Taycan). The test was fixed before its first result.
- **Trino was not run.** It needs its own server. The row counts are read back with PyIceberg instead.
- **The US check on Craigslist adverts was skipped.** The model is not shown, so there is nothing to check yet.
- **Whatever the team decides about rule 9,** the car value model stays off until it has recent prices from the dealer's own country. Prices learned in 2023 were 22.3% too high in 2025.

### Needs the team

- The licences (MIT and CC0) are the uploaders' word, and both collected the adverts from AutoScout24. Get legal advice before any commercial use (`docs/data-licences.md`).

## 17 Dec 2026: release check before going live

Fixed from the list in `FINAL_FIGURES.md`:
- Landing page, README and Technology page show the real test counts: 520 backend and 23 browser tests.
- The Technology page says 14 scheduled jobs. A test now compares it with `scripts/jobs.py`.
- Table headings line up with their numbers, and dates no longer touch the next badge.
- The Activity tab and Live services no longer run two texts together.
- The Ask AI button no longer sits on the last button of a page.
- "Read this month" is now "Read in 30 days", which is what it counts.
- Cars of 7 years and older: the note says few cars that old were in the training data. It no longer contradicts a record marked "Independent test".
- The checklist and the demo script use the figures of this release.

**Checks:** pytest 520 passed, 86 skipped (SQLite); Playwright 23 passed; ruff, typecheck, build and format pass.

**On deploy:** start-up adds four columns (`deals.trade_fuel_type`, `battery_readings.method`, `battery_readings.pack`, `service_visits.pack_replaced`). No new setting is needed, and every new switch is off.

### Decisions

- **No model was switched on.** The new rule 9 waits for the open question about cars aged 5 to 7.
