# App database and platform: progress (Sneha)

Steps 7, 8, 9, 11 and 12 of [FULL_PLAN.md](FULL_PLAN.md), on branch `work/app-database`.

## Step 7: app schema, part 1 (17 Dec 2026)

**Done on local databases only. The live database was not touched.** Double writing is off by default.

### What changed
- **Tables:** Alembic `0003_core_schema` adds the 10 tables of the plan to a Postgres schema called `core`, beside the old ones. Foreign keys include the dealer. Row-level security also binds the table owner. Valuations, predictions, outcomes and appraisals refuse updates.
- **Writing both:** with `CORE_WRITES=on`, `store.put` also writes `core` in the same transaction (`core_schema.py`). `get` and `all_records` are unchanged, and every read still comes from `records`.
- **Copy and compare:** `scripts/platform/core_backfill.py`. It rebuilds each record from `core`, and also checks every column against the record.
- **Predictions:** `predictions.record` exists, with the shape agreed in the handover. `POST /api/predict` finds it and saves its results when `LEARNING_LOOP=on` (step 8). Predictions behind an appraisal are linked to it, using only what the decision stored.
- **Locks:** one write lock per dealer. Start-up and demo reset still wait for every dealer.
- **Direct use of `records`:** demo reset, calibration clear, `scripts/reset.py`, `governance.py`, `drift_report.py` and `nightly.py` go through `store` now.
- **Duplicate VIN:** the identity form refuses a VIN that another vehicle of the dealer already has (409). `core` allows one car per VIN per dealer, and this form was the only way to break that. Since step 8 this applies only while double writing is on.

### Done when
| Check | Result |
| --- | --- |
| 0 differences between old and new | Demo data: 203 records, 0 differences. Whole Postgres test suite with double writing on: 325 records at 28 dealers, 0 differences |
| One dealer cannot read or link to another's rows | `test_one_dealer_cannot_read_change_or_link_to_anothers_rows` |
| Two dealers can write at the same time | `test_two_dealers_write_at_once_and_one_dealer_waits_its_turn` |
| `main.reproduce` still works | Same offer from the decision rebuilt out of `core` |

In the double-writing run of the whole suite, 8 agent tests failed because their fixture gives several cars the same VIN, which `core` refuses. One prediction test failed because it used a car that was not on file; it now turns double writing off. The normal runs below are clean.

### Test counts
- pytest, SQLite: 431 passed, 23 skipped.
- pytest, PostgreSQL 17.5: 444 passed, 10 skipped.
- Playwright, Chromium: 19 passed, 1 skipped (no photo reader).
- ruff, typecheck, build and format check pass. Function size 137.5 MB of 400 MB.
- Migrations up, down and up again pass on an empty database.

### Cost
Saving a car and a reading takes a median of 11.4 ms with double writing and 1.5 ms without (200 saves, local Postgres in Docker, MacBook). It adds 14 database calls, so expect more on a hosted database. Measure on a Neon test branch before switching it on.

