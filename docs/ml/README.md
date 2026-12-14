# Model evaluation and monitoring

| Command | What it does |
| --- | --- |
| `.venv/bin/python -m scripts.ml.evaluate --model <name>` | Every metric for one candidate: the development test (reproduces `health_model.json`) with 95% bootstrap intervals, 5x3 grouped cross-validation, the baseline table and the rule 9 selection check. Writes `docs/ml/reports/<name>.json`. Candidates: `fleet_average`, `age_bins`, `linear`, `gradient_boosting`, `linear_reading`. |
| `.venv/bin/python -m scripts.ml.build_registry` | Rebuilds `apps/api/app/data/model_registry.json` from those reports. |
| `.venv/bin/python -m scripts.ml.prepare_zenodo` | Downloads and checks the original Zenodo file (`docs/ml/zenodo-columns.md`). |
| `DATABASE_URL=<app db> .venv/bin/python -m scripts.ml.nightly` | Drift check for every dealer, then the evaluation of the models in use and the registry. Exits 1 when a drift alert fires. |

## Schedule

Run the nightly job once a night, off-peak, as a scheduled container job or cron on the machine that holds the repo:

```
15 2 * * *  cd /srv/voltvault && DATABASE_URL=... .venv/bin/python -m scripts.ml.nightly
```

It is not a Vercel Cron job. The evaluation needs the `scripts/` folder, runs longer than a request should, and the plan keeps training and evaluation outside the Vercel function. The drift figures are also live at `GET /api/ml/drift` (manager) and on Sources under "Model health".

## What the numbers are

The held-out figures come from 549 cars from Czechia, Slovakia and Poland. They were already used to choose linear over gradient boosting, so they are development data, not a locked test (TECH_PLAN rule 6). Demo-store readings are synthetic, so drift on the demo is labelled "not model performance".
