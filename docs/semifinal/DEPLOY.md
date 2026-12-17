# Deploying VoltVault on Vercel

Production: **https://volt-vault-tekion.vercel.app** (Vercel deploys `main`). Every other
branch, including `semifinal`, gets a preview URL.

The app needs a PostgreSQL database on Vercel. Without one, each serverless instance keeps
its own SQLite file in `/tmp`, so a reading, photo or report can disappear on the next
request. `/api/health` then reports `"persistent": false`.

## 1. Add the database (once)

1. Open the Vercel dashboard, then the **volt-vault-tekion** project.
2. Go to **Storage**, then **Create Database**, and pick **Neon** (Serverless Postgres).
3. Pick a region close to the function region (default `iad1` / US East).
4. Connect it to the project for the **Production** and **Preview** environments.
5. Vercel adds `DATABASE_URL` and related `PG*` and `POSTGRES_*` variables. Nothing else
   is needed for the database. The app converts `postgres://` to the psycopg driver,
   keeps `sslmode=require`, and works with Neon's pooled URL.

## 2. Set environment variables

Go to **Settings**, then **Environment Variables**. Unless noted, set each one for both
**Production** and **Preview**.

| Variable | Value | Notes |
|---|---|---|
| `SESSION_SECRET` | 64 hex characters | `openssl rand -hex 32`. Signs session cookies. |
| `COOKIE_SECURE` | `true` | HTTPS-only cookies. |
| `PUBLIC_BASE_URL` | `https://volt-vault-tekion.vercel.app` | **Production only.** Previews work out their own URL. |
| `DEMO_MODE` | `true` | Enables the demo role login and the admin reset. |
| `ASSESSMENT_DATE` | `2026-12-17` | Demo clock (presentation day). |
| `DATA_MODE` | `live` | Live NHTSA and EPA lookups, with cache fallback. |
| `ADMIN_TOKEN` | random | `openssl rand -hex 24`. Enables `POST /api/admin/reset-demo`. Keep it out of chats. |
| `AI_BASE_URL` | optional | OpenAI-compatible endpoint, e.g. `https://openrouter.ai/api/v1`. |
| `AI_API_KEY` | optional | Paste straight into Vercel, never into a chat. |
| `AI_VISION_MODEL` | optional | A current model that accepts images. |
| `AI_CHAT_MODEL` | optional | Defaults to `AI_VISION_MODEL`. |
| `AI_TIMEOUT_SECONDS` | `25` | Optional; 25 is already the default on Vercel (functions stop at 60 s). The appraisal agent makes one attempt (no retries) and then uses its template. |
| `ANTHROPIC_API_KEY` | optional | AI appraisal explanations via Anthropic. Takes priority over `AI_BASE_URL` for the agent. Paste straight into Vercel. |
| `AGENT_ANTHROPIC_MODEL` | optional | Defaults to `claude-haiku-5-5`. |
| `LANGSMITH_TRACING` | optional | `true` with `LANGSMITH_API_KEY` sends agent traces to LangSmith. Leave unset for the demo: traces would leave the app. |
| `LANGSMITH_API_KEY` | optional | Only with `LANGSMITH_TRACING=true`. |
| `APC_WEBHOOK_SECRET` | optional | Turn 6. HMAC key for `POST /api/integrations/apc/webhooks/{dealer}`. Unset: the receiver answers 503. Must equal the sender's key (the sandbox's `SANDBOX_WEBHOOK_SECRET`). `openssl rand -hex 32`. |
| `TEKION_APC_BASE_URL`, `TEKION_APC_CLIENT_ID`, `TEKION_APC_CLIENT_SECRET` | optional | Turn 6: these three now turn on APC write-back and reconcile. Point the base URL at the APC sandbox to try it. |
| `TEKION_APC_DEALER_ID`, `TEKION_APC_TOKEN_PATH`, `TEKION_APC_APPRAISAL_PATH` | optional | Now optional. Unset: the app's dealer and the sandbox contract paths in `apps/api/app/platform/apc.py`. Set from Tekion's partner documentation. |
| `TEKION_APC_SANDBOX` | optional | `true` labels a non-localhost base URL as the synthetic sandbox in the UI. |
| `ALERT_EMAIL`, `SMTP_HOST` | optional | Both set: each new Tekion sync alert is emailed once. Also `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` (`true`). |
| `CAR_KEY_SECRET` | not on Vercel | Only on the private machine that exports training rows or fills the locked US test. Keys the hash that stands for a VIN. Set once and never change it. `openssl rand -hex 32`. |
| `OBJECT_STORE_URL` | optional | Worker only. Nightly raw-event copy: a folder (default `data/object-store`) or `s3://bucket/prefix` with `OBJECT_STORE_ENDPOINT` and the usual `AWS_*` keys (needs `apps/api/requirements-platform.txt`). |