### Decisions
- **SQLite** keeps `records` only, as the handover suggested.
- **Extra columns:** `record_id` (the app's own id), `battery_pack.name` and `active`, and `vehicle_valuation.seq`. They are needed to find, match and order rows.
- **Nothing is guessed:** pack size, chemistry, power and country stay empty, because `records` does not hold them. Values a column cannot hold exactly are kept in `extra`.
- **Mileage:** `odometer_event` holds only dated readings. A car's current mileage has no date, so it stays in `extra`.
- **A failed `core` write fails the save**, so the two copies cannot drift apart. Switching `CORE_WRITES` off removes that risk at once.
- **Clean Tekion tables** (`vehicles`, `battery_readings` and others) are unchanged. They move when reads switch, in step 9.

### For Vamika
- `agent/graph.py`, `agent/tools.py` and `agent/trace.py` call `serialize_write(x)` without a dealer, so agent steps still wait for every dealer. Please pass `dealer=...`. It is correct today, only slower.
- `test_agent.py` gives several cars at one dealer the same VIN. Please give each its own.

### Needs the team
- Sneha: agree to, or change, the proposed rule 9 in `docs/TECH_PLAN.md`.
- Both: say yes before any step in DEPLOY.md, "Schema `core`", runs on the live database.
- Vamika: confirm that Vercel previews have their own database before this branch is pushed to the team repository, because a push there can build a preview.

## Step 8: learning loop (17 Dec 2026)

Everything is behind one setting, `LEARNING_LOOP`, which is **off by default**. With it off, nothing is saved, the test queue keeps today's order, and training reads only Tekion rows.

### What changed
- **Saving predictions:** opening a car's page, confirming a reading, accepting an offer and `/api/predict` save health, life and price. A page saves once for each state of the evidence, not at every visit. A daily job (`learning_loop` in `scripts/jobs.py`) covers cars nobody opened.
- **Outcomes:** a prediction is matched to the first later independent test or measured capacity on the same pack, or to the car's later deal (trade-in value, wholesale or retail price). A car's own BMS value is never an outcome. Nor is anything the model already knew.
- **Staff readings in training:** `governance.training_rows` now includes confirmed staff tests with a real method, from dealers with consent. They are read live, so withdrawn consent or a correction counts at once. No price, name, note or photo goes with them.
- **Test queue:** packs whose route is most likely to change with a test come first. Dollar amounts are not used, because sales staff can see this page.
- **Drift:** an alert on real tests writes one open row per dealer to `retrain_marks`. The nightly job does it. A person still decides to retrain.

### Start-up only adds (guard for the live site)
- Start-up migrations now only create tables, columns, indexes and policies. `test_startup_only_adds.py` fails if one contains an update, delete, drop, rename or type change.
- Three older changes moved to `scripts/platform/manual_migrations.py`: marking old tool reports as BMS values, rebuilding `records` from before dealers were kept apart, and adding missing report links. Until the first is run, old tool reports say `unknown`, which is never a training label either.

### Done when
One made-up car went from prediction, to outcome, to an exported row (`test_one_synthetic_car_goes_from_prediction_to_outcome_to_a_training_row`). The same car without its synthetic label, in throwaway local databases, became dataset `health-tekion-f2c154ec15f8` with 1 row. Both databases were deleted. **The last check with Vamika, on the real training database, is still to do.**

### The command for Vamika
On the private training machine, with `.env.ml` in place:

```sh
export LEARNING_LOOP=on DATABASE_URL='<app database>' CAR_KEY_SECRET='<the one secret>'
.venv-ml/bin/python -m scripts.ml.pipeline tekion \
  && .venv-ml/bin/python -m scripts.ml.pipeline check \
  && .venv-ml/bin/python -m scripts.ml.pipeline build
```

- `LEARNING_LOOP=on` is needed there too. Without it, staff tests are left out.
- `build` prints `health-tekion: <version>` when there is a row.
- Synthetic cars are always dropped, so the demo dealer gives "no rows yet". That is correct.
- **US tests are held back** for the locked test until it has 200, so a US dealer's first tests do not appear in `health-tekion`.
- A car needs a pack size. Staff cars get one only when the model and trim leave a single published size. An Ioniq 5 (58 or 77.4 kWh) is left out.

### Test counts
- pytest, SQLite: 446 passed, 23 skipped. PostgreSQL 17.5: 459 passed, 10 skipped.

### Decisions
- **L outcomes:** the first test at or below 80% gives the longest the crossing can have taken, so the row says `at_most`.
- **Drift marks** follow the existing alert, which can fire on few tests. The mark says how many tests it rests on.
- **The staff queue on US dealers** fills the locked test first. This is the rule already in force.

## Step 9: app schema, part 2 (17 Dec 2026)

**Done on local databases only.** No live database, Vercel project or real key was used. With the settings at their defaults the screens behave as before.

### Every new setting
| Setting | Default | What it does |
| --- | --- | --- |
| `CORE_WRITES` (step 7) | off | Saves to `core` as well as `records` |
| `LEARNING_LOOP` (step 8) | off | Saves predictions and outcomes |
| `CORE_READS` | empty | Types read from `core`: a list, or `all`. Ignored unless `CORE_WRITES=on` |
| `B2_PHOTOS` | off | New photos go to the private bucket |
| `B2_ENDPOINT`, `B2_REGION`, `B2_BUCKET`, `B2_KEY_ID`, `B2_APPLICATION_KEY` | empty | The bucket and its key |
| `B2_MAX_BYTES` | 1,000,000,000 | Photos go to the database again above this |

A changed setting takes effect at the next restart or redeploy. No data moves.

### What changed
- **Tables:** Alembic `0004` adds visits, deals, reports, photo records, consent, the audit log and the access log, then the links from readings to visits and photos. Row-level security is on for all of them. A report's contents never change and must hold a masked VIN. The logs only grow.
- **Reads:** one setting per type moves reads to `core` and back. Looking up one car's records uses an index.
- **Photos:** signed requests over httpx, no boto3. Served only through the signed-in API, and checked against a checksum first. If the bucket fails or is full, the photo goes to the database.
- **Trade-in fuel type** (Vamika's request): `trade_fuel_type` in `apc.map_deal`, the CSV import, the clean `deals` table and `dbt/models/clean/deals.sql`. It has no setting, because it only adds a column that no screen shows.
- **Not changed:** `public_tokens` stays outside row-level security. No old copy was dropped. `records.payload` stays text.

### Run by hand only
- `alembic upgrade head`, then `scripts.platform.core_backfill`
- `scripts.platform.manual_migrations`: `record-keys`, `reading-methods`, `raw-events`, `raw-events-undo`
- `scripts.platform.move_photos`

### Done when
| Check | Result |
| --- | --- |
| Every screen is the same from both copies | Every GET route, as manager, technician, sales and signed out, plus the training rows: same answers from `records`, from `core`, and from `records` again |
| Playwright both ways | Both 19 passed, 1 skipped. After the `core` run: 436 records compared, 0 differences |
| Whole Postgres suite with the settings on | 958 records at 28 dealers, 0 differences |
| Photos | Passed against the local MinIO, including a refused visitor and a wrong key |
| dbt and the worker agree | Identical tables with `raw_events` as text and as JSONB |

### Test counts
| Run | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite, settings off | 459 | 0 | 38 |
| pytest, PostgreSQL 17.5, settings off | 486 | 0 | 11 |
| pytest, PostgreSQL 17.5, `CORE_WRITES=on`, `CORE_READS=all`, `LEARNING_LOOP=on` | 477 | 9 | 11 |
| Playwright, Chromium, settings off (SQLite) | 19 | 0 | 1 |
| Playwright, Chromium, the same three settings on (PostgreSQL) | 19 | 0 | 1 |

The 9 failures are test data that `core` refuses: 8 agent tests give several cars one VIN, and one workflow test saves a report for a car that is not on file. The MinIO test is one of the skipped ones in these runs; it passed on its own. ruff, typecheck, build, format check and function size pass.

### Bugs the checks found, now fixed
- With `CORE_WRITES=on` but no `core` tables, an error was logged at every save. That blocked a cold start whose output nobody read. It is now logged once.
- A photo uploaded twice kept its first time in `core`.
- 99 came back as 99.0, which would have changed a report's hash.

### Cost
Median of 40 requests as manager, demo data, local Postgres in Docker, `CORE_WRITES=on`:

| Page | From `records` | From `core` |
| --- | --- | --- |
| Vehicle list | 243.2 ms, 84 database calls | 237.5 ms, 88 calls |
| One car | 63.3 ms, 13 calls | 21.4 ms, 23 calls |
| Circularity | 227.6 ms, 79 calls | 231.3 ms, 83 calls |

A hosted database adds network time to every call, so measure on a Neon test branch first.

### Decisions
- **Only deals, repair orders and consent** are copied from the clean Tekion tables. The pipeline still works on its own tables.
- **A repair-order number** belongs to one row per dealer. A second row with the same number keeps it in `extra`.
- **An event time that cannot be read** is now stored as empty, not as text. The original stays in the event.

### For Vamika
- Merging `semifinal` into `main` would change the live demo through work already on `semifinal` (price rule v3, the prediction API), not through these steps.
- `trade_fuel_type` is ready to use. It is empty for deals received before this change.
- `test_agent.py`: give each car its own VIN. `test_workflow.py`, `test_public_token_other_dealer_and_rate_limit`: save the car before its report.
- The five `ML_` names are in `.env.example` and `DEPLOY.md`, and the security notes name `scripts/ml/sources/zenodo.py`.

### Needs the team
- A Neon test branch, and a private B2 bucket with its own key and encryption on.
- Both: say yes before any script above runs on the live database.
- Vamika: confirm that previews have their own database.

## Step 11: scale proof (17 Dec 2026)

**Postgres stays.** At 50 synthetic events a second for the full 10 minutes, the longest wait was 5.39 seconds. The plan moves to Redpanda only above 5 minutes. All numbers and the machine are in `docs/scale.md`.

| 30,000 events, 24 synthetic dealers, 4 workers | Postgres | Redpanda |
| --- | --- | --- |
| Processed a second | 49.9 | 48.7 |
| Waiting: p50, p95, max | 1.24 s, 2.44 s, 5.39 s | 1.08 s, 2.69 s, 11.03 s |
| From due to processed: p50, p95, max | 1.25 s, 2.46 s, 5.95 s | 1.34 s, 24.01 s, 102.7 s |

- **Redpanda stalled some webhooks** and one request was lost. The cause is not known.
- **Airflow:** the new DAG `voltvault_chain` ran 14 of 14 tasks in 85 seconds on light data. Three tasks are empty slots for Vamika's training jobs. `backup` and `retention` were at their default, off, so they did nothing in that run.
- **New setting:** `WEBHOOK_DRAIN` (default `on`, as today). `off` leaves every event to the workers.
- **Fixed:** the Kafka client could hold a webhook for 60 seconds. Each wait is now capped at 5. The Airflow image lacked the packages it needs.

## Step 12: data care (17 Dec 2026)

**Done on local databases only**, with MinIO in place of Backblaze. Every part is off, or run by hand.

### New settings
| Setting | Default | What it does |
| --- | --- | --- |
| `STRIP_NOTE_NAMES` | off | Removes names from technician notes before they are stored |
| `RETENTION`, `RAW_EVENT_DAYS`, `ACCESS_LOG_DAYS` | off, 90, 365 | Archives then deletes raw events, deletes old access logs |
| `BACKUPS`, `BACKUP_KEY`, `BACKUP_KEEP_DAYS` | off, empty, 30 | Nightly encrypted backup to the private bucket |
| `STARTUP_MIGRATIONS` | on | `off` for database users that may not change tables |
| `TRAINING_VIEWS` | off | Training reads only the consented views |

**No setting:** the Tekion appraisal payload now includes `uncapped` and `replacement` when the price has them.

### Run by hand only
- `scripts.platform.delete_dealer` (counts only, unless `--yes --by`)
- `scripts.platform.backup restore` (into an empty database only)
- `scripts.platform.manual_migrations`: `roles`, `roles-undo`

### Done when
| Check | Result |
| --- | --- |
| One job removes a dealer everywhere | Records, `core`, agent runs and checkpoints, report links, Tekion tables, photos, archive and Iceberg all count 0 afterwards. Another dealer keeps everything. Marks and a receipt with counts are written |
| Photos and archive in a bucket | Every version is deleted. Passed on MinIO |
| Storage is down | The database is not touched. Run it again |
| Iceberg | 66 rows and their old files deleted on MinIO; the other dealer kept 66 |
| Names in notes | Removed. All 500 labelled synthetic notes keep their part numbers and readings |
| Backup and restore | Into a fresh local database: the same row count in all 38 tables, then smoke 13/13 |
| Database users | Real logins for app, worker, training and migrations are each refused what they should not do. The app and worker run normally as their own user |

### Test counts (steps 11 and 12 together)
| Run | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite, settings off | 492 | 0 | 84 |
| pytest, PostgreSQL 17.5 and MinIO, settings off | 565 | 0 | 11 |
| pytest, PostgreSQL 17.5 and MinIO, settings on | 556 | 9 | 11 |
| Playwright, Chromium, settings off (SQLite) | 19 | 0 | 1 |
| Playwright, Chromium, settings on (PostgreSQL) | 19 | 0 | 1 |
| Smoke, settings off (SQLite) | 13 | 0 | 0 |

"On" means `CORE_WRITES`, `CORE_READS=all`, `LEARNING_LOOP`, `STRIP_NOTE_NAMES` and `RETENTION`, plus `BACKUPS` in pytest. `STARTUP_MIGRATIONS=off` and `TRAINING_VIEWS=on` need their own database users, so `test_roles.py` covers them. The 9 failures are the same test data as in step 9. After the pytest run, 1,069 records were compared between `records` and `core`: 0 differences. The Iceberg test is skipped in these runs because it needs `.venv-scale`; it passed there. ruff, typecheck, build, format check and function size pass.

### Limits
- **Backups cannot be edited.** A deleted dealer stays in old backups until they expire. The receipt gives the date. After a restore, repeat the deletions made since that backup.
- **The API's own deletion request is unchanged.** It removes the Tekion data only.
- **Name removal uses rules.** A name that looks like an ordinary word can stay.
- The bucket limit for photos counts only photos, so watch the total once backups run.

### Decisions
- Deletion clears storage first, then the database in one transaction, so a storage failure can always be run again.
- Deleting from Iceberg also ends its look back in time, for every dealer.
- Retention leaves a day alone while any of its events is waiting.

### For Vamika
- Fill `ml_rows`, `ml_datasets` and `ml_training` in `SLOTS` in `scripts/jobs.py`.
- `forecast.chances`, `forecast.needs_measured_test`, `recommendation.uncapped` and `recommendation.pricing.replacement` are kept when stored, in both copies.
- The training user reads through views: set `TRAINING_VIEWS=on` with its own `DATABASE_URL`. `governance.training_rows` returns the same rows.
- `agent/checkpoint.py` creates its tables at first use. Run one appraisal before the `roles` step.

### Needs the team
- `BACKUP_KEY` made once and kept in the password manager.
- Dealers' agreement before `RETENTION` is turned on.
- Both: say yes before `roles`, a deletion or a restore touches the live database.

## Release check and security headers (17 Dec 2026)

- **Sources page:** it said "explicit DATA_MODE=live required" while live lookups were on. It now says they are on (`test_sources_page.py`).
- **Security headers** on every API reply, page and file: `security.py`, `vercel.json`, `test_security_headers.py`. Camera and microphone stay allowed. The content policy only reports and blocks nothing.
- **ZAP baseline:** 2 medium and 6 low before, 1 medium and 4 low after. Details in `docs/security/README.md`.
- **Demo and deck figures:** `FINAL_FIGURES.md` and `DECK_FACTS.md`.

| Check, at defaults | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite | 503 | 0 | 84 |
| pytest, PostgreSQL 17.5 with MinIO | 576 | 0 | 11 |
| Playwright | 19 | 0 | 1 |
| Smoke, PostgreSQL | 13 | 0 | 0 |

### Decisions
- The headers have no off switch, because they change no data. To go back, remove the `SecurityHeaders` line in `main.py` and the `headers` block in `vercel.json`.
- The content policy was checked on a local production build, not on Vercel.

### Needs the team
- After the deploy, open the site once and check the camera VIN scan on a phone.
- Later: enforce the content policy once the browser reports nothing on the live site.

## Tekion data integration page (17 Dec 2026)

The "Tekion sync" page is now "Tekion data integration" and works on the deployed site with no sandbox server.

- **Sample feed:** `POST /api/integrations/apc/sample-feed` sends 38 synthetic records (41 with the duplicates and the bad record) through the same receiver rules and worker as a real webhook. Code: `platform/sample_feed.py`. Data: `scripts/sandbox/sample_feed.py` builds it from `data/sandbox/apc_sandbox.json`.
- **Isolation:** everything goes to a synthetic dealer, `tekion-sandbox`. Tests compare every demo row and screen before and after a feed, a CSV, a confirm and a clear.
- **Also on the page:** CSV upload with a sample file, readings with their method, note candidates to confirm, rejected records with reasons, and "Clear sandbox data".
- **Rollout and controls:** the old controls, in two columns. The dealer shows as Northline Motors.

| Check, at defaults | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite | 519 | 0 | 84 |
| pytest, PostgreSQL 17.5 with MinIO | 592 | 0 | 11 |
| Playwright | 20 | 0 | 1 |
| Smoke, SQLite | 13 | 0 | 0 |

The PostgreSQL run first had 1 failure, because `pg_dump` was not on that shell's path. The backup tests passed when run again with it.

### Decisions
- Sandbox appraisals are prepared and held. They are never posted, even when APC keys are set, and each says nobody approved it.
- The feed has no off switch: managers only, and it writes only to the sandbox dealer.
- Each run signs its events with its own one-time key, so the page needs no `APC_WEBHOOK_SECRET`.
- The scheduled APC pull skips the sandbox dealer.

### For Vamika
- `apps/web/src/main.tsx`: the menu label changed, and it now imports `TekionSync.css`. On phones the label shows "Tekion", because a taller bottom bar covered the button on the reading page.

## Writes are saved before the reply (17 Dec 2026)

- **The fault:** FastAPI ran the commit in `db()` after it had sent the reply, so a quick next request could read old data. This is the likely cause of the phone test stopping at "Publish report" on GitHub; that failure was never reproduced here, so it is not proven.
- **The fix:** every route uses `Depends(db, scope="function")`, which commits first. A commit that fails is now an error, not a lost write.
- **Test:** `test_commit_before_reply.py` publishes a report and opens it at once, 20 times, against a real server. Without the fix, 20 commits came after their reply. With it, none did.
- The phone test passed 10 of 10 separate runs.

| Check, at defaults | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite | 521 | 0 | 84 |
| pytest, PostgreSQL 17.5 with MinIO | 594 | 0 | 11 |
| Playwright | 20 | 0 | 1 |
| Smoke, SQLite | 13 | 0 | 0 |

### For Vamika
- `predict.py` has the same one-word change. Without it, that route would open a second session and wait on its own lock.
- New routes must use `Depends(db, scope="function")`. A test checks this.
