# Turn 10: scale profile, security, observability, production requirements, release

Read `CLAUDE.md`, `docs/TECH_PLAN.md` (sections "Layers and tools", "Production requirements", "Security", "Observability", "Rollout", "Build order") and PROGRESS.md. Branch `semifinal`.

## 10.1 Scale profile (the "Scale" column)

Keep the pilot path as the default. Add a runnable scale profile behind interfaces, so each swap is a configuration change, not a rewrite:
- **Queue:** a `Queue` interface with a Postgres implementation (default) and a Kafka/Redpanda implementation (`QUEUE_BACKEND=kafka`).
- **Lakehouse:** raw events copied to S3-compatible storage (MinIO locally) as Apache Iceberg tables, queryable with Trino; `scripts/platform/lakehouse_export.py`.
- **Transforms:** a dbt project, `dbt/`, that builds the clean tables from raw events with dbt tests mirroring the Python mapping tests.
- **Scheduling:** Airflow DAGs in `airflow/dags/` for backfill, reconcile, nightly training, drift and RO extraction evaluation. The same jobs stay runnable from cron.
- **Model registry:** MLflow tracking and registry. Training scripts log runs and artefacts; `model_registry.json` stays the serving source and is synced from MLflow.
- **Model serving:** an ONNX Runtime service, `apps/model_service/`, for models that can't be exported to JSON, with the same API shape as the in-process models.
- **Drift reports:** Evidently reports generated nightly alongside `drift.py`.
- **Compose:** `docker-compose.scale.yml` starts the whole profile locally. `docs/scale.md` explains each "Move when" trigger and how to flip it.

## 10.2 Security

- Secrets only from env or a secrets manager (document AWS Secrets Manager or Vercel env), with rotation steps documented.
- Webhook signatures enforced; rejected requests logged.
- PostgreSQL row-level security already from Turn 6; staff access logging, meaning an audit row for every staff read of VIN-level data.
- **Automated security testing,** recorded in `docs/security/`:
  - `pip-audit`, `npm audit`, `bandit` and `semgrep` (OWASP rules);
  - an OWASP ZAP baseline scan against the local stack;
  - an authenticated API fuzz with `schemathesis` from the OpenAPI schema.
  - Fix every high or critical finding and document any that remain.
- `docs/security/pen-test-scope.md` covers the external pen test. `docs/security/soc2-readiness.md` maps existing controls to SOC 2 Type I criteria. Neither is claimed as complete.

## 10.3 Observability

- Structured JSON logs with request IDs; `/api/metrics` (Prometheus format) for event delay, backlog, outbox retries, agent run times and model latency.
- Alert rules for the thresholds in TECH_PLAN; `docs/runbook.md` complete.
- Performance check: appraisal response under 2 s with models only, measured with a load script (`scripts/perf/appraisal_load.py`). Record p50 and p95.

## 10.4 Production requirements checklist

Verify each row of TECH_PLAN's "Production requirements" table and the "Rollout" steps with a test or a document link. Write `docs/semifinal/PLAN_COMPLETION.md`: every TECH_PLAN item and every build-order task (1 to 14), each with status, evidence (file, test or report) and the real metric where one exists.

## 10.5 Release

- Update the Technology page, README, `facts.ts`, the "How?" panels, the demo script and the jury answers to the final state. Every number comes from the reports.
- Merge the latest `origin/main` into `semifinal` (fetch only, never push). Resolve conflicts and rerun everything.
- Full verification: pytest (SQLite, plus PostgreSQL if available), Playwright Chromium and WebKit mobile, axe, the smoke script locally (`--write --reset`), and the security scans.
- Record real counts in TECH_PLAN rule 13 and PROGRESS.md.
- Write `docs/semifinal/PR_DESCRIPTION.md` for the pull request to `itsvamz/VoltVault-Tekion`. It covers:
  - what changed, by turn;
  - the migration and env steps (link DEPLOY.md);
  - the Vercel setup Vamika must do before merging to production (Neon, env vars, reset, `/api/health` shows `persistent: true`);
  - the separate services and how to deploy them: agent service if split, APC sandbox, model service, scale profile;
  - test results.

## Acceptance

- [ ] `PLAN_COMPLETION.md` shows every plan item with evidence.
- [ ] All suites and scans pass.
- [ ] Commits on `semifinal`; no push.