Without the AI variables the app still runs end to end, with in-browser OCR, the help
guide and template explanations in the AI appraisal.

The AI appraisal keeps its paused runs in the app database (LangGraph checkpoint tables,
created on first use, plus `agent_runs` and `agent_steps`). With Neon this needs no setup.
The agent packages add about 118 MiB to the Python function's installed size (82 MiB before, 200 MiB after, measured with pip on 15 Dec 2026; no numpy).

## 3. Redeploy and seed

1. Go to **Deployments**, open the latest Production deployment, then **⋯** and
   **Redeploy**. Variables only apply to new deployments.
2. When it is ready, open https://volt-vault-tekion.vercel.app/api/health and check:
   `"database": "postgresql"`, `"persistent": true`,
   `"public_base_url": "https://volt-vault-tekion.vercel.app"`, `"as_of": "2026-12-17"`
   and `"commit"` matching the latest commit.
3. Run the reset once, so the database is seeded with the new clock (the first cold start
   may have seeded it with whatever clock was set then):

   ```sh
   ADMIN_TOKEN=<the value from Vercel> .venv/bin/python scripts/reset_remote.py https://volt-vault-tekion.vercel.app
   ```

4. Run the smoke test:

   ```sh
   .venv/bin/python scripts/smoke_deploy.py https://volt-vault-tekion.vercel.app --write
   ADMIN_TOKEN=<value> .venv/bin/python scripts/reset_remote.py https://volt-vault-tekion.vercel.app
   ```

   `--write` adds a reading, a photo and a report. Reset afterwards (or pass `--reset`
   with `ADMIN_TOKEN` set) so the demo starts clean.

## Before and after each rehearsal

```sh
ADMIN_TOKEN=<value> .venv/bin/python scripts/reset_remote.py https://volt-vault-tekion.vercel.app
```

The reset deletes dealer `demo` records, report tokens and rate-limit rows, then reseeds
the 26 vehicles and six published reports. Seeded report tokens are fixed, so printed QR
codes keep working. Reports published during a rehearsal stop working after a reset.

## Preview deployments

- Vercel **Deployment Protection** may ask people who are not signed in to log in. Judges
  must use the **production URL**.
- To smoke-test a protected preview, create a bypass secret under **Settings**,
  **Deployment Protection**, **Protection Bypass for Automation**, then:
  `VERCEL_AUTOMATION_BYPASS_SECRET=<secret> .venv/bin/python scripts/smoke_deploy.py <preview URL> --write`
- Previews share the same Neon database unless a separate branch database is connected
  to Preview. A preview `--write` run or reset therefore changes production data. Reset
  production afterwards, or connect a separate database to Preview.
- Previews leave `PUBLIC_BASE_URL` unset, so QR codes point at the preview itself.

## What `/api/health` tells you

```json
{"status":"ok","as_of":"2026-12-17","demo":true,"database":"postgresql","persistent":true,
 "public_base_url":"https://volt-vault-tekion.vercel.app","data_mode":"live",
 "ai":{"vision":true,"chat":true},"commit":"abc1234"}
```

It shows no secrets. `persistent: false` means the database variables did not reach this
deployment: check step 1, then redeploy.

## Tekion data platform (Turn 6, optional)

The webhook receiver, the "Tekion data integration" page and the outbox run inside the function. The
worker loop (`python -m scripts.platform.worker`: scheduled reconcile, outbox retries and the
nightly raw copy) runs on a machine with the repo, pointed at the same database. There is
no Vercel Cron job: each webhook drains a bounded batch after its acknowledgement, and
"Process now" on the Tekion data integration page does the rest by hand. See `docs/data-platform.md`.
Function size after Turn 6: run `scripts/check_function_size.py` (figures in PROGRESS.md).

## Database schema changes

The app adds missing tables and columns itself when it starts, so a normal deploy needs no
step. The first start after this change adds `method` and `pack` to `battery_readings` and
`pack_replaced` to `service_visits`, and marks existing tool reports as BMS estimates. The
previous version of the app still runs on the changed database.

Alembic records the same changes as numbered migrations (`apps/api/migrations/versions/`):
`.venv/bin/alembic upgrade head` with `DATABASE_URL` set. Back up first, and never run
`downgrade` on production.

## Nightly model checks (optional)

`scripts/ml/nightly.py` checks Model H against confirmed battery tests and re-runs the evaluation report. It is not a Vercel Cron job: run it from a machine with the repo, pointed at the production database (no new environment variables). Schedule and details: `docs/ml/README.md`.

## Metrics, logs and staff access (Turn 10, recommended)

- `METRICS_TOKEN` (Vercel env, Production): enables `GET /api/metrics` for a Prometheus
  scraper with `Authorization: Bearer <token>`. Unset, the route answers 404. Dealer IDs
  appear as labels, so the token is required and never shared publicly.
