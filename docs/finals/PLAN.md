# Finals plan: Tekion Battery Network (17 Dec 2026)

"Every battery reading at any Tekion dealer makes every Tekion dealer's next appraisal better."

## What is live

- `origin/main` is at `78de14e`. Commit `7a01938` put back the earlier site, then `76c53ca` and `78de14e` reworked the Technology page and the README.
- PRs #3 and #4 (app database, security headers, Tekion data integration page, writes saved before the reply) reached `semifinal` only. **They are not on `main`.** This branch starts from `main`, as asked, so it does not have them either.

## Baseline on `main`

| Suite | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite | 316 | 0 | 3 |
| pytest, PostgreSQL 17.5 | 317 | 0 | 2 |
| Playwright | 19 | 0 | 1 |

## Data on disk

- Zenodo: 2,742 real cars, the `health-bev` dataset in the training database (`scripts/ml/datasets.py`).
- RWTH: 9 cars and 27 capacity tests in the `life-rwth` dataset, built from `data/raw/field/bev-commercial-fleets/`.

## Files

| Part | Files |
| --- | --- |
| Contract | `docs/finals/SCHEMA.md`, `apps/api/app/network/contracts.py`, `contract.sql`, `apps/api/migrations/004_battery_network.sql` |
| Synthetic network | `scripts/synth/tekion_network.py` |
| Bulk connector | `deploy/ingest/` (its own service and requirements), `apps/api/app/network/ingest.py`, `storage.py`, `ingest_api.py`, `apps/api/app/adapters/tekion_bulk.py` |
| Ledger | `apps/api/app/network/ledger.py` |
| Cohort model | `apps/api/app/ml/cohort.py`, `scripts/ml/train_cohort.py`, `apps/api/app/data/cohort_model.json` |
| Proofs | `scripts/ml/finals_proofs.py`, `docs/finals/PROOFS.md` |
| Pages | `apps/web/src/network/` |

## Decisions

- **The ingest function is not in the website's Vercel project.** It started as `api/ingest/index.py` with its own requirements. Vercel installs both functions into one environment, so the second install removed the first one's packages and the deployment failed (17 Dec 2026). It is now `deploy/ingest/`, for a project or worker of its own.
- **Fade rate.** The brief asks for the Zenodo spread and about 2.3% a year. The Zenodo cars lose 1.64 points a year, so both cannot hold. The synthetic cars follow Zenodo.
- **Petrol cars in the file.** 20,000 EVs do not make 1,000,000 repair orders in two years. The file is a whole service history, mostly petrol cars, which the pipeline drops.
- **Migration by hand.** The app never runs `004` on PostgreSQL. On SQLite (tests, local demo) it creates the tables when a flag is on.
- **All rejected rows go to the bucket.** The database keeps counts and examples, so a bad file cannot fill the free Neon plan.
