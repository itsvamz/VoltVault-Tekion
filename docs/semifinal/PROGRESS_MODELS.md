# Progress: models and training data (steps 2 to 6 and 10)

## 17 Dec 2026: step 2, first part

The training data now lives in its own database and file store, not in local files.

- **Where:** Neon project `voltvault-ml` (schema `ml`) and a private Backblaze B2 bucket. Both are on free plans. Uploads stop at 8 GB; the free limit is 10 GB.
- **Loaded:** the original Zenodo file is in B2, filed by its checksum. All 3,171 rows are in Neon: 2,742 BEV and 429 PHEV, none rejected.
- **Dataset versions:** `health-bev-6c39779101dc` (2,742 cars: 1,645 train, 548 calibration, 549 test) and `health-phev-a99078d0ef90` (428 cars, training only). A version is a fixed list of rows with a checksum, so a model can name exactly the cars it learned from.
- **Checked:** the rows in Neon have the same values, order and split as the CSV behind the model in use. A second run adds nothing and gives the same versions. A planted fault stopped the pipeline.
- **Rules in the database:** a saved row cannot be edited, a BMS value cannot be a label, and deleting a car's rows marks every version that used it as withdrawn.
- **Tests:** 352 backend tests passed, 4 skipped. The skipped database test passed on a throwaway Neon database, where the same files gave the same version ids. The browser tests were not rerun on the laptop, because the app did not change.
- **No model changed.** The training scripts still read the CSV.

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

### Left in step 2

- Tekion rows, read through `governance.training_rows`.
- RWTH repeat tests. They need `Electric_Vehicle_and_Battery_Data.zip`, which is not on Vamika's laptop.
- Training scripts read dataset versions instead of files; then the CSV leaves the repository.
- MLflow runs and `ml.model_version`.

### For Sneha

- You do not need any keys for step 7, or for this.
- Step 8 needs the Tekion part above. It is not here yet.
- At the next edit of your files: `.env.example` and `DEPLOY.md` need the five `ML_` names above, and `docs/security/README.md` should say `scripts/ml/sources/zenodo.py` instead of `prepare_zenodo.py`.
