# Turn 1: make the deployment real (P0, do first)

Read `CLAUDE.md` first. Work on branch `semifinal`.

## Why

The production site looks fine but is not reliable for a live jury demo:

- **Data does not persist.** On Vercel, `store.py` falls back to `sqlite:////tmp/battery.db`. Each serverless instance has its own `/tmp`, so a reading captured or a report published during the demo can disappear on the next request. Uploaded photos go to `/tmp/uploads` and vanish the same way.
- **QR codes and PDF links point to localhost.** `link()` in `main.py` uses `PUBLIC_BASE_URL`, defaulting to `http://localhost:5173`. The live PDF currently prints `http://localhost:5173/r/<token>`. A judge scanning the QR gets a dead link.
- `api/requirements.txt` has no PostgreSQL driver, so setting `DATABASE_URL` on Vercel would fail.
- There is no safe way to reset the live demo to a clean state after rehearsals, and no quick way to see which configuration production is running.

## Tasks

### 1.1 PostgreSQL on Vercel

- Add `psycopg[binary]==3.2.9` to `api/requirements.txt`, matching `apps/api/requirements-postgres.txt`.
- In `store.py`, normalise the URL. `postgres://` and plain `postgresql://` become `postgresql+psycopg://`, and query parameters such as `sslmode=require` are kept.
- For PostgreSQL, set `connect_args={"prepare_threshold": None}` so it works behind a transaction-mode pooler (Neon's pooled URL). Use `poolclass=NullPool` when `VERCEL == "1"` so serverless instances do not hold stale connections.
- Keep the SQLite fallback on Vercel only when no `DATABASE_URL` is set. Make `/api/health` report it as non-persistent (see 1.5).
- `migrate()`, `seed()`, `seed_warranty_examples()`, `seed_metadata()` and `_seed_reports()` already run at import and take the advisory lock. Check they are idempotent and safe when two cold starts race on a fresh PostgreSQL database. Add a test for this if the existing reliability tests do not cover it.
- Run the full pytest suite against SQLite. If PostgreSQL is available locally (Docker `compose.yaml`, or a local `postgres` binary), also run it with `TEST_DATABASE_URL`. Record which you ran in PROGRESS.md.

### 1.2 Photos stored in the database, not on disk

- Replace the disk store in `adapters/files.py` with a database-backed store, used everywhere: local and Vercel.
- Store one record of kind `attachment_blob` per image, keyed by the existing SHA-256 id and dealer-scoped, holding base64 JPEG. This needs no new migration.
- Before storing, normalise every upload: apply EXIF transpose, convert to RGB, downscale so the longest side is at most 1600 px, and save as JPEG quality 85. The id stays the SHA-256 of the original upload bytes, so duplicate-photo detection keeps working.
- `GET /api/attachments/{id}` returns the bytes with `image/jpeg`, keeps the same role checks, and sends `Cache-Control: private, max-age=3600`.
- Backwards compatibility: if the blob record is missing but a legacy file exists in `data/uploads/`, serve the file.
- `adapters/extraction.extract()` needs a file path for the native or Tesseract subprocess. Write the blob to a `tempfile.NamedTemporaryFile`, run, then delete it.
- Tests: upload, then fetch through a fresh `Session` returns identical bytes; cross-dealer access still 404s; sales still 403s; the 8 MB and format validation are unchanged.

### 1.3 Correct public links in QR codes and PDFs

- Change `link(token)` to `link(token, request)`. Resolution order:
  1. `PUBLIC_BASE_URL` env, if set.
  2. Otherwise the request origin from `x-forwarded-proto` and `x-forwarded-host` (Vercel sets them), falling back to `request.base_url`. Accept it only if the origin is in `_allowed_origins` or matches the existing preview regex `https://.*-vamika-mendirattas-projects\.vercel\.app`, or the production host. This blocks host-header injection.
  3. Otherwise `https://volt-vault-tekion.vercel.app`.
- Update the `qr` and `pdf` routes to pass `request`. The link is computed when served, not stored, so existing reports are fixed automatically.
- Tests: with no env, a request with `x-forwarded-host: volt-vault-tekion.vercel.app` gives an `https://volt-vault-tekion.vercel.app/r/...` link; a forged host such as `evil.example` falls back to the production URL; the PDF bytes contain the resolved URL (use `pypdf` in dev requirements if the text is compressed).

### 1.4 Safe demo reset for rehearsals

- Add `POST /api/admin/reset-demo`. It is enabled only when `ADMIN_TOKEN` is set, and returns 404 when unset. It requires header `X-Admin-Token` and compares with `hmac.compare_digest`.
- It deletes records, public tokens and rate-limit rows for dealer `demo` only, then reruns `seed()`, `seed_warranty_examples()`, `seed_metadata()` and `_seed_reports()`. Seeded report tokens are deterministic, so existing QR codes keep working after a reset.
- Add `scripts/reset_remote.py BASE_URL`, which reads `ADMIN_TOKEN` from the environment.
- Tests: wrong or missing token gives 404 or 403 with no deletion; a correct token gives a clean, reseeded fleet with the same report tokens.

### 1.5 Production self-check

Extend `GET /api/health` with no secrets and no auth change:

```json
{"status":"ok","as_of":"...","demo":true,"database":"postgresql|sqlite","persistent":true,
 "public_base_url":"https://...","data_mode":"live|fixture","ai":{"vision":false,"chat":false},
 "commit":"<VERCEL_GIT_COMMIT_SHA first 7 chars or null>"}
```

`persistent` is false when running SQLite on Vercel.

### 1.6 Vercel config

- In `vercel.json`, give `api/index.py` `"maxDuration": 60`. Keep `includeFiles`.
- Default `AI_TIMEOUT_SECONDS` to 25 when `VERCEL == "1"` and the variable is unset, so a slow model cannot hit the function limit.
- Keep CORS as is. Same-origin requests on production need nothing new.

### 1.7 Deployment smoke script

Add `scripts/smoke_deploy.py BASE_URL [--write] [--reset]`. It uses `httpx` and keeps a cookie jar.

- **Read checks:**
  - `/api/health`: must be persistent, `public_base_url` must equal BASE_URL, and the commit is printed.
  - Sign in as each of the three roles.
  - `/api/vehicles` total is at least 26; `/api/circularity` loads.
  - One seeded public report loads, and its PDF contains BASE_URL.
- **`--write`:**
  - As technician, capture and confirm a reading on a seeded vehicle with a unique date.
  - Read the vehicle back 10 times and require the reading every time. This catches per-instance storage.
  - As manager, upload `data/seed/sample-health.png` and fetch it back 10 times.
  - As manager, create and publish a report, then fetch the public page and PDF.
- **`--reset`:** calls the admin reset at the end.
- It prints a pass/fail table and exits non-zero on any failure.

### 1.8 Docs

Create `docs/semifinal/DEPLOY.md` with the exact Vercel steps for the team:

- **Database:** in the Vercel project, open Storage and add a Neon Postgres database connected to Production and Preview. This creates `DATABASE_URL`.
- **Environment variables (Production and Preview):**
  - `SESSION_SECRET`: a 64-hex random value.
  - `COOKIE_SECURE=true`
  - `PUBLIC_BASE_URL=https://volt-vault-tekion.vercel.app`: Production only; previews derive their own.
  - `DEMO_MODE=true`
  - `ASSESSMENT_DATE=2026-12-17`
  - `DATA_MODE=live`
  - `ADMIN_TOKEN`: random.
  - Optional AI: `AI_BASE_URL`, `AI_API_KEY`, `AI_VISION_MODEL`, `AI_CHAT_MODEL`, `AI_TIMEOUT_SECONDS=25`.
- Redeploy after setting variables, then run the admin reset once so the database seeds with the new clock.
- **Preview deployments:** Vercel Deployment Protection may block previews for people who are not signed in. Judges must use the production URL.

Update `.env.example` with `ADMIN_TOKEN` and `COOKIE_SECURE`.

## Acceptance

- [ ] pytest, ruff, typecheck, build and format check all pass; new tests cover 1.1 to 1.4.
- [ ] Locally, `DATABASE_URL` pointing at PostgreSQL gives a working app end to end (if PostgreSQL is available).
- [ ] `smoke_deploy.py http://127.0.0.1:5173 --write` passes against a local run.
- [ ] Commits pushed to `origin semifinal`. Vercel builds a preview, and the team runs the smoke script against it once the env vars from DEPLOY.md are set.
- [ ] PROGRESS.md lists exactly what the team must click in Vercel, and in what order.

Stop after this turn and report.
