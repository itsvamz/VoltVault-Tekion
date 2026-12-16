# TECH_PLAN completion (Turn 10)

Every item in `docs/TECH_PLAN.md`, with its status, the evidence and the real metric
where one exists. Branch `semifinal`, 15 Dec 2026. Model numbers come from
`apps/api/app/data/model_registry.json` and `docs/ml/reports/`; test counts from the runs
recorded in `PROGRESS.md`.

**Status words:**
- **Done:** built, tested and in use.
- **Built, waits:** the code runs and is tested, but the plan's "done when" needs data
  or an approval we don't have yet. The thing waited for is named.
- **Waits:** not started, because it depends on something outside the team.
- **Not done:** in scope for us, but not built.

## The three models and the agent

| Item | Status | Evidence | Real metric |
| --- | --- | --- | --- |
| Model H: health from age and mileage | Done | `apps/api/app/health_model.py`, `docs/ml/reports/linear.json`, `test_health_model.py` | Error 2.22 points, 80.9% coverage, width 7.07, on 549 held-out cars from Czechia, Slovakia and Poland (development test) |
| Model H: BMS reading correction | Done | `reading_correction` in the registry, `docs/ml/reports/linear_reading.json` | Error 1.685, coverage 77.0%, width 4.79 (same 549 cars) |
| Model H challengers (quantile LightGBM, hierarchical Bayesian, per-group correction) | Done (all lost rule 9) | `docs/ml/reports/h_challengers.json`, `test_h_challengers.py` | Best: LightGBM with reading, error 1.352 vs 1.685, coverage 81.6%, width 4.37. Not adopted: coverage in the 7+ year group (24 cars) fell more than 5 points, 79.2% vs 87.5% (Turn 9) |
| Model L: remaining life | Done | `apps/api/app/forecast.py`, `docs/ml/reports/model_l.json`, `test_life.py` | Error 4.375, coverage 44.4%, width 5.86 on 9 German fleet vehicles with dynamometer tests (2014 to 2016). Small sample: shown with that label |
| Model L: state-space (Kalman) challenger | Done (lost) | `docs/ml/reports/model_l.json` `selection` | Error 5.428 vs 4.375; range wider (17.3 vs 5.9); not adopted |
| Model P: fair trade-in price | Built, waits (300 measured trade-ins) | `docs/ml/reports/model_p.json`, `test_model_p.py`; the dealer rule prices today | Not yet evaluated: 0 of 300 measured trade-ins |
| Appraisal agent (LangGraph + LangChain) | Done | `apps/api/app/agent/`, `test_agent.py` (pause and resume after restart, number check, claim check, fallback within one timeout) | Real local models: qwen3-vl:2b draft rejected by the claim check; qwen3:4b timed out at 26.6 s (template kept). Recorded in PROGRESS |

## Robustness rules

| Rule | Status | Evidence |
| --- | --- | --- |
| 1 Independent target | Done | Model H trains on measured capacity; the BMS reading is an input (`train_health_model.py`, `reading_correction`) |
| 2 Split by car | Done | `scripts/ml/evaluate.py` grouped splits; `test_ml_evaluation.py` |
| 3 Licences checked | Done | `docs/data-licences.md`; `test_data_licences.py::test_every_training_script_uses_cleared_data_only` |
| 4 Training domain stored | Done | `test_plan_rules.py::test_outside_the_training_domain_uses_the_fleet_prior_and_says_so`, `test_agent.py::test_out_of_domain_uses_the_prior_and_says_so` |
| 5 Grouped CV 5×3 with bootstrap CIs | Done | `scripts/ml/evaluate.py`; every report under `docs/ml/reports/` |
| 6 Locked test set | Built, waits (200 US Tekion tests) | `apps/api/app/ml/service_tests.py`, `apps/api/app/data/locked_test.json` (0 cars so far) |
| 7 External validation before US claims | Waits (same 200 tests) | `/api/ml/drift` `us_validation` says "Not yet evaluated" |
| 8 Baselines in every report | Done | `fleet_average.json`, `age_bins.json`, `linear.json` in each comparison |
| 9 Selection rule | Done | `h_common.decide`, `evaluate.selection`; every challenger report lists its reasons |
| 10 Coverage by use (80% health, 90% pricing) | Done | `pricing.py`; demo script and "How?" panels |
| 11 Held-out numbers only | Done | Registry labels; `test_model_registry.py` |
| 12 Failures are reported | Done | Registry statuses `challenger`, `retired`, `research` |
| 13 Tests stay green | Done | See "Test results" below |

## Tekion data platform

