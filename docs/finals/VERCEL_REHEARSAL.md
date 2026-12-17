# Rehearsing the ingest function on Vercel

> **Changed on 17 Dec 2026.** Two Python functions with different requirements cannot share one Vercel project: Vercel installs both into one environment and the deployment fails. The ingest service is now in `deploy/ingest/` and needs a project of its own, with its own `vercel.json`, which does not exist yet. So steps 8 to 12 do not work as written. The database, bucket, CORS and measuring steps still apply.

**Not done yet.** These are the steps to try the new function on a second free Vercel project, before it goes near the live site. Nothing here uses the live database or the live Vercel project. No step needs a card. If a service asks for one, stop.

Never put a value from this page in Git, in a chat or on a screenshot.

## What we need to learn

| Question | On the laptop, one thread | Good enough on Vercel |
| --- | --- | --- |
| Does it deploy as its own function? | Not tested | `api/ingest/index.py` is listed beside `api/index.py` |
| Bundle size | 131 MB of packages, on a Mac | Under Vercel's limit, 500 MB for Python |
| Time for 1,000,000 rows | 22.8 s | Under 150 s, half of the 300 s limit |
| `/tmp` use | 57 MB at most | Under 250 MB |
| Memory | 263 MB | Under 1,500 MB of 2 GB |
| Browser upload | Not tested against B2 | The file arrives, no CORS error |

The "good enough" column is our own margin. The laptop is faster than a Vercel function and its database is next to it, so expect a longer time.

## 1. A database that is not the live one

1. In Neon, open the project and create a branch named `rehearsal` from the main branch.
2. Copy the branch's connection string. **Compare its host name with the live one. They must differ.** The password can be the same, so the host is the only safe check.
3. Apply the migration to the branch only:
   `psql "$REHEARSAL_DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f apps/api/migrations/004_battery_network.sql`

The branch counts towards Neon's free storage. One load of the 1,000,000-row sample makes a 35 MB database locally.

## 2. A test bucket

4. In Backblaze B2, create a **private** bucket only for this test.
5. Create an application key limited to that bucket, with read and write.
6. In the bucket's CORS rules, add this one, with the second project's address from step 9:

```json
[
  {
    "corsRuleName": "voltvaultRehearsalUpload",
    "allowedOrigins": ["https://YOUR-REHEARSAL-PROJECT.vercel.app"],
    "allowedOperations": ["s3_put"],
    "allowedHeaders": ["*"],
    "maxAgeSeconds": 3600
  }
]
```

   Use the exact address, with no slash at the end. Do not use `*` as the origin.

7. From your own machine, with the four `B2_*` names set in the terminal and `DATABASE_URL` pointing at a local database:

```
.venv/bin/python -m scripts.synth.load_local --place data/synthetic/network_50k.csv.gz data/synthetic/network_50k.drift.csv data/synthetic/network_1m.csv.gz
```

## 3. The second Vercel project

8. In Vercel, add a **new** project from your fork, `sneharc16/VoltVault-Tekion`. Do not open the existing project and do not approve a preview there.
9. Choose a name that is clearly a test. Set its production branch to `finals/battery-network`.
10. Before the first deploy, set these names for Production only:

| Name | Value comes from |
| --- | --- |
| `DATABASE_URL` | The `rehearsal` branch, step 2. Check the host again |
| `SESSION_SECRET` | `openssl rand -hex 32`, not the live one |
| `LEDGER_SALT` | `openssl rand -hex 32`, not the live one |
| `ADMIN_TOKEN` | `openssl rand -hex 32`, not the live one |
| `PUBLIC_BASE_URL` | This project's own address |
| `DEMO_MODE`, `DATA_MODE`, `ASSESSMENT_DATE`, `COOKIE_SECURE` | As in `docs/semifinal/DEPLOY.md` |
| `B2_ENDPOINT`, `B2_BUCKET`, `B2_KEY_ID`, `B2_APPLICATION_KEY` | The test bucket |
| `FEATURE_BULK_CONNECTOR`, `FEATURE_BATTERY_LEDGER`, `FEATURE_COHORT_MODEL` | `on` |
| `INGEST_THREADS` | `1`, because the free plan gives one processor |

11. Deploy. Turn off automatic deployments for other branches.

## 4. Measure

12. **Bundle:** in the deployment, open Functions. Write down the size of both Python functions and the 300 s limit. `api/index.py` should be about the size it has on the live project.
13. **Health:** open `/api/health`. The database line must say PostgreSQL.
14. **Small file:** sign in as manager, open Data Drop and press "Use sample Tekion export". Press it again: it must say the file was already loaded.
15. **Drift:** press "Export with renamed columns". Nothing may be loaded.
16. **1,000,000 rows:** press "One million rows". Then, in the browser's network tab, open the last `/api/battery-network/runs/...` answer and copy these from `report`: `seconds`, `timings`, `disk_mb`, `memory_mb`, `processors`. `disk_mb` is measured at the end of each step, so the true peak can be a little higher.
17. **Upload and CORS:** choose `network_50k.csv.gz` from your computer. The `PUT` goes to the bucket's address, not to Vercel. Or check the rule from a terminal:

```
curl -i -X OPTIONS "$B2_ENDPOINT/$B2_BUCKET/battery-network/uploads/test" \
  -H "Origin: https://YOUR-REHEARSAL-PROJECT.vercel.app" \
  -H "Access-Control-Request-Method: PUT"
```

   Expect 200 and an `access-control-allow-origin` line with your address. With another origin, that line must be missing.

Write the results in the last table of this page.

## If something fails

| What you see | Likely reason | Do this |
| --- | --- | --- |
| Only one function is listed, or `/api/ingest/...` gives 404 | The new function was not built | Check `vercel.json` and the build log for `api/ingest/index.py` |
| `No module named duckdb` | `deploy/ingest/requirements.txt` was not used | Stop. Do not add DuckDB to `api/requirements.txt`, it would grow the main function |
| 503, "not set up" | The migration was not applied to this branch, or a name is missing | Repeat step 3, then step 10 |
| 403, "Untrusted request origin" | `PUBLIC_BASE_URL` is not this project's address | Fix it and redeploy |
| The run stays on one step and never ends | The function hit 300 s or ran out of memory | Read the function log. Demo with the 50,000-row sample |
| The upload fails at once | CORS | Check the origin letter by letter |

## Clean up

18. Delete the second Vercel project, the Neon `rehearsal` branch, the test bucket and its key.

## Results

| Measure | Result |
| --- | --- |
| Bundle, `api/ingest/index.py` | Not yet evaluated |
| Bundle, `api/index.py` | Not yet evaluated |
| 50,000 rows, seconds | Not yet evaluated |
| 1,000,000 rows, seconds | Not yet evaluated |
| `disk_mb`, `memory_mb`, `processors` | Not yet evaluated |
| Browser upload and CORS | Not yet evaluated |

Limits checked on 17 Dec 2026: [Vercel functions](https://vercel.com/docs/functions/limitations), [Vercel plans](https://vercel.com/docs/limits), [Backblaze CORS](https://www.backblaze.com/docs/cloud-storage-cross-origin-resource-sharing-rules), [Neon free plan](https://neon.com/faqs/free-plan-limits-and-quotas). We did not find an official `/tmp` size, so watch that number.
