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
