# Turn 6: Tekion data platform (pilot) with an APC sandbox

Read `CLAUDE.md`, `docs/TECH_PLAN.md` (sections "Tekion data platform" and "For Tekion's engineers: integration contract"), and PROGRESS.md. Branch `semifinal`.

Tekion's real endpoint paths and payloads are partner-gated, so build against a local **APC sandbox** that implements the contract shape described in the plan. Keep every Tekion-specific field name in one mapping module, so real partner documentation slots in later without other changes.

## 6.1 APC sandbox

Create `apps/apc_sandbox/`, a small FastAPI app that runs locally and as an optional separate deployment. It provides:
- OAuth client-credentials token issue;
- paged list APIs for inventory, service repair orders and deals, with modified-since cursors and rate limits returning 429 with `Retry-After`;
- an appraisal write-back endpoint;
- webhook delivery with HMAC signatures, retries, occasional duplicates and out-of-order events (configurable);
- a per-dealer enable/disable switch.

Its data comes from a labelled synthetic generator, `scripts/sandbox/generate.py`. The generator writes 3 dealers with EV and non-EV vehicles, repair orders with free-text battery notes, trade-ins and later wholesale or retail outcomes. Mark every record `synthetic: true`.

## 6.2 Pilot platform in the main API

- **Receiver:** `POST /api/integrations/apc/webhooks/{dealer}` verifies the signature, writes one durable raw event, and acks in under 1 second. A failed signature gets 401 and is logged. The event ID is stored once (idempotency).
- **Raw events table:** `raw_events` with dealer, source, event id, type, received_at, payload, status and attempts. A nightly copy goes to object storage (`OBJECT_STORE_URL`: local folder by default, S3-compatible when set).
- **Worker:**
  - Claims events with `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL, with an equivalent on SQLite.
  - Drops non-EV records, maps fields, dedupes, and applies updates only when the modified time is newer.
  - Unmappable records go to a per-dealer error list with the reason.
  - It runs as `python -m scripts.platform.worker`, drains inline after each webhook (bounded), and exposes a manager "Process now" endpoint. Document the Vercel scheduling choice.
- **Clean tables (data contracts):** `vehicles`, `odometer_events`, `battery_readings`, `service_visits`, `deals`, `appraisals`, `data_consent`. Each row carries dealer_id, source, received_at and raw_event_id. Existing CSV imports move onto this path; the same tests pass.
- **Customer data removed** at the clean layer: names, phones, emails and addresses. A test asserts none survive.
- **Consent:** `data_consent` scopes (own use, pooled training) filter what training scripts may read. Test this.
- **Isolation:** dealer_id on every query. On PostgreSQL, add row-level security policies keyed on a per-request `SET LOCAL app.dealer`. Test cross-dealer reads fail.
- **Backfill and nightly reconcile:** a cursor-based pull from the sandbox within its rate limits, honouring `Retry-After`, scheduled off-peak per dealer time zone.
- **Outbox worker:** retries with exponential backoff and one idempotency key per appraisal version. "Waiting to sync" state shows in the UI. Point the existing APC push at the sandbox when `TEKION_APC_BASE_URL` targets it.
- **Kill switch:** disabling a dealer (in the sandbox or locally) stops reads and writes for that dealer within a minute.
- **Deletion requests:** a dealer leaving has their rows deleted, and training marks affected models for retraining.

## 6.3 Repair-order battery extraction (task 11)

- A LangChain structured-extraction step turns a free-text note into a candidate reading: value, unit, tool, date and measurement type.
- It uses the configured LLM. Without a key, it falls back to the existing rule parser.
- Charge level is rejected as health.
- Candidates are never used as labels until a person confirms them or they match a tool report.
- Evaluation: build a 500-note labelled set (synthetic, labelled as such) and report precision and recall per field in `docs/ml/reports/ro_extraction.json`. Re-run it in `nightly.py`.

## 6.4 Dealer status view and alerts

A manager page, "Tekion sync", shows per dealer:
- event delay;
- the unmapped records list;
- outbox backlog;
- last successful sync;
- the model versions in use;
- shadow mode or write-back status.

Thresholds raise in-app alerts, plus email if `ALERT_EMAIL` and an SMTP setting exist. Add `docs/runbook.md` covering each failure in the plan's reliability table.

## 6.5 Rollout modes

A per-dealer mode: `sandbox` → `shadow` (compute appraisals, post nothing, store a comparison with the dealer's own appraisal and the later sale value) → `write_back` (manager approves every post) → `pilot`. The shadow comparison report is a page and a JSON export.

## Tests

- Signature verification, idempotency, out-of-order handling and SKIP LOCKED concurrency.
- The mapping error list, PII removal, consent filter, RLS, backoff, kill switch and deletion.
- An end-to-end test: sandbox webhook → clean tables → agent appraisal → approval → write-back received by the sandbox.

## Acceptance

- [ ] All suites pass. `docker compose` or a script starts the API, worker and sandbox together locally.
- [ ] Commits on `semifinal`. PROGRESS.md updated.
