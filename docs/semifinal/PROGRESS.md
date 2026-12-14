# Semifinal progress

## Turn 1: deployment (done 14 Dec 2026, branch `semifinal`)

### Needs the team, in this order

Full details are in [DEPLOY.md](DEPLOY.md).

0. **GitHub push access.** The push of `semifinal` was refused (HTTP 403 for
   `sneharc16`). Vamika: add `sneharc16` as a collaborator with write access
   (Settings → Collaborators), then Sneha runs `git push -u origin semifinal`.
   Vercel builds the preview from that push.
1. **Vercel → volt-vault-tekion → Storage → Create Database → Neon.** Connect it to
   **Production** and **Preview**. This creates `DATABASE_URL`.
2. **Settings → Environment Variables.** Add for Production and Preview:
   `SESSION_SECRET` (`openssl rand -hex 32`), `COOKIE_SECURE=true`, `DEMO_MODE=true`,
   `ASSESSMENT_DATE=2026-12-17`, `DATA_MODE=live`, `ADMIN_TOKEN` (`openssl rand -hex 24`).
   Add **Production only**: `PUBLIC_BASE_URL=https://volt-vault-tekion.vercel.app`.
   Optional AI: `AI_BASE_URL`, `AI_API_KEY`, `AI_VISION_MODEL`, `AI_CHAT_MODEL`.
3. **Deployments → latest `semifinal` preview → Redeploy.** Open
   `<preview URL>/api/health` and check `"database": "postgresql"` and
   `"persistent": true`.
4. **Smoke-test the preview.** If it asks you to log in, create a bypass secret under
   Settings → Deployment Protection → Protection Bypass for Automation:
   `VERCEL_AUTOMATION_BYPASS_SECRET=<secret> .venv/bin/python scripts/smoke_deploy.py <preview URL> --write`
5. **Merge `semifinal` into `main`.** Vercel deploys production. Then redeploy if any
   variable changed after the build.
6. **Reset production once** (seeds with the 17 Dec clock):
   `ADMIN_TOKEN=<value> .venv/bin/python scripts/reset_remote.py https://volt-vault-tekion.vercel.app`
7. **Smoke-test production, then reset again:**
   `.venv/bin/python scripts/smoke_deploy.py https://volt-vault-tekion.vercel.app --write`,
   then step 6 again.
8. **Phone check:** scan a seeded report's QR and confirm it opens
   `https://volt-vault-tekion.vercel.app/r/...`.

Previews and production share the Neon database unless Preview gets its own. A smoke
`--write` run or reset on a preview changes production data too, so always reset
production last.

### What changed

