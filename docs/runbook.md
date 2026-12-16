# Runbook: Tekion data platform

One section per failure in TECH_PLAN "Reliability", plus the alerts the "Tekion sync"
page raises. Alerts open when a threshold is crossed and clear themselves when it no
longer is. With `ALERT_EMAIL` and `SMTP_HOST` set, each new alert is emailed once.

Where to look:
- **Metrics:** `GET /api/metrics` with `Authorization: Bearer $METRICS_TOKEN` (Prometheus text). Alert rules: `deploy/monitoring/alerts.yml`.
- **Logs:** one JSON line per request with `request_id`, route, status and time in ms. Give support the `X-Request-ID` from the failing response.
- **Tekion sync page** (manager): delay, unmapped list, outbox, alerts, mode, switch.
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
1. Read the reason on the Tekion sync page.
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
produced it. The Tekion sync page shows the versions in use.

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

`POST /api/integrations/apc/delete-dealer-data` with `{"confirm": "<dealer id>"}` (the
dealer's manager). It deletes the dealer's platform rows and the app records that came
from Tekion. It writes a receipt (counts only) to `platform_deletions` and marks H, L and
P for retraining at the next cycle if the dealer had pooled consent. Open marks:
`governance.retrain_marks()`.
