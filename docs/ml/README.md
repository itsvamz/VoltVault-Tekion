# Model evaluation and monitoring

Every training and evaluation script reads its cars from the training database, so `ML_DATABASE_URL` must be set (or be in `.env.ml`). `python -m scripts.ml.pipeline all` builds that database from the published files, also on an empty one. Each report names the dataset version it used.

Model L scripts need the training environment: `python3 -m venv .venv-ml && .venv-ml/bin/pip install -r requirements-ml.txt` (numpy, pandas, LightGBM, OKF and torch; never in `api/requirements.txt`).

| Command | What it does |
| --- | --- |
| `.venv/bin/python -m scripts.ml.evaluate --model <name>` | Every metric for one candidate: the development test (reproduces `health_model.json`) with 95% bootstrap intervals, 5x3 grouped cross-validation, the baseline table and the rule 9 selection check. Writes `docs/ml/reports/<name>.json`. Candidates: `fleet_average`, `age_bins`, `linear`, `gradient_boosting`, `linear_reading`. |
| `.venv/bin/python -m scripts.ml.build_registry` | Rebuilds `apps/api/app/data/model_registry.json` from those reports. |
| `.venv-ml/bin/python -m scripts.ml.check_services` | Checks that the training database and file storage answer. Prints no keys. |
| `.venv-ml/bin/python -m scripts.ml.pipeline all` | Stores each original file, loads its rows into the training database, runs the data checks and records the dataset versions (`docs/ml/zenodo-columns.md`). |
| `.venv-ml/bin/python -m scripts.ml.pipeline tekion` | Loads consented dealers' battery tests and trade-ins. Private machine only (`scripts/ml/sources/tekion.py`). |
| `.venv-ml/bin/python -m scripts.ml.pipeline listings` | Car adverts: stores the two published files (170 MB), loads every row into Iceberg tables and the used EVs into `ml.price_example`. Not part of `all`. Run `check` and `build` after it. |
| `.venv-ml/bin/python -m scripts.ml.train_car_value` | Car value: LightGBM against a regression, cross-validated. Writes `docs/ml/reports/car_value.json`. Nothing is shipped. |
| `.venv-ml/bin/python -m scripts.ml.evaluate_pack_value` | What sellers ask for a bigger pack inside one model. Needs the spec sheet (`ev-specs-2025`) in `data/raw/listings/`. Writes `docs/ml/reports/pack_value.json`. |
| `.venv/bin/python -m scripts.ml.build_realworld` | Stores the real-car checks the Sources page shows. |
| `.venv-ml/bin/python -m scripts.ml.register_models` | Writes each evaluated model to `ml.model_version`: dataset version, held-out scores, status, MLflow run. Run after `build_registry`. |
| `.venv-ml/bin/python -m scripts.ml.fetch_field_data` | Checks every Model L field dataset: licence, and the RWTH files against `scripts/ml/field_manifest.json`. Download steps: `data/raw/field/README.md`. |
| `.venv-ml/bin/python -m scripts.ml.build_trajectories` | Builds `docs/ml/trajectories.csv` (and `.md`, `_usage.csv`) from the labelled capacity tests. |
| `.venv-ml/bin/python -m scripts.ml.evaluate_model_l` | Model L, leave one vehicle out, last test hidden: three baselines, bootstrap intervals, rule 9. Writes `docs/ml/reports/model_l.json`. Run before training. |
| `.venv-ml/bin/python -m scripts.ml.train_model_l` | Fits Model L on all labelled cars and writes `apps/api/app/data/model_l.json` (status from the evaluation) and the tree-walker parity fixture. |
| `.venv/bin/python -m scripts.ml.research.knee_benchmark` | Knee research track. Writes `docs/ml/reports/knee_research.json`; runs nothing while the lab data is not cleared. |
| `DATABASE_URL=<app db> ./scripts/ml/run_h_challengers.sh` | Model H challengers end to end (about an hour): fill the locked US test, load consented Tekion service tests, run `train_h_reading`, `train_h_lgbm` (.venv-ml) and `train_h_bayes` (.venv-ml) through the Turn 4 harness with rule 9 applied automatically, then `h_summary` and the registry. Reports in `docs/ml/reports/h_*.json` and `reading_by_*.json`. |
| `DATABASE_URL=<app db> .venv/bin/python -m scripts.ml.locked_test --status \| --fill \| --release X` | The locked US test: progress, fill (freezes at 200), or open once for a release (recorded before scoring). |
| `DATABASE_URL=<app db> ./scripts/ml/run_model_p.sh` | Model P end to end: load consented trade-ins (`pipeline tekion`), evaluate (`evaluate_model_p`, writes `docs/ml/reports/model_p.json`), train (`train_model_p`, writes `apps/api/app/data/model_p.json`), rebuild the registry. `--synthetic` runs it on sandbox data into `data/ml/synthetic/` only. |
| `DATABASE_URL=<app db> .venv/bin/python -m scripts.ml.nightly` | Drift check for every dealer, then the evaluation of the models in use and the registry. Exits 1 when a drift alert fires. |

## Schedule

Run the nightly job once a night, off-peak, as a scheduled container job or cron on the machine that holds the repo:

```
15 2 * * *  cd /srv/voltvault && DATABASE_URL=... .venv/bin/python -m scripts.ml.nightly
```

It is not a Vercel Cron job. The evaluation needs the `scripts/` folder, runs longer than a request should, and the plan keeps training and evaluation outside the Vercel function. The drift figures are also live at `GET /api/ml/drift` (manager) and on Sources under "Model health".

## What the numbers are

The held-out figures come from 549 cars from Czechia, Slovakia and Poland. They were already used to choose linear over gradient boosting, so they are development data, not a locked test (TECH_PLAN rule 6). Demo-store readings are synthetic, so drift on the demo is labelled "not model performance".