- `LOG_FORMAT` (default `json`) and `LOG_LEVEL` (default `INFO`). Every response carries
  `X-Request-ID`; the same ID is on its log lines in Vercel's log view.
- Alert rules for a Prometheus server: `deploy/monitoring/alerts.yml`; runbook: `docs/runbook.md`.
- Staff reads of VIN-level data each write an `access_log` row (no new variable).
- Secrets and rotation steps: `docs/security/secrets.md`.

On Vercel each function instance keeps its own request and model timing counts; the
backlog and delay gauges are read from the database on each scrape and are exact.

## Dependency upgrade (Turn 10)

`api/requirements.txt` now pins fastapi 0.168.1 with starlette 1.10.0, python-multipart
0.0.31 and pillow 13.0.0 (security fixes, `docs/security/README.md`). No new variables;
redeploy to pick them up.

## Scale profile (Turn 10, optional, not on Vercel)

The scale profile (Kafka or Redpanda queue, Iceberg lakehouse with Trino, dbt, Airflow,
MLflow, ONNX model service, Evidently) runs beside the app, never inside the Vercel
function. Each swap is a configuration change; leaving the variables unset keeps the pilot
path. Variables: `.env.example` (Turn 10 scale block). How to start it and when to flip
each part: `docs/scale.md`.

## Battery Network (finals, optional)

Off by default. Settings: `FEATURE_BULK_CONNECTOR`, `FEATURE_BATTERY_LEDGER`, `FEATURE_COHORT_MODEL`, `FEATURE_TEKION_LEARN` (synthetic sandbox only), `LEDGER_SALT`, `B2_ENDPOINT`, `B2_BUCKET`, `B2_KEY_ID`, `B2_APPLICATION_KEY`, and optionally `B2_REGION`, `NETWORK_STORE_DIR`, `INGEST_MEMORY`, `INGEST_THREADS`. The steps are in `docs/finals/DEPLOY_CHECKLIST.md`. The bucket can be the one for photos: exports go under `battery-network/`.

## Schema `core` (plan step 7, off by default)

The main facts (dealers, vehicles, values, packs, readings, mileage, predictions, appraisals)
also have real tables in a Postgres schema called `core`. Deploying this code changes nothing
by itself: the app never creates those tables, and it writes them only with `CORE_WRITES=on`.

Do not run this on the live database until Sneha and Vamika both say yes. From a machine with
the repo, with `DATABASE_URL` set to the **direct** (not pooled) address:

1. `.venv/bin/alembic upgrade head` creates the empty tables.
2. `.venv/bin/python -m scripts.platform.core_backfill` copies every record and compares both
   copies. It must end with `0 differences or failures`.
3. Set `CORE_WRITES=on` in Vercel and redeploy. New saves now go to both.
4. Run step 2 again, to pick up anything saved in between.
5. Later checks: `.venv/bin/python -m scripts.platform.core_backfill --compare` (changes nothing).

**Switch back:** remove `CORE_WRITES` and redeploy. Every save still goes to `records`, so
nothing is lost. Before switching on again, repeat step 2.

If `CORE_WRITES` is on but the tables are missing, the app keeps running on `records` and logs
an error.

## Learning loop (plan step 8, off by default)

`LEARNING_LOOP=on` starts saving predictions and their outcomes as new records. It needs no
migration. Schedule `scripts.jobs run learning_loop` once a day with the same setting.
**Switch back:** remove the setting. Saved rows stay and nothing reads them.

## Start-up and manual changes

Start-up only adds tables, columns, indexes and policies. Anything that changes stored data is
run by hand with `python -m scripts.platform.manual_migrations <step>`. It says what would
change, and changes it only with `--yes`. Back up first. Both of us must agree before it runs on the live database.

| Step | What it does | Before it |
| --- | --- | --- |
| `record-keys` | Rebuilds a `records` table from before dealers were kept apart | Back up |
| `reading-methods` | Marks old tool reports as BMS values | Back up |
| `raw-events` | Stores webhook payloads as JSONB and their times as TIMESTAMPTZ | Stop the worker. Drop the dbt views it names, then run `dbt build` after |
| `raw-events-undo` | Back to text | The same |
| `roles` | Separate database users, and the consented views for training | Run one agent appraisal first. See "Separate database users" |
| `roles-undo` | Gives the tables back to this user | |

Also run only by hand: `scripts.platform.core_backfill`, `scripts.platform.move_photos`,
`scripts.platform.delete_dealer` and `scripts.platform.backup restore`.

## Reading from `core` (plan step 9, off by default)

Do the five steps under "Schema `core`" first. `alembic upgrade head` now also creates visits,
deals, reports, photo records, consent and the two logs. If step 7's tables are already there,
run `upgrade head` and the backfill again.