| Task | Change | Where |
|---|---|---|
| 1.1 | `psycopg[binary]==3.2.9` added to the Vercel requirements. `postgres://` and `postgresql://` become `postgresql+psycopg://`, with query parameters kept. PostgreSQL uses `prepare_threshold=None` (works behind Neon's pooler); Vercel uses `NullPool`. SQLite on Vercel without `DATABASE_URL` is reported as non-persistent. | `api/requirements.txt`, `apps/api/app/store.py` |
| 1.1 | Startup migrate and seeding wait up to 60 s for the advisory lock (requests still wait 5 s), so a cold start queued behind another instance seeding over the network does not fail at import. `seed_metadata()` reads existing packs and sources once instead of one query per record, which cuts cold-start round trips to Neon. | `store.py` |
| 1.2 | Photos are stored in the database as `attachment_blob` records (dealer-scoped, base64 JPEG, id = SHA-256 of the original upload). Uploads are EXIF-rotated, converted to RGB, limited to 1600 px and saved as JPEG quality 85. They are served with `Cache-Control: private, max-age=3600`. Legacy `data/uploads` files are still served. OCR reads a temporary file that is deleted afterwards. | `adapters/files.py`, `main.py` |
| 1.3 | `link(token, request)` uses `PUBLIC_BASE_URL`, else the forwarded or Host origin when it is a known origin (allowed list, preview regex or production), else production. QR codes and PDFs are resolved when served, so existing reports are fixed. | `main.py` |
| 1.4 | `POST /api/admin/reset-demo` (404 unless `ADMIN_TOKEN` is set and demo mode is on; 403 on a wrong or missing `X-Admin-Token`, compared with `hmac.compare_digest`). It deletes dealer `demo` records and tokens, plus rate-limit rows, which are keyed by client and not by dealer. Then it reseeds; seeded report tokens are unchanged. | `main.py`, `scripts/reset_remote.py` |
| 1.5 | `/api/health` reports database, persistence, public base URL, data mode, AI flags and commit. No secrets. | `main.py` |
| 1.6 | `maxDuration: 60` for `api/index.py`. `AI_TIMEOUT_SECONDS` defaults to 25 on Vercel. | `vercel.json`, `adapters/vision_ai.py`, `assistant.py` |
| 1.7 | `scripts/smoke_deploy.py BASE_URL [--write] [--reset]` prints a pass/fail table and exits 1 on any failure. It supports `VERCEL_AUTOMATION_BYPASS_SECRET` for protected previews. | `scripts/` |
| 1.8 | DEPLOY.md, `.env.example` (`ADMIN_TOKEN`, `COOKIE_SECURE`, `PUBLIC_BASE_URL`, `DATABASE_URL`, `AI_TIMEOUT_SECONDS`), README storage notes. | `docs/semifinal/` |
| Local dev | The Vite proxy now forwards the browser's host (`xfwd`), so local QR and PDF links say `http://127.0.0.1:5173` instead of the production URL. | `vite.config.ts` |
| Hygiene | Fixed the six existing ruff findings and ran Prettier on 14 frontend files (formatting only) so that lint and the format check pass. | tests, `train_health_model.py`, `apps/web/src` |

### Verification run

| Check | Result |
|---|---|
| `.venv/bin/python -m pytest apps/api/tests -q` (SQLite) | **123 passed** (101 existing + 22 new in `test_deployment.py`) |
| PostgreSQL run with `TEST_DATABASE_URL` | **Not run.** No PostgreSQL here (no Docker, no `postgres` binary), and installing a bundled PostgreSQL from pip was not permitted in this session. The race test creates its own schema when `TEST_DATABASE_URL` is set. |
| `ruff check apps/api scripts` | pass |
| `npm run format:check` / `typecheck` / `build` | pass / pass / pass (chunk-size warning only) |
| `smoke_deploy.py http://127.0.0.1:5173 --write --reset` on a local run with a disposable SQLite DB | **13 passed, 0 failed**. `--write` also passed twice more after the reset (the script can be re-run). |
| `reset_remote.py` | Wrong token rejected; right token reset to 26 vehicles and 6 reports. |
| Push to `origin semifinal` | **Refused (403, no write access).** Commits are local on `semifinal`; see step 0. |
| Preview and production smoke | **Team**, after the Vercel steps above. |

New tests cover: URL normalisation; three simultaneous cold starts on a fresh database
seeding exactly once (26 vehicles, 6 reports, 6 tokens); upload normalisation, EXIF
rotation, identical bytes through a fresh `Session`, cache header, cross-dealer 404,
sales 403, the 8 MB limit and format validation; legacy file fallback; OCR temp-file
cleanup; forwarded host, preview host, forged host and `PUBLIC_BASE_URL` in PDFs (raw
link and `pypdf` text) and QR codes; reset hidden, refused (no deletion) and successful
(same tokens, other dealers untouched); the remote reset script; health fields and no
secrets; SQLite on Vercel reported non-persistent; AI timeout defaults.

### Known limits

- The PostgreSQL path is untested here. Run
  `TEST_DATABASE_URL=postgresql+psycopg://... .venv/bin/python -m pytest apps/api/tests -q`
  against the Neon database (or a branch of it) before the freeze. The role needs CREATE
  SCHEMA permission.
- Photos in Neon count toward storage, about 100–400 KB each after normalisation. That
  is fine for a demo, but not object storage.
- `scripts/reset.py` (local development reset) still does not reseed the six published
  demo reports. They return on the next start, because `_seed_reports()` runs at import.
- No `CLAUDE.md` was provided; PLAN.md says it belongs in the repo root.
