# Runbook: Tekion data platform

One section per failure in TECH_PLAN "Reliability", plus the alerts the "Tekion data integration"
page raises. Alerts open when a threshold is crossed and clear themselves when it no
longer is. With `ALERT_EMAIL` and `SMTP_HOST` set, each new alert is emailed once.

Where to look:
- **Metrics:** `GET /api/metrics` with `Authorization: Bearer $METRICS_TOKEN` (Prometheus text). Alert rules: `deploy/monitoring/alerts.yml`.
- **Logs:** one JSON line per request with `request_id`, route, status and time in ms. Give support the `X-Request-ID` from the failing response.
- **Tekion data integration page** (manager): delay, unmapped list, outbox, alerts, mode, switch.
- **All dealers at once** (support): `DATABASE_URL=... .venv/bin/python -m scripts.platform.worker status`.
- **Raw events:** table `raw_events` (`status`: pending, processing, done, dropped, stale, error; `outcome` says why).

## VoltVault is down

What happens: Tekion retries webhooks under its own policy. Anything it gives up on is
caught by the nightly reconcile. The dealer's work in Tekion is not affected.

After recovery:
1. Check `GET /api/health`.
2. Start the worker if it is not running: `python -m scripts.platform.worker`.
3. To fill the gap at once rather than at the next off-peak window: `python -m scripts.platform.worker reconcile --dealer <id>`. It pulls only records changed since the cursor, within the rate limit.
4. Event delay on the page should fall to 0 s within a few minutes.

## Tekion is down or rate-limits us (alerts `outbox_delay`, `outbox_backlog`, `outbox_failed`)

What happens: approved appraisals stay in the outbox as "Waiting to sync" and retry with
backoff (30 s doubling to 1 h). Each retry sends the same idempotency key, so Tekion
never records a second appraisal. The puller sleeps for `Retry-After` on 429.

Steps:
1. Check Tekion's status and our credentials. Auth failures show as `APC request failed: HTTPStatusError` in the outbox reason.
2. Leave retries running. Nothing is lost.
3. After 10 attempts an entry shows "Stopped retrying" (`outbox_failed`). When Tekion is back, press **Retry** on the entry, or **Process now**.
4. Alert thresholds: oldest waiting entry over 5 min, or more than 10 waiting.

## Duplicate or out-of-order events

What happens: the event id is stored once per dealer and source, so repeats are
acknowledged and dropped. An update whose modified time is not newer than the stored
row ends as `stale` and changes nothing.

Steps: none needed. A rising `stale` count on the page is normal under reordering. To
check one record, compare `raw_events.outcome` for its events.

## A record that can't be mapped (alert `unmapped`)

What happens: it goes to the dealer's unmapped list with the reason (missing VIN, no
fuel type, unknown event type, missing modified time, and so on). It is never guessed.

Steps:
1. Read the reason on the Tekion data integration page.
2. A data problem at the dealer (for example no VIN): ask the dealer to fix it in Tekion. The next update or reconcile brings the record in.
3. A new or changed Tekion field: change `apps/api/app/platform/apc.py` only, add a test, deploy. Then re-send the event or reconcile.

## Events wait too long (alert `event_delay`)

Threshold: the oldest unprocessed event is over 5 minutes old (plan target: event to app
under 5 minutes).

Steps:
1. Press **Process now**, or check that the worker is running.
2. If events stay pending, look for repeated `Processing failed` reasons in the logs. After 5 attempts an event moves to the unmapped list.
3. A claim held by a dead worker is released after 10 minutes.
4. Lag above 5 minutes at peak for days is the plan's trigger to move the queue to Kafka or SQS. The switch is `QUEUE_BACKEND=kafka` (docs/scale.md).

## Appraisals are slow (alert `VoltVaultSlowAppraisal`)

Threshold: p95 of `/api/vehicles` views above 2 s (plan target: appraisal response under
2 s, models only). `VoltVaultAgentSlow` is the agent's own run time: the AI text can
follow the numbers, and after `AI_TIMEOUT_SECONDS` the template explanation is used.

Steps:
1. Read `voltvault_model_seconds` by `model` (H, L, P) on `/api/metrics` to see which model is slow.
2. Look up slow requests in the logs by `request_id` (every response carries it as `X-Request-ID`).
3. Re-run `scripts/perf/appraisal_load.py` against the deployment and compare with the recorded p50 and p95 (PROGRESS.md).
4. A database far from the function region adds a round trip per read: check the Neon region matches Vercel's.
5. If the agent alone is slow, check the AI provider's status; nothing to do for the numbers, which never wait for it.

## A bad model release

What happens: every offer, decision and outbox payload records the model versions that
produced it. The Tekion data integration page shows the versions in use.

