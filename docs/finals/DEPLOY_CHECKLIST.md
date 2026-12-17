# Turning on the Battery Network in production

Merging changes nothing for users: every flag is off. The website can run two of the three parts. **Data Drop (the bulk connector) runs on a laptop for now**, see the last section.

## Network estimate

1. In Vercel set `FEATURE_COHORT_MODEL=on` for Production and redeploy. It needs no database change and no bucket.
2. Sign in as manager. There is a Network page, and a car's page has a Network estimate card. EV-2505 keeps its range and offer.

## Shared ledger

3. Make a Neon branch of the production database: that is the backup. **Both owners agree** to the change.
4. Apply `apps/api/migrations/004_battery_network.sql` once, with the owner's connection string:
   `psql "$DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f apps/api/migrations/004_battery_network.sql`
   It adds six tables and one role, and gives the role access to `vehicles` and `battery_readings`. It changes no existing table.
5. Set `LEDGER_SALT` (`openssl rand -hex 32`, keep a copy: a new salt breaks every link in the ledger) and `FEATURE_BATTERY_LEDGER=on`. Redeploy.
6. Run `scripts/smoke_deploy.py` without `--write`.

## Roll back

- **Fast:** remove the flag and redeploy. The pages and routes are gone, and the tables are left unused.
- **Code:** use Vercel's instant rollback.
- **Data:** the new tables can be dropped. Sample dealers' rows in `vehicles` and `battery_readings` have `source = 'bulk_export'` and `synthetic = 1`. The demo reset removes them too.

## Data Drop

Run it on a laptop: "Turn it on locally" in [BATTERY_NETWORK.md](BATTERY_NETWORK.md).

To host it, give `deploy/ingest/` a Vercel project or worker of its own. It cannot join the website's project: two Python functions with different requirements break the deployment. It also needs a private Backblaze bucket with a CORS rule (origin of the website, operation `s3_put`, header `*`), the `B2_` settings, the samples under `battery-network/samples/`, and a rewrite of `/api/ingest/*` to it.

## Presenting from a laptop without internet

The photo reader normally downloads its files. To keep them on the laptop, build with `VITE_OCR_BASE=/ocr` and copy
`node_modules/tesseract.js/dist/worker.min.js`, `node_modules/tesseract.js-core/*lstm.wasm.js` and the English
`eng.traineddata.gz` (4.0.0_best_int) into `ocr/` in the built site. Leave `VITE_OCR_BASE` unset on Vercel.

The team's own sample files may be up to 300 MB in demo mode, so the one million row sample loads. A visitor's file is still limited to 25 MB.