1. The last compare must show 0 differences.
2. Set `CORE_READS` to one type, for example `vehicle`, and redeploy. Check the screens.
3. Add types one at a time, or use `all`.

**Switch back:** remove `CORE_READS` and redeploy. No data moves, because every save still goes to
both copies. Nothing reads `core` unless `CORE_WRITES=on`, so stale rows are never shown.

To check every screen both ways on a laptop:

```sh
npm run test:e2e
TEST_DATABASE_URL=postgresql://.../voltvault_test .venv/bin/python -m scripts.e2e_core
```

## Photos in a private bucket (plan step 9, off by default)

1. Create a **private** Backblaze B2 bucket on the free plan, without a card. Turn on its default encryption.
2. Create an application key limited to that bucket, with read and write.
3. Set `B2_ENDPOINT`, `B2_BUCKET`, `B2_KEY_ID` and `B2_APPLICATION_KEY`, then `B2_PHOTOS=on`. Redeploy.
   New photos go to the bucket. If it fails or is full, the photo goes to the database instead.
4. To copy the old photos, from a machine with the same settings: `python -m scripts.platform.move_photos`
   counts them, `--yes` copies them, `--check` reads every one back. The database copies stay.

**Switch back:** remove `B2_PHOTOS` but **keep the other `B2_` settings**. Photos taken while it was
on exist only in the bucket, and are read from there.

`scripts.platform.delete_dealer` removes a leaving dealer's photos from the bucket. A demo reset
and the API's own deletion request do not.

To test against a local S3 server, set `B2_TEST_ENDPOINT`, `B2_TEST_BUCKET`, `B2_TEST_KEY_ID` and
`B2_TEST_APPLICATION_KEY`, then run `pytest apps/api/tests/test_photos.py`.

## Separate workers (plan step 11)

`WEBHOOK_DRAIN` is `on` by default: the webhook processes events right after it stores them. Set it
to `off` only when worker processes run all the time (`docs/scale.md`).

## Data care (plan step 12, off by default)

| Setting | Default | Where |
| --- | --- | --- |
| `STRIP_NOTE_NAMES` | off | App and worker. Applies to notes that arrive after it is on |
| `RETENTION`, `RAW_EVENT_DAYS`, `ACCESS_LOG_DAYS` | off, 90, 365 | Worker. Needs `OBJECT_STORE_URL`. Dealers must agree first |
| `BACKUPS`, `BACKUP_KEY`, `BACKUP_KEEP_DAYS` | off, empty, 30 | Worker, never Vercel. Needs the `B2_` settings, `pg_dump` and `pip install -r apps/api/requirements-platform.txt` |
| `STARTUP_MIGRATIONS` | on | `off` for the app and worker users below |
| `TRAINING_VIEWS` | off | `on` for the training user only |

`scripts.jobs` runs `backup` at 08:40 UTC and `retention` at 08:50 UTC. Both do nothing while off.
`B2_MAX_BYTES` stops a backup when the whole bucket would pass it. Photos count only themselves, so
photos and backups together can pass it: keep an eye on the bucket. Steps for a restore, a deletion
and each failure are in `docs/runbook.md`.

## Separate database users (plan step 12, by hand)

| Group | For | May not |
| --- | --- | --- |
| `voltvault_app` | The website | Change tables, read the training views, alter a deletion receipt |
| `voltvault_worker` | The worker and its jobs | Change tables, read report links, agent runs or receipts |
| `voltvault_training` | Training | Read anything but the views of consented dealers, write anything |
| `voltvault_migrations` | Migrations, backfill, manual scripts | Create users or databases |

Deletion, the backfill and the manual scripts run as the migrations user. Backups need the database
owner, because they read every dealer's rows.

1. Open the app once and run one agent appraisal, so every table exists. Back up.
2. With the owner's `DATABASE_URL`: `python -m scripts.platform.manual_migrations roles` shows what it finds, `--yes` does it.
3. Make the logins, each with its own password from the password manager:
   `CREATE ROLE vv_app LOGIN PASSWORD '...' IN ROLE voltvault_app;` and the same for the others.
   For training, also `ALTER ROLE vv_training SET default_transaction_read_only = on;`
4. Give the app and the worker their own `DATABASE_URL` and `STARTUP_MIGRATIONS=off`. Redeploy.
5. Give the training machine its own `DATABASE_URL` and `TRAINING_VIEWS=on`.

**Switch back:** the old `DATABASE_URL` still works. Remove `STARTUP_MIGRATIONS`, then run
`roles-undo --yes`.

## Training machine

`ML_DATABASE_URL`, `ML_STORE_URL`, `ML_S3_ENDPOINT`, `ML_S3_KEY_ID` and `ML_S3_SECRET` belong to
`scripts/ml` on the private training machine (`.env.ml`). The app never reads them. Do not set them
in Vercel.
