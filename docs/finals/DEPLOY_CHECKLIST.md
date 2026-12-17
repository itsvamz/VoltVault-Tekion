# Turning on the Battery Network in production

Merging changes nothing for users: every flag is off. The app also works on a database without the new tables (`test_without_migration.py`). The website can run two of the three parts. **Data Drop (the bulk connector) runs on a laptop for now**, see the last section.

## Network estimate

1. In Vercel set `FEATURE_COHORT_MODEL=on` for Production and redeploy. It needs no database change and no bucket.
2. Sign in as manager. There is a Network page, and a car's page has a Network estimate card. EV-2505 keeps its range and offer.

## Shared ledger

3. Make a Neon branch of the production database: that is the backup. **Both owners agree** to the change.
4. Apply `apps/api/migrations/004_battery_network.sql` once, with the owner's connection string:
   `psql "$DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f apps/api/migrations/004_battery_network.sql`
   It adds six tables and one role, and gives the role access to `vehicles` and `battery_readings`. It changes no existing table. This is not Alembic's `0004_core_schema_part_2.py`.
   If the separate database users are set up (`manual_migrations roles`), run that step again after this one.
5. Set `LEDGER_SALT` (`openssl rand -hex 32`, keep a copy: a new salt breaks every link in the ledger) and `FEATURE_BATTERY_LEDGER=on`. Redeploy.
6. Run `scripts/smoke_deploy.py` without `--write`.

## Roll back

- **Fast:** remove the flag and redeploy. The pages and routes are gone, and the tables are left unused.
- **Code:** use Vercel's instant rollback.
- **Data:** the new tables can be dropped. Sample dealers' rows in `vehicles` and `battery_readings` have `source = 'bulk_export'` and `synthetic = 1`. The demo reset removes them too.

## Data Drop

Run it on a laptop: "Turn it on locally" in [BATTERY_NETWORK.md](BATTERY_NETWORK.md). Expect 50,000 rows in, and 322 of 330 planted faults caught.

Reset the demo before presenting. A sample that was already loaded shows "This file was already loaded" instead of the report.

To host it, give `deploy/ingest/` a Vercel project or worker of its own. It cannot join the website's project: two Python functions with different requirements break the deployment. It also needs a private Backblaze bucket with a CORS rule (origin of the website, operation `s3_put`, header `*`), the `B2_` settings, the samples under `battery-network/samples/`, and a rewrite of `/api/ingest/*` to it.
