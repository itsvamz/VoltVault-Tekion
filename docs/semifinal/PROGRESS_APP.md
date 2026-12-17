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