Steps:
1. Roll back the model files (`apps/api/app/*.json`, the registry) with one revert commit and redeploy.
2. Find affected appraisals in the `appraisals` table by `model_versions`.
3. Re-run affected appraisals from the desk if a manager wants them revised. Each new version has its own idempotency key.

## A dealer turned VoltVault off (alert `disabled`)

What happens: reads and writes stop at once. The receiver refuses events with 403, the
worker and puller skip the dealer, and appraisals wait in the outbox.

Steps: nothing to fix on our side. When the dealer turns it back on, press **Turn back
on**, then **Process now** and run a reconcile to catch up.

## Webhook signatures fail (alert `signatures`)

What happens: the request gets 401, nothing is stored, and a warning is logged with the
dealer id.

Steps:
1. A few failures can be a scan. Many failures usually mean a rotated secret.
2. Check that `APC_WEBHOOK_SECRET` matches the sender's secret. In the sandbox that is `SANDBOX_WEBHOOK_SECRET`.
3. Check the sender's clock. Timestamps more than 5 minutes off are refused.

## A dealer leaves (deletion request)

One job removes everything: records and `core`, public report links, agent runs with their
checkpoints, the Tekion tables, photos (database and bucket), the raw-event archive and the
Iceberg copy. It cannot be undone. On the live database it needs a yes from both of us.

1. Count first. This changes nothing:
   `python -m scripts.platform.delete_dealer --dealer <id> --no-lakehouse`
2. Delete: add `--by "<who asked>" --yes`.
3. Keep the receipt it prints. It is also in `platform_deletions`, with counts only.

- If the Iceberg copy is in use, set `ICEBERG_CATALOG_URI` and its storage settings, and run the job with `.venv-scale/bin/python` without `--no-lakehouse`. Old snapshots of the table go too, for every dealer.
- The same `B2_` and `OBJECT_STORE_URL` settings as the app must be set. The job stops before the database if storage cannot be reached. Run it again.
- It marks H, L and P in `retrain_marks` if the dealer had pooled consent, and the dealer's calibration.
- **Backups** cannot be edited. The receipt's `backups_expire` is the day the last one with this dealer is gone.

The dealer's manager can also send `POST /api/integrations/apc/delete-dealer-data` with
`{"confirm": "<dealer id>"}`. That removes only the Tekion data and the records that came from it.

## Restore a backup

A backup is one encrypted file in the private bucket. You need `BACKUP_KEY` and the `B2_` settings
from the password manager, and `pg_restore` of the same version as the database or newer.

1. `python -m scripts.platform.backup list` and pick the newest from before the problem.
2. Create a **new, empty** database. Never restore over the live one; the script refuses it.
3. `RESTORE_DATABASE_URL='<new database, direct address>' python -m scripts.platform.backup restore backups/<name>.vvb`
4. Start the app on the new database, with `PUBLIC_BASE_URL` set to its address, and run `python scripts/smoke_deploy.py <address> --write --reset`. All 13 checks must pass. `--write` and `--reset` change demo data, so use them on a copy, not on a database that is about to go live. There, run it without them.
5. Delete again every dealer whose `platform_deletions.at` in the old database is later than the backup. If the old database is gone, use the receipts you kept.
6. If separate database users are in use, run `python -m scripts.platform.manual_migrations roles --yes` on the new database.
7. Point `DATABASE_URL` at it and redeploy. Both of us must say yes.

Photos in the bucket are not in the backup. They are still in the bucket.

No `pg_dump` on this computer? Use the one in a local Docker database:

```sh
export PG_DUMP='docker compose exec -T -e PGPASSWORD db pg_dump'
export PG_RESTORE='docker compose exec -T -e PGPASSWORD db pg_restore'
```

## The nightly backup fails

`scripts.platform.backup run` exits 1 and says why.
- **`would pass its limit`**: the bucket holds too much. Nothing was uploaded and no old backup was removed. Lower `BACKUP_KEEP_DAYS`, or raise `B2_MAX_BYTES` within the free plan.
- **`row-level security`**: the database user may not read every dealer's rows. Use the owner, or a user with `BYPASSRLS`.
- **`could not be read back`**: do not trust that file. Run it again.

## Data is kept too long, or a retention run fails

With `RETENTION=on`, the daily job copies raw events older than `RAW_EVENT_DAYS` (90) to
`OBJECT_STORE_URL`, checks the copy, then deletes them. Access logs go after `ACCESS_LOG_DAYS`
(365). A day with a waiting event is left for the next run. If the copy does not hold every event,
nothing from that day is deleted and the job stops with an error.

## A database user is refused something

Each part of the system has its own user (`apps/api/app/platform/roles.py` lists the rights).
After a migration that adds a table, run `manual_migrations roles --yes` again. To go back, run
`roles-undo --yes` and use the old `DATABASE_URL`.