| Item | Status | Evidence | Real metric |
| --- | --- | --- | --- |
| Webhook receiver (signature, raw event, 200) | Done | `platform/receiver.py`; `test_platform.py::test_receiver_acknowledges_in_under_a_second`, `test_signature_is_verified_and_failures_are_rejected_and_logged` | |
| Queue (pilot: Postgres SKIP LOCKED) | Done | `test_platform.py::test_skip_locked_claims_never_overlap` (PostgreSQL 16.2) | |
| Queue (scale: Kafka or Redpanda) | Done (scale profile) | `platform/queue.py`, `test_scale_queue.py` incl. a real Redpanda round trip | |
| Backfill and reconcile | Done on our sandbox; Tekion's sandbox waits (task 7) | `test_backfill_pages_with_cursors_and_honours_retry_after`, `test_reconcile_runs_off_peak_in_the_dealers_time_zone` | |
| Storage (pilot: Postgres plus nightly raw copy) | Done | `platform/archive.py`; `test_nightly_copy_of_raw_events_goes_to_the_object_store` | |
| Storage (scale: Iceberg on S3, Trino) | Done | `scripts/platform/lakehouse_export.py` | 132 raw events written twice, 132 rows after the rerun (idempotent). Trino 479 reads the same table: 132 rows, 2 partitions, 132 distinct event IDs |
| Transforms (scale: dbt) | Done | `dbt/`, `scripts/scale/dbt_parity.py` | 9 models, 28 dbt tests passed; dbt and the Python worker identical on all 5 tables |
| Scheduling (cron and Airflow) | Done | `scripts/jobs.py`, `airflow/dags/voltvault_jobs.py`, `test_scale_profile.py` | 10 DAGs loaded in Airflow 3.1.5 with no import errors |
| Model versions (JSON registry and MLflow) | Done | `scripts/ml/mlflow_sync.py`, `scripts/ml/tracking.py` | 15 registered models pushed; `pull --check` found 0 differences |
| Model serving (ONNX Runtime service) | Done (scale profile) | `apps/model_service/`, `test_model_service.py` | Same answers as the in-process model on 546 of 549 held-out cars; 3 differ by more than 0.01 points (worst 0.374, float32 inputs). p50 3.5 ms, p95 4.5 ms per call |
| Drift monitoring and Evidently | Done | `apps/api/app/ml/drift.py`, `scripts/ml/drift_report.py`, `test_drift.py` | Real tests in the demo store: 0, so "Not yet evaluated" |
| Write-back (outbox, retries, idempotency) | Done | `test_outbox_retries_with_exponential_backoff_and_one_idempotency_key` | |
| Data contracts and lineage | Done | `test_every_clean_row_carries_its_lineage` | |
| Battery results inside repair orders | Built, waits (real labelled repair orders) | `docs/ml/reports/ro_extraction.json` | Synthetic notes, upper bound, not real-world performance: 500 notes; health value precision 1.0, recall 0.971; charge level accepted as health 0 times |
| Multi-dealer rules (isolation, RLS, consent, deletion) | Done | `test_dealer_isolation_on_every_read`, `test_row_level_security_blocks_cross_dealer_reads_and_writes`, `test_consent_scopes_filter_training_reads`, `test_deletion_removes_the_dealers_rows_and_marks_models_for_retraining` | |

## Integration contract

| Item | Status | Evidence |
| --- | --- | --- |
| Dealer control and data minimisation | Done | `test_local_kill_switch_stops_reads_and_writes`, `test_disabling_in_the_sandbox_stops_the_dealer_here`, `test_customer_data_never_reaches_the_clean_layer` |
| Load on Tekion (rate limits, Retry-After) | Done on our sandbox | `test_backfill_pages_with_cursors_and_honours_retry_after`, `test_apc_sandbox.py` |
| Reliability (duplicates, order, dead workers) | Done | `test_event_id_is_stored_once`, `test_out_of_order_updates_apply_only_when_newer`, `test_a_dead_workers_claim_is_released` |
| Contract versioning | Done | `docs/integration-boundaries.md` (`voltvault.battery-appraisal.v1`; within v1 fields are only added) |
| Security | Done for our scope; pen test waits | `docs/security/README.md` (scans, fixes), `secrets.md`, `test_access_log.py`; `pen-test-scope.md` (not done) |
| Observability | Done | `observability.py`, `/api/metrics`, `deploy/monitoring/alerts.yml`, `docs/runbook.md`; `test_observability.py` |

## Rollout

| Step | Status | Evidence |
| --- | --- | --- |
| 1 Sandbox | Done on our own APC sandbox; Tekion's sandbox waits (task 7) | `apps/apc_sandbox/`, `test_end_to_end_webhook_to_clean_tables_to_agent_to_write_back` |
| 2 Shadow mode, 1 dealer, 4 weeks | Built, waits (a pilot dealer) | `test_shadow_mode_posts_nothing_and_reports_the_comparison` |
| 3 Write-back, 1 dealer | Built, waits (step 2) | Outbox and approval tests above |
| 4 Pilot, 5–20 dealers | Waits (step 3 and 4 weeks within targets) | |
| 5 General availability | Waits (pen test, locked US test, Tekion review) | |

## Production requirements

