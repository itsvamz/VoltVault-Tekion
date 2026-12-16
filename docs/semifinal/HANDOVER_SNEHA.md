# VoltVault handover for Sneha

17 Dec 2026. Starting point: branch `semifinal`, commit `fa8eda9`.

The plan has 12 steps. Vamika has finished step 1. You take the **app database and platform** (steps 7, 8, 9, 11, 12). Vamika takes the **training data and models** (steps 1, 2, 3, 4, 5, 6, 10).

The two halves use different databases and different files, so both of us can work at the same time.

The full plan, with both databases, the models and all 12 steps, is in [FULL_PLAN.md](FULL_PLAN.md). Where the two files differ, follow this one.

## Before you start

1. **Reply to Vamika on the model rule.** It is the "Proposed replacement" under rule 9 in `docs/TECH_PLAN.md`. Vamika cannot score a new model until you agree or suggest a change.
2. **Do not open or use a Vercel preview of your branch** until Vamika confirms that previews have their own database. `DEPLOY.md` says previews share the live Neon database. The app changes its tables at start-up, so a preview could change live data.
3. Set up:

```sh
git fetch origin
git checkout -b work/app-database origin/semifinal
python3.13 -m venv .venv
.venv/bin/pip install -r apps/api/requirements-dev.txt
npm ci
npx playwright install chromium
docker compose up -d db
docker compose exec db createdb -U battery voltvault_test

# Tests on SQLite, then on Postgres
.venv/bin/python -m pytest apps/api/tests -q
TEST_DATABASE_URL=postgresql://battery:local-demo-only@localhost:5432/voltvault_test \
  .venv/bin/python -m pytest apps/api/tests -q
```

Vamika's results at this commit: 344 passed and 4 skipped on SQLite, 345 passed and 3 skipped on Postgres 16. Browser tests: 20 passed on Vamika's Mac; 19 passed and 1 skipped on GitHub, which has no photo reader. The local database above is Postgres 17.5, and GitHub checks Postgres 16.

**Changed on 17 Dec 2026:** files go to **Backblaze B2**, not Cloudflare R2. Do not sign up for R2: it bills past its free limit. Vamika creates both buckets and sends you the key for yours.

## What we are building

VoltVault answers three questions about a used EV: how healthy is the battery, how long will it last, and what is a fair trade-in price. We are building it as a real product, not only a demo.

Not in scope: sign-in (the three demo roles stay) and demo polish.

```
 VAMIKA: training side                     SNEHA: app side
 open datasets                             Tekion events (synthetic sandbox today)
   > original files in Backblaze B2         > FastAPI webhook > raw_events > worker
   > ML database (second Neon project)       > app database (existing Neon project)
   > train health, life and price models     > app screens, predictions, decisions
   > approved model JSON  -----------------> > FastAPI reads the JSON
   ^                                                   |
   +------------ consented rows only <-----------------+
```

**Step 1, done by Vamika:** a car's own battery estimate (BMS) can no longer be used as a true test result. Each reading says how it was made and which battery pack it belongs to. One car seen at two dealers counts once. We also added row checks, Alembic migrations and GitHub checks.

## Your steps

Do them in this order. If Vamika's step 2 is not merged when you reach step 8, do step 9 first.

### Step 7: app schema, part 1

Today the app stores almost everything as JSON in one `records` table. Move the main facts into real tables in a Postgres schema called `core`.

| Table | Main columns | Rules |
|---|---|---|
| `dealer` | name, timezone, country, currency, mode, enabled | |
| `vehicle` | vin, stock, make, model, trim, year, in_service, power_kw, market, revision | Unique (dealer, vin) |
| `vehicle_valuation` | vehicle, amount, kind, effective_at | Add only, so the value on any date is known |
| `battery_pack` | vehicle, kwh, chemistry, installed_on, removed_on, is_original, evidence | One active pack per car |
| `battery_reading` | vehicle, pack, measured_at, health, method, tool, odometer_km, state, attachment, visit, superseded_by | Health 0 to 100. A correction adds a row |
| `odometer_event` | vehicle, read_at, km | Index (dealer, vehicle, read_at) |
| `prediction` | vehicle, model, model_version, dataset_version, inputs, estimate, low, high, coverage, predicted_at | Never changed |
| `prediction_outcome` | prediction, actual, method, observed_at | Links a later test or sale |
| `appraisal` | vehicle, policy_version, base, offer_low, offer_high, accepted, reason, approver, decided_at, snapshot | Every decision. `main.reproduce` must still work |
| `appraisal_prediction` | appraisal, prediction | Which predictions made the offer |

