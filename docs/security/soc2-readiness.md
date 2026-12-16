# SOC 2 Type I readiness: control mapping

**Status: readiness notes only. No audit has been done, and VoltVault does not claim
SOC 2 compliance.** This maps controls that exist in the code and docs today to the
Trust Services Criteria (Security, plus Availability and Confidentiality), and lists the
gaps an auditor would raise.

| Criterion | Control in place | Evidence | Gap |
| --- | --- | --- | --- |
| CC6.1 Logical access | Signed, expiring session cookies; role checks on every staff route; dealer scoping | `apps/api/app/main.py` (`actor`, `permit`); `test_reliability.py`, `test_platform.py::test_dealer_isolation_on_every_read` | Demo roles are chosen, not authenticated. A pilot needs real sign-in (SSO) and named users |
| CC6.1 Data segregation | PostgreSQL row-level security per dealer on platform tables | `apps/api/app/platform/schema.py`; `test_platform.py::test_row_level_security_blocks_cross_dealer_reads_and_writes` | The aggregate `records` table relies on application scoping, not RLS |
| CC6.2/6.3 Access changes | Roles are fixed in code | `permit` calls | No user provisioning or periodic access review yet |
| CC6.6 External boundaries | Webhook HMAC and timestamp; CORS allow-list; origin check on writes; public reports allow-listed with masked VINs | `platform/receiver.py`, `main.py`; `test_platform.py`, `test_workflow.py::test_public_token_other_dealer_and_rate_limit` | No WAF; rate limits only on public reports |
| CC6.7 Data in transit | HTTPS on Vercel; TLS to Neon | Vercel and Neon defaults | Document certificate and TLS settings |
| CC6.8 Malicious software | Dependency scans (pip-audit, npm audit), static analysis (bandit, semgrep) | `docs/security/README.md`, `scripts/security/run_scans.sh` | Not yet in CI on every pull request |
| CC7.1 Detection | Structured logs with request IDs; Prometheus metrics; alert rules | `observability.py`, `deploy/monitoring/alerts.yml` | No log retention policy or SIEM |
| CC7.2 Monitoring | In-app alerts and email; staff access log of VIN-level reads | `platform/status.py`, `access_log` rows; `test_access_log.py` | No review routine for the access log |
| CC7.3–7.5 Incident response | Runbook per failure | `docs/runbook.md` | No written incident response plan with roles and timelines |
| CC8.1 Change management | Branch work, one focused commit per task, tests and scans before each commit, reviewed pull requests | `CLAUDE.md` rules, PR description | Branch protection and required reviews to be set on GitHub |
| CC9.2 Vendors | Tekion, Vercel, Neon, AI providers named in docs | `docs/TECH_PLAN.md`, `docs/data-licences.md` | No vendor risk assessments |
| A1.2 Availability | Outbox retries with backoff; nightly reconcile; health endpoint | `platform/outbox.py`, `/api/health` | Backups and restore test not documented; 99.5% target not yet measured |
| C1.1 Confidentiality | Customer contact data removed before storage; sales never sees internal pricing; buyer reports immutable and masked | `apc.strip_pii`; `test_platform.py::test_customer_data_never_reaches_the_clean_layer`, `test_workflow.py::test_full_workflow_and_privacy` | Data retention schedule beyond the deletion request flow |
| C1.2 Disposal | Dealer deletion across raw, clean and model tables | `platform/governance.delete_dealer`; runbook "A dealer leaves" | Deletion certificate for the dealer |

## Before a Type I audit

1. Real authentication and named users, with an access review.
2. Written policies: information security, incident response, change management, vendor management, data retention.
3. Scans in CI on every pull request; branch protection.
4. Backups with a tested restore.
5. The external pen test (`pen-test-scope.md`) with high and critical findings fixed.
