# Tekion data platform (pilot)

What Turn 6 built, against the plan in `docs/TECH_PLAN.md` ("Tekion data platform" and
"For Tekion's engineers: integration contract"). Tekion's real APC paths and payloads are
partner-gated, so everything runs against our own **APC sandbox** with **synthetic data**.
The sandbox is not Tekion software, and nothing here implies Tekion endorsement.

## Pieces

| Piece | Where | What it does |
| --- | --- | --- |
| Mapping module | `apps/api/app/platform/apc.py` | The only file with Tekion-specific names: paths, headers, event types, field names (APC and CSV). Partner documentation changes this file only. |
| APC sandbox | `apps/apc_sandbox/main.py` | OAuth client credentials; paged inventory, repair-order and deal lists with modified-since cursors and 429 + `Retry-After`; idempotent appraisal write-back; signed webhooks with retries, duplicates and reordering; a per-dealer switch. |
| Generator | `scripts/sandbox/generate.py` | 3 dealers, EV and non-EV records, repair orders with free-text battery notes, trade-ins and later sales, all `synthetic: true`. Also the 500 labelled notes. `--check` fails if the committed files are stale. |
| Receiver | `platform/receiver.py`, `POST /api/integrations/apc/webhooks/{dealer}` | Verifies `X-APC-Signature` (HMAC-SHA256 of `timestamp.body`, 5-minute window), drops non-EV records and customer fields, stores one raw event per event id, acknowledges. Bad signatures get 401 and a log line. |
| Raw events | table `raw_events` | Dealer, source, event id (unique per dealer and source), type, received time, payload, status, attempts. |
| Worker | `platform/worker.py`, `python -m scripts.platform.worker` | Claims with `FOR UPDATE SKIP LOCKED` on PostgreSQL (`BEGIN IMMEDIATE` on SQLite), maps, applies rows only when newer, extracts repair-order notes, projects into the app, lists unmappable records. |
| Clean tables | `vehicles`, `odometer_events`, `battery_readings`, `service_visits`, `deals`, `appraisals`, `data_consent` | The data contracts. Every row has `dealer_id`, `source`, `received_at`, `raw_event_id`, `modified_at`, `synthetic`. |
| Projection | `platform/projection.py` | Clean rows into the app: vehicles need an ACV; only diagnostic tool reports become readings; note candidates become capture drafts a person confirms. |
| Outbox | `platform/outbox.py` | Delivery after commit, outside the write lock. Backoff 30 s, 1 min, 2 min, ... capped at 1 h; 10 attempts. One `Idempotency-Key` per appraisal version. |
| Reconcile | `platform/pull.py` | Cursor-based pull, honours `Retry-After`, runs 02:00 to 05:00 in the dealer's time zone, at most once per 20 h. The first pull is the backfill. |
| Governance | `platform/governance.py` | Consent scopes (`own_use`, `pooled_training`) and `training_rows()`, the only read path for training. Deletion requests with a receipt and retraining marks. |
| Shadow mode | `platform/shadow.py` | Our offer vs the dealer's appraisal vs the later sale. Page and JSON export. |
| Status and alerts | `platform/status.py`, "Tekion data integration" page | Event delay, unmapped list, outbox backlog, last successful sync, model versions, mode. Alerts in the app, and by email when `ALERT_EMAIL` and `SMTP_HOST` are set. |
| Raw copy | `platform/archive.py` | Nightly JSON-lines copy per dealer and day to `OBJECT_STORE_URL` (a folder, or S3-compatible). |
| RO extraction | `platform/ro_extract.py`, `scripts/platform/ro_eval.py` | LangChain structured output with the configured LLM, rule parser without one. Report: `docs/ml/reports/ro_extraction.json`. |

## Rules the code enforces

- **EV only.** Non-EV records are dropped at the receiver and again in the worker. A record that does not state its fuel type goes to the error list. It is never guessed. CSV inventory exports are taken as EV reports, as before.
- **No customer contact data.** Customer, buyer and owner fields, names, phones, emails and addresses are removed before the raw write. The clean mappers copy allow-listed fields only. `test_customer_data_never_reaches_the_clean_layer` checks every table.
- **Isolation.** Every query names `dealer_id`. On PostgreSQL the dealer tables have `dealer_isolation` policies on `current_setting('app.dealer')`. `schema.scoped()` sets it with `SET LOCAL` and switches to the non-owner role `voltvault_dealer` (created at migrate when the database user may create roles), so the policies bind even the table owner.
- **Out of order.** An update applies only when its modified time is newer than the stored one, so duplicates and older events end as `stale`.
- **Candidates are not labels.** A note's reading is a draft until a person confirms it on the Tekion data integration page, or until it matches a tool report on the same repair order. Charge level is always rejected as health.
- **Kill switch.** Turning a dealer off, on the Tekion data integration page or in APC (an `app.disabled` webhook, or a 403 `dealer_disabled` on a pull or post), stops reads and writes at once. The receiver refuses events, the worker and puller skip the dealer, and the outbox holds its appraisals.
- **Rollout modes.** `sandbox` (post to the sandbox), `shadow` (compute and compare, post nothing), `write_back` (a manager approves every post), `pilot` (the same, for 5 to 20 dealers).
- **CSV imports** now go through the same path: one raw event per row (source `csv_export`), the same mapping into clean tables, the same app result as before.

## Running it locally (no Docker)

```sh
./scripts/platform/run_local.sh            # sandbox :8100, API :8000, worker, web :5173
# Sign in as the manager, open Tekion data integration, Connect to the sandbox, then:
curl -X POST http://127.0.0.1:8100/sandbox/dealers/demo/deliver
.venv/bin/python -m scripts.platform.worker reconcile --dealer demo   # backfill now
```

It uses `DATABASE_URL` (local PostgreSQL) or `data/battery.db`. Connecting the demo dealer
adds synthetic sandbox cars to the demo fleet. A demo reset removes the platform rows
again, but not the projected cars, so use a scratch database for experiments
(`DATABASE_URL=sqlite:////tmp/stack.db`). `compose.yaml` also defines `sandbox` and
`worker` services as optional extras; they need Docker and were not run in Turn 6.

## Scheduling on Vercel

There is **no Vercel Cron job**. The receiver drains a bounded batch (25 events or 5 s)
in a background task after each acknowledgement, and "Process now" drains, retries the
outbox and refreshes shadow results by hand. Scheduled work (off-peak reconcile, outbox
retries after backoff, the nightly raw copy, alert checks) runs in
`python -m scripts.platform.worker` on a machine with the repo, pointed at the production
database: a scheduled container job in the pilot, as the plan's "Layers and tools" table
says. Reasons: Hobby-plan cron runs once a day at most, a reconcile pages APC for longer
than a request should run, and `boto3` for the S3 copy stays out of the function.

## Not done, on purpose

- No real Tekion endpoint, field name or rate limit is used. They come from the partner documentation (build-order task 7).
- The extraction scores (`docs/ml/reports/ro_extraction.json`) are on **synthetic notes, upper bound, not real-world performance**. The plan's 500 hand-labelled real repair orders are still needed.
- Shadow comparisons on sandbox data are synthetic and say so. Shadow mode at a real dealer is build-order task 10.
- Row-level security has a test, but it runs only against PostgreSQL (`TEST_DATABASE_URL`). See PROGRESS.md for whether it has run.