Every table also has `id UUID`, `dealer_id`, `created_at`, `updated_at`, `source`, `raw_event_id`, `synthetic`, `extra JSONB`.

Rules for all tables: foreign keys include `dealer_id`; row-level security is on; money is NUMERIC(12,2) with a currency; times are TIMESTAMPTZ. `battery_reading.attachment` and `.visit` get their foreign keys in step 9, when those tables exist.

How to move without breaking the app:

1. Add `core` with Alembic, beside the old tables.
2. Make `store.put` write to both. Keep `get` and `all_records` returning the same shape, so no route changes.
3. Update by hand the code that reads or writes `records` directly: demo reset and calibration clear (`main.py`), `scripts/reset.py`, `governance.py`, `drift_report.py` and `nightly.py`.
4. Copy the old data across and compare every record until there are 0 differences.
5. Replace the single write lock in `store.serialize_write` with one lock per dealer.

SQLite stays for quick tests, so decide early how `core` behaves there. The simplest choice is to run `core` on Postgres only and keep `records` on SQLite.

**Done when:** 0 differences between old and new; one dealer cannot read or link to another dealer's rows; two dealers can write at the same time.

### Step 8: learning loop

Needs Vamika's step 2.

- Save every prediction, not only the ones behind a decision.
- Match each prediction to a later battery test or sale, in `prediction_outcome`.
- Let consented staff readings reach training. Today only Tekion readings do (`main.confirm`).
- Ask for a measured test on the cars where it would change the decision most (`circularity.py` test queue).
- Flag a model for retraining when drift passes its limit (`ml/drift.py`, Evidently).

**Done when:** one synthetic car goes from prediction, to outcome, to a new dataset version. Vamika builds the dataset version from your exported row, so do this last check together.

### Step 9: app schema, part 2

| Table | Main columns | Rules |
|---|---|---|
| `service_visit` | vehicle, ro_number, opened_on, closed_on, op_codes | Unique (dealer, ro_number) |
| `deal` | kind, traded vehicle, sold vehicle, acv, allowance, recon_cost, sale_price, closed_on | |
| `report` | vehicle, token, snapshot, integrity, status, expires_at | Snapshot never changes. VIN is masked |
| `attachment` | sha256, object_key, mime, bytes | The image is in B2 and served only through the signed-in API |
| `consent`, `audit_log`, `access_log` | scope and dates; who, what, when | Logs are add only |

- Move photos from base64 text in Postgres to the private B2 bucket. Use signed HTTPS requests with `httpx`. Do not add `boto3` to `api/requirements.txt`.
- Switch reads to the new tables one type at a time, behind a setting that can switch back at once.
- Add an indexed lookup by car, so the app stops loading all of a dealer's readings to find one car's.
- Change `raw_events` to JSONB and TIMESTAMPTZ. Its design stays the same.
- `public_tokens` stays outside row-level security, because a buyer link opens before the dealer is known.
- Policies, settings, drafts, tasks and caches stay in `records`, as JSONB.

**Done when:** every screen matches on a Neon test branch, and switching back works. Do not drop the old copies. That needs a separate yes later.

### Step 11: scale proof

- Replay synthetic Tekion events at 50 a second across many dealers.
- Compare the Postgres queue with Redpanda. Redpanda is needed only if events wait more than 5 minutes.
- Run the full job chain in Airflow on light data. `scripts/jobs.py` is the one job list. Vamika will send you the training jobs to add.