| Requirement | Status | Evidence | Real metric |
| --- | --- | --- | --- |
| Model version on every offer | Done | `test_model_registry.py::test_an_old_decision_reproduces_from_its_stored_inputs` | |
| Drift monitoring | Done | `test_drift.py` (8 tests), nightly job and Evidently report | Not yet evaluated on real tests (0 in the demo store) |
| Scheduled retraining | Built, waits (real tests to retrain on) | `scripts/jobs.py` `nightly_training`, `scripts/ml/nightly.py`; selection rule enforced | |
| Domain guard | Done | Rule 4 tests above | |
| Data agreements | Built, waits (signed agreements) | `test_agreement_data_is_read_only_through_the_consent_filter`, `test_consent_scopes_filter_training_reads` | |
| Dataset licences | Done | `docs/data-licences.md`, `test_data_licences.py` | |
| Audit trail | Done | Agent traces and decisions (`test_agent.py`), audit rows, staff `access_log` (`test_access_log.py`) | |
| Event-to-app delay under 5 minutes | Done (alerting) | Alert `VoltVaultEventDelay`, in-app `event_delay` | Not yet measured on live Tekion events |
| Appraisal response under 2 s, models only | Done | `scripts/perf/appraisal_load.py` | PostgreSQL 16.2, current code (staff access log included): p50 68.4 ms, p95 88.2 ms, p99 201.2 ms; 400 requests, 8 concurrent, 38 vehicles, 0 errors. Earlier runs before the access-log change: SQLite p95 191.7 ms, PostgreSQL in Docker p95 192.3 ms |

## Build order

| # | Task | Status | Evidence | Real metric |
| --- | --- | --- | --- | --- |
| 1 | Evaluation harness | Done (Turn 4) | `scripts/ml/evaluate.py`, `test_ml_evaluation.py` | |
| 2 | Zenodo make and model check | Done (Turn 4): the record has none | `docs/ml/zenodo-columns.md` | |
| 3 | Tighten trend rule and price threshold | Done (Turn 4) | `test_plan_rules.py` | |
| 4 | Model L field datasets | Done (Turn 7) | `docs/data-licences.md`, `docs/ml/reports/model_l.json` | 9 labelled vehicles (RWTH) |
| 5 | Model L state-space model | Done (Turn 7): challenger, lost rule 9 | `model_l.json` `selection` | 5.428 vs 4.375 error |
| 6 | Appraisal agent | Done (Turn 5) | `test_agent.py` | |
| 7 | APC partner application and agreement | Waits (Tekion approval) | `docs/integration-boundaries.md` | |
| 8 | Pilot platform | Done (Turn 6) | `test_platform.py` | |
| 9 | APC mapping, backfill, reconcile, status view | Built, waits (Tekion's sandbox, task 7) | Our sandbox: `test_platform.py`, `test_apc_sandbox.py` | |
| 10 | Shadow mode 4 weeks | Built, waits (a pilot dealer) | `test_shadow_mode_posts_nothing_and_reports_the_comparison` | |
| 11 | Repair-order extraction | Built, waits (500 real labelled ROs) | `ro_extraction.json` | Synthetic only (see above) |
| 12 | Locked US test; challengers | Challengers done (Turn 9, all lost); locked test built, waits (200 tests) | `h_challengers.json`, `locked_test.json` | 0 of 200 US cars |
| 13 | Model P on trade-ins | Built, waits (300 measured trade-ins) | `model_p.json` | 0 of 300 |
| 14 | Write-back on, pilot, pen test | Waits (tasks 10 and 12; pen test scope written) | `docs/security/pen-test-scope.md` | |

## Turn 10 scale profile, security and observability

| Item | Status | Evidence |
| --- | --- | --- |
| Scale profile, staged Docker compose | Done | `docker-compose.scale.yml`, `docs/scale.md`; run results in PROGRESS |
| Security scans | Done | `docs/security/README.md`: pip-audit and npm audit clean after the upgrades; bandit 0 high; semgrep and schemathesis reviewed |
| OWASP ZAP baseline | Done; header findings open | `docs/security/scans/zap-baseline.json`: production build, 0 failures, 0 high, 60 passed; 2 medium and 4 low, all missing security headers, deferred until after the demo (`docs/security/README.md`) |
| SOC 2 readiness, pen-test scope | Written, not claimed complete | `docs/security/soc2-readiness.md`, `pen-test-scope.md` |

## Test results (15 Dec 2026, after the FastAPI 0.168 / Starlette 1.x upgrade)

| Check | Result |
| --- | --- |
| pytest, SQLite | 316 passed, 3 skipped (row-level security needs PostgreSQL; ONNX parity and Redpanda need the scale environment) |
| pytest, PostgreSQL 16.2 | 317 passed, 2 skipped (ONNX parity, Redpanda; both passed in the scale environment) |
| Playwright, Chromium | 18 passed, 1 skipped (OCR journey needs a local OCR provider) |
| Playwright, WebKit mobile | 1 passed |
| axe WCAG A/AA | 0 violations on the 7 scanned views |
| `smoke_deploy.py --write --reset` on PostgreSQL | 13 passed, 0 failed |
| Demo script click-through (17 Dec clock) | Every figure matched the screen |
| ruff, typecheck, build, format check | Pass |
| Vercel function size (`check_function_size.py`) | 136.6 MB of 400 MB |
