# Turning on the Battery Network in production

Merging changes nothing for users: every flag is off. Do the steps below only when both of you agree. Nothing here has been done yet.

The app works on a database without the new tables, with the flags off or on (`test_without_migration.py`), so the code can be merged before the database changes. Try the new function on a separate project first: [VERCEL_REHEARSAL.md](VERCEL_REHEARSAL.md).

## Before

1. Merge the pull request. Check that the site works as before, with no new menu items.
2. In Neon, make a branch of the production database. That is the backup.
3. **Both agree** to the database change.

## Database

4. Apply `apps/api/migrations/004_battery_network.sql` once, with the owner's connection string:
   `psql "$DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f apps/api/migrations/004_battery_network.sql`
   It adds six tables and one role. It changes no existing table, except to give the new role access to `vehicles` and `battery_readings`.
   This is not Alembic's `0004_core_schema_part_2.py`. If the separate database users are set up later, run the `roles` step after this one. If they already are, run `roles` again.

## Bucket (Backblaze B2, free plan, no card)

5. Make a private bucket and an application key that can only use that bucket.
6. Add a CORS rule on the bucket: origin `https://volt-vault-tekion.vercel.app`, operation `s3_put`, allowed header `*`. Without it the browser upload fails. The sample button does not need it.
7. Put the samples in the bucket from your own machine: `network_50k.csv.gz`, its `.manifest.csv` and `network_50k.drift.csv`, under `battery-network/samples/`.

## Vercel settings (names only, never in Git)

8. Set `B2_ENDPOINT`, `B2_BUCKET`, `B2_KEY_ID`, `B2_APPLICATION_KEY`, `LEDGER_SALT` (`openssl rand -hex 32`, keep a copy: a new salt breaks every link in the ledger).
9. Set `FEATURE_COHORT_MODEL=on` first. It needs no database or bucket. Then `FEATURE_BATTERY_LEDGER=on`, then `FEATURE_BULK_CONNECTOR=on`. Redeploy after each.

## Check

10. Deployment page: two Python functions, `api/index.py` and `api/ingest/index.py`. **This is the first time the second one runs on Vercel, so check it first.** Look for its size and its 300 s limit.
11. `GET /api/health` answers as before.
12. Sign in as manager, open Data Drop, use the sample. Expect 50,000 rows in, and 322 of 330 planted faults caught.
13. Open EV-2505. The health range and the offer are the same as before.
14. Reset the demo before presenting. A sample that was already loaded shows "This file was already loaded" instead of the report.
15. Run `scripts/smoke_deploy.py` without `--write`.

## Roll back

- **Fast:** remove the flag and redeploy. The pages and routes are gone, and the tables are left unused.
- **Code:** use Vercel's instant rollback.
- **Data:** the new tables can be dropped. Sample dealers' rows in `vehicles` and `battery_readings` have `source = 'bulk_export'` and `synthetic = 1`. The demo reset removes them too.