**Done when:** throughput and delay are measured and written down with the machine used, and the Airflow chain runs end to end.

### Step 12: data care and go-live

- **Deletion:** one job removes a dealer from the core tables, agent runs, B2 and the Iceberg event archive, then marks models for retraining and writes a receipt. Agent runs and archive copies are missed today.
- **Notes:** remove names typed inside technician notes before they are stored (`apc.strip_pii`).
- **Retention:** raw events for 90 days in Postgres, then archive. Access logs for 1 year. Dealers must agree to these.
- **Backups:** a nightly encrypted dump to B2, and a tested restore.
- **Access:** separate database users for the app, worker, training and migrations.

**Done when:** a restored backup passes the smoke test. We do the move to the live site together, after both of us say yes.

## What Vamika is doing

| Step | Work | What it means for you |
|---|---|---|
| 1 (done) | Correct data, row checks, Alembic migrations and GitHub checks | Already in `semifinal`. Your work starts from it |
| 2 | ML database, original files in B2, dataset versions, MLflow | You need this for step 8 |
| 3 | Better health model (LightGBM) | The result keeps the same shape |
| 4 | Better remaining-life model (PyMC and a Kalman filter) | Adds fields. Keep unknown fields in `extra` |
| 5 | Battery price from lost capacity and out-of-warranty risk | Adds fields, the same way |
| 6 | `POST /api/predict` and the updated agent | Calls your function that saves predictions |
| 10 | Car listings in Iceberg and a car value model | Nothing |

## Who edits which files

Edit only your own files. If you need a change in Vamika's file, message Vamika with the change, and the same the other way round.

| Area | Sneha | Vamika |
|---|---|---|
| Backend | `store.py`, `platform/`, `adapters/`, `circularity.py`, `observability.py`, `security.py`, `contracts.py` | `domain.py`, `forecast.py`, `health_model.py`, `pricing.py`, `calibration.py`, `warranty.py`, `realworld.py`, `registry.py`, `assistant.py`, `report_pdf.py`, `agent/`, `data/`, new `predict.py` |
| `apps/api/app/ml/` | `drift.py` only | Everything else |
| `main.py` | Everything except the functions on the right | `assessment`, `_pricing`, `model_snapshot`, `reproduce`, and one line to add `predict.py` |
| Other apps | `apps/apc_sandbox/` | `apps/model_service/` |
| Migrations | `alembic.ini`, `apps/api/migrations/` | New `alembic_ml.ini`, `ml_migrations/` |
| dbt | `dbt/` | New `dbt_ml/` |
| Scripts | `scripts/` except the right column. Also `scripts/ml/nightly.py` and `scripts/ml/drift_report.py` | `scripts/ml/` (except those two), `scripts/train_health_model.py`, `scripts/scale/export_onnx.py` |
| Web | `Governance.tsx`, `TekionSync.tsx`, `Integrations.tsx`, `Circularity.tsx` | All other files in `apps/web/src/` |
| Requirements | `api/requirements.txt`, `apps/api/requirements*`, `requirements-scale.txt` | `requirements-ml.txt` |
| Set-up and jobs | `compose.yaml`, `docker-compose.scale.yml`, `deploy/`, `airflow/`, `vercel.json`, `ci.yml`, `.env.example`, `DEPLOY.md` | New `.github/workflows/ml.yml`, `package.json` and its lock file |
| Docs | New `docs/semifinal/PROGRESS_APP.md`, `data-platform.md`, `scale.md`, `runbook.md`, `docs/security/` | New `docs/semifinal/PROGRESS_MODELS.md`, `TECH_PLAN.md`, `PROGRESS.md`, `README.md`, `CLAUDE.md`, all other docs |

**Tests:** put new tests in new files. Edit an existing test only if it tests your files.

**Test counts:** leave `facts.ts`, TECH_PLAN rule 13 and `PROGRESS.md` alone, even though `CLAUDE.md` asks for them at each step. Both of us would edit the same lines. Write your counts in `PROGRESS_APP.md`, and Vamika updates the shared ones after each merge.

