# External penetration test: scope

**Status: not yet done.** This is the scope for an external tester before a real dealer
pilot. Nothing here has been tested by a third party.

## In scope

| Target | What to test |
| --- | --- |
| Web app (`https://volt-vault-tekion.vercel.app` or a dedicated pilot deployment) | Role separation (manager, technician, sales). Sales must never see internal pricing, override reasons or attachments. Session cookie handling, CSRF and origin checks |
| Staff API (`/api/*` with a session) | Authorisation on every route, dealer isolation, IDOR on vehicle, attachment, report and agent-run IDs, file upload (type, size, parsing), rate limits |
| Public buyer reports (`/api/public/reports/{token}`, PDF, QR) | Token guessing and enumeration, no internal IDs, prices or full VINs, expiry and revocation, rate limit |
| Tekion webhook receiver (`/api/integrations/apc/webhooks/{dealer}`) | Signature and timestamp checks, replay, oversized and malformed bodies, dealer spoofing |
| `/api/metrics` | Token required; no data beyond counts and timings |
| Data platform (PostgreSQL) | Row-level security between dealers using the app role; the worker's and dbt's roles |
| Agent (AI explanation) | Prompt injection through technician notes and uploaded documents; the number and claim checks must hold, and drafts must stay unapproved until a manager decides |
| Model service (scale profile, if deployed) | Token required, input validation, no file access |

## Out of scope

- Tekion's own systems and the APC sandbox's upstream (test only with Tekion's written permission).
- Vercel, Neon and AI provider infrastructure (their own programmes).
- Denial-of-service and load beyond the published rate limits.
- Social engineering of the team.

## Rules of engagement

- A dedicated pilot or staging deployment with synthetic data only, never a dealer's real data.
- Test accounts for each role, provided by the team; a separate `SESSION_SECRET` and database.
- Report findings to the team privately. Fix high and critical findings before the pilot,
  and retest them.

## Inputs for the tester

- `docs/TECH_PLAN.md` (Security, Privacy), `docs/security/README.md` (our own scans and
  their results), `docs/security/secrets.md`, `docs/runbook.md`.
- The OpenAPI schema at `/openapi.json` on the test deployment.
