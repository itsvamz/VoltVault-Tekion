# Secrets and rotation

Secrets come only from the environment: Vercel project environment variables for the
app, or AWS Secrets Manager for services that run outside Vercel. None is in Git
(`.env`, `.env.*` and `.env.scale` are ignored; `.env.example` lists names only).

## Where each secret lives

| Variable | Used by | Store | If it leaks |
| --- | --- | --- | --- |
| `DATABASE_URL` | API, worker, nightly jobs | Vercel env (Neon integration sets it) | Rotate the Neon role password |
| `SESSION_SECRET` | API session cookies | Vercel env | Rotating signs everyone out |
| `APC_WEBHOOK_SECRET` | Webhook receiver | Vercel env, shared with Tekion | Rotate with Tekion (overlap below) |
| `TEKION_APC_CLIENT_SECRET` | APC pull and write-back | Vercel env or AWS Secrets Manager | Rotate in the Tekion partner portal |
| `ANTHROPIC_API_KEY`, `AI_API_KEY`, `LANGSMITH_API_KEY` | Agent explanation, tracing | Vercel env | Revoke in the provider console |
| `ADMIN_TOKEN` | Demo reset endpoint | Vercel env | Rotate; reset is the only use |
| `SMTP_PASSWORD` | Alert email | Vercel env or worker host | Rotate in the mail provider |
| `METRICS_TOKEN` | `/api/metrics` scraper | Vercel env and the Prometheus scrape config | Rotate both together |
| `MODEL_SERVICE_TOKEN` | API to the model service | Both services' env | Rotate both together |
| `DBT_PG_PASSWORD` | dbt transform role | Airflow connection or AWS Secrets Manager | Rotate the role password |
| `SANDBOX_*` | APC sandbox (synthetic data only) | Sandbox deployment env | Low impact; rotate anyway |

## Vercel environment variables

1. Project, Settings, Environment Variables. Mark each secret **Sensitive** so it can't be read back.
2. Set Production and Preview separately. Previews never get production database or Tekion credentials.
3. A change takes effect on the next deployment: redeploy after each rotation.

## AWS Secrets Manager (services outside Vercel)

1. One secret per service, e.g. `voltvault/worker` with keys matching the variable names.
2. The worker's task role may `secretsmanager:GetSecretValue` on its own secret only.
3. The container entrypoint reads the secret into the environment at start
   (`aws secretsmanager get-secret-value --secret-id voltvault/worker`), so the code still
   reads plain environment variables.
4. Turn on automatic rotation where the provider supports it (database roles); rotate
   the others by hand on the schedule below.

## Rotation steps

**Schedule:** every 90 days, at once when someone with access leaves, and at once on any
suspected leak.

- **Database:** create the new role password in Neon, update `DATABASE_URL` in Vercel and
  the worker's secret, redeploy, check `/api/health` shows `persistent: true`, then
  remove the old password.
- **Session secret:** set a new random value (`openssl rand -hex 32`) and redeploy. All
  sessions end; users choose a role again.
- **Webhook secret (shared with Tekion):** agree a switch time with Tekion. Set the new value
  in Vercel and redeploy at that time. Rejected requests during the switch are logged
  (`APC webhook rejected`) and counted (`voltvault_webhook_rejected_total`), and the
  nightly reconcile pulls anything missed, so no event is lost.
- **Tekion client secret:** create the new secret in the partner portal, update it, redeploy,
  confirm a pull succeeds on the Tekion sync page, then revoke the old one.
- **API keys (AI, LangSmith, SMTP):** create the new key, update it, redeploy, then revoke
  the old key. Without an AI key the agent uses the template explanation, so the app stays usable.
- **Metrics and model-service tokens:** update the server and its caller together. A
  mismatch shows as 404 (metrics) or as the in-process fallback (model service).

Record each rotation (date, secret, who) in the team's ops log, not in this repository.