**Not in the table** (for example `pyproject.toml`, `.gitignore` or `data/seed/`): ask the other person before you edit it.

**Frozen:** `apps/api/app/measurement.py` changes only if we both agree. It decides what counts as a real battery test.

## What must stay the same between us

1. **Storage calls.** `store.get`, `put` and `all_records` keep their arguments and the shape they return. Vamika's agent code uses them.
2. **Training rows.** `governance.training_rows(table, scope, dealer)` keeps its name, arguments and column names. You may add columns. It returns only consented dealers. Vamika never reads the app database in any other way.
3. **Reading methods.** Always one of `independent_test`, `measured_capacity`, `bms_estimate`, `unknown`. Only the first two are real tests.
4. **Saving a prediction.** You create `apps/api/app/predictions.py` with `record(s, dealer, vehicle_id, outputs)`. Vamika's code passes a list like this:

```python
{
    "model": "H",              # H health, L remaining life, P price
    "model_version": "...",    # from registry.versions()
    "dataset_version": None,   # filled after step 2
    "inputs": {},              # what the model was given
    "estimate": 0.0,
    "low": 0.0,
    "high": 0.0,
    "coverage": 0.80,          # 0.80 for display, 0.90 for pricing
    "extra": {},               # anything else the model returns
}
```

   `record` adds the time and returns the new ids. Today's models can already fill this, so you do not need to wait for the new ones.

5. **Deletion.** You delete on the app side and write to `retrain_marks`. Vamika removes that dealer's rows from training and builds a new dataset version.
6. **Settings.** Yours start with `B2_` and Vamika's with `ML_`. We use separate buckets with separate keys. The free 10 GB is shared by both buckets, so stop your uploads at 1 GB.

## How we merge

1. You work on `work/app-database`. Vamika works on `work/models`. Use these instead of `semifinal`, which `CLAUDE.md` names.
2. When a step is finished, open a pull request **into `semifinal`, never into `main`**. `main` is the live site.
3. Merge only when the GitHub checks are green and the other person has looked at it.
4. After each merge, both of us run `git fetch origin && git merge origin/semifinal` on our own branch. Merge after every step, not once at the end.
5. If step 7 is large, split it into several pull requests: tables, then writing to both, then the copy and compare.

## Rules for both of us

- **Everything must be free.** Use free plans only and never add a card. If a service asks for one, stop and tell the other person.
- **The repository is public.** Never commit keys, database addresses or real dealer data, and never use real dealer data in GitHub Actions. Send keys through a password manager, not chat.
- No change to the live database without both of us saying yes.
- No invented numbers. Synthetic data is always labelled and never reported as model performance.
- Sales staff never see internal pricing, override reasons or attachments. Buyer reports show a masked VIN.
- Heavy training packages never go in `api/requirements.txt`.
- Every behaviour change gets a test.
- Never claim that Tekion endorses us. Use short, plain English in the app, with no em dashes.

Run these before each pull request, as well as the two pytest commands above:

```sh
.venv/bin/ruff check apps/api scripts
npm run typecheck && npm run build && npm run format:check
npm run test:e2e
```

The browser tests rewrite screenshots and sample files in `docs/`. Commit your own work first, then run `git checkout -- docs` to undo those.

## What you need from Vamika

| Needed for | What |
|---|---|
| Step 7, and starting 11 and 12 | Nothing. No keys |
| Step 8 | Step 2 finished in `semifinal`. Its first part is there since 17 Dec 2026: see `PROGRESS_MODELS.md`. No keys |
| Step 9 | Access to a Neon test branch, and a private B2 bucket for the app with its own key |
| Step 11 | The list of training jobs |
| Step 12 | A yes before anything touches the live site |

You can do all of step 7, and start steps 11 and 12, with only your laptop and Docker.

## If you use Claude Code

Start with: "Read `CLAUDE.md` and `docs/semifinal/HANDOVER_SNEHA.md`. Plan step 7 only, edit only Sneha's files, and stop for my review before changing anything."
