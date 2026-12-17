# Security testing (Turn 10.2)

Scans run on 15 Dec 2026 on branch `semifinal`. Raw output is in `scans/`; rerun with
`scripts/security/run_scans.sh` (`FUZZ=1` for the API fuzz, `ZAP=1` for the ZAP baseline). Every high or critical
finding was fixed. Medium findings were reviewed one by one; none is exploitable, and
each is listed below with the reason.

| Scan | Scope | Result |
| --- | --- | --- |
| pip-audit | `api/requirements.txt` (the Vercel function) | First run: 3 packages with known advisories (python-multipart 0.0.20, pillow 11.2.1, starlette 0.46.2). Fixed by upgrading to python-multipart 0.0.31, pillow 13.0.0, fastapi 0.168.1 with starlette 1.10.0. Rerun: no known vulnerabilities. |
| pip-audit | `apps/model_service/requirements.txt` + `requirements-ml.txt` | No known vulnerabilities |
| npm audit | `package-lock.json` | 0 vulnerabilities at any severity |
| bandit | `apps/`, `api/`, `scripts/` (13,665 lines) | 1 high fixed (below). After the fix: 0 high, 18 medium, 44 low |
| semgrep 1.189.0 | OWASP Top 10 and Python rule packs, 157 files | 29 findings, all reviewed (below) |
| schemathesis 4.36.1 | Authenticated fuzz of 55 of 62 operations as a manager, 2,291 generated requests | No crash, no auth bypass. Schema accuracy gaps listed below |
| OWASP ZAP 2.17.1 baseline | Production build with the `vercel.json` headers, API on PostgreSQL, passive scan with the standard and AJAX spiders, unauthenticated | 0 failures, 0 high, 63 rules passed. 1 medium, 4 low, 3 informational. Below |

## Fixed

- **Dependency advisories** (pip-audit): the three upgrades above. The upgrade moved
  FastAPI from 0.115 to 0.168 and Starlette to 1.x; all backend and browser tests pass on
  the new versions. The model service now uses a lifespan handler (Starlette 1.x has no
  `on_event`).
- **bandit B324 (high)**: MD5 in `scripts/ml/sources/zenodo.py` checks the download
  against Zenodo's published checksum. It is not a security use; marked
  `usedforsecurity=False`.
- **bandit B310 (medium)**: the model-service client now accepts only http(s) URLs
  (`apps/api/app/ml/model_service.py`, test `test_client_refuses_non_http_urls`).
- **Defence in depth**: `store.serialize_write` validates its lock wait before putting it
  into SQL, although every caller passes a constant.

## Security headers (added 17 Dec 2026)

ZAP found that the app sent no security headers. The API now adds them to every reply (`apps/api/app/security.py`), and `vercel.json` sends the same ones with the pages and files. `test_security_headers.py` keeps the two lists equal.

| Header | Value |
| --- | --- |
| X-Content-Type-Options | `nosniff` |
| Referrer-Policy | `strict-origin-when-cross-origin` |
| X-Frame-Options | `DENY` |
| Strict-Transport-Security | `max-age=31536000` |
| Permissions-Policy | Camera (VIN scan) and microphone (voice notes) allowed for our own pages. Location and payment blocked |
| Content-Security-Policy-Report-Only | Our own files, jsDelivr (Tesseract.js, ONNX runtime), Hugging Face (Transformers.js models) and Google Fonts |

| ZAP baseline, 17 Dec 2026 | Before | After |
| --- | --- | --- |
| High | 0 | 0 |
| Medium | 2 | 1 (no enforced content policy yet) |
| Low | 6 | 4 (three Cross-Origin headers, one timestamp in a library) |
| Rules passed | 60 | 63 |

**The content policy only reports.** The browser logs a violation and blocks nothing. With the same policy fully enforced on a local copy, the camera VIN scan, the photo reading and the help search all worked, and the only thing blocked was Google Fonts, which is now allowed. A voice note gave no text in that test, with or without the policy, so voice is not confirmed.

**Next:** check the headers on a Vercel deployment, then rename the header to `Content-Security-Policy`. The Cross-Origin headers are left out: they could block the files loaded from jsDelivr and Hugging Face.

To repeat the scan: `ZAP=1 scripts/security/run_scans.sh`. It serves the production build with the headers from `vercel.json` (`scripts/security/serve_dist.py`).

## Reviewed, not exploitable

- **SQL built with f-strings** (bandit B608 x15, semgrep `avoid-sqlalchemy-text` x26):
  the interpolated parts are table and column names from module constants (`FIELDS`,
  the clean table list, the role name). Every value is a bound parameter, and no request
  data reaches an identifier.
- **Subprocess with an environment value** (semgrep, `adapters/extraction.py`): the OCR
  binary comes from `TESSERACT_BIN`, set by the operator. Arguments are a list (no shell),
  and the image path is a temporary file the server created.
- **XML parsing** (bandit B314 x2, `scripts/ml/sources/zenodo.py`): parses the Zenodo
  spreadsheet only after its MD5 matches the published value. It runs offline, never in
  the API.
- **urlretrieve** (bandit B310, `zenodo.py`): a constant https URL.
- **`fetch` over http** (semgrep, `scripts/capture_screenshots.ts`, `visual_pass.ts`):
  development scripts that call localhost.
- **Low** (bandit, 44): `assert` in scripts (11), `random` for synthetic fixtures (10),
  `subprocess` with argument lists in tooling (19), XML imports for the offline spreadsheet
  reader (2), and two false "hardcoded password" hits: the OAuth path `/oauth/token` and
  the sandbox's `token_type`.

## Fuzz results (schemathesis)

- **No server crash.** The one "server error" is the deliberate 503 from the webhook
  receiver when `APC_WEBHOOK_SECRET` is not set (the fuzz server had no secrets).
- **Loose typing accepted (6 operations):** Pydantic coerces values such as `"true"` to
  booleans. CSV import rows accept strings by design and report bad rows as skipped.
  Low impact; tightening the schemas is follow-up work.
- **Schema accuracy (49 undocumented status codes, 6 response mismatches):** the OpenAPI
  schema does not list the 400, 401, 403, 404 and 409 answers the routes give, or the
  pagination limits. Documentation gaps, not vulnerabilities; follow-up.
- Excluded from the fuzz: external lookups (they call public APIs), AI routes, the demo
  reset and the agent runs (they call the language model).

## Other controls checked in this turn

- Secrets: environment only, with rotation steps in `secrets.md`.
- Webhooks: signature and timestamp enforced; rejections logged and counted
  (`test_platform.py::test_signature_is_verified_and_failures_are_rejected_and_logged`,
  metric `voltvault_webhook_rejected_total`).
- Row-level security on the platform tables (Turn 6, `test_platform.py::test_row_level_security_blocks_cross_dealer_reads_and_writes`, run on PostgreSQL).
- Staff access logging: every staff read of VIN-level data writes an `access_log` row
  (`test_access_log.py`).
- `/api/metrics` needs a bearer token and uses no IDs or tokens as route labels.

See also `pen-test-scope.md` (external test, not yet done) and `soc2-readiness.md`
(control mapping, not an audit).
