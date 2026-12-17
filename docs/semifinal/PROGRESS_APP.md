# App database and platform: progress (Sneha)

Steps 7, 8, 9, 11 and 12 of [FULL_PLAN.md](FULL_PLAN.md), on branch `work/app-database`.

## Step 7: app schema, part 1 (17 Dec 2026)

**Done on local databases only. The live database was not touched.** Double writing is off by default.

### What changed
- **Tables:** Alembic `0003_core_schema` adds the 10 tables of the plan to a Postgres schema called `core`, beside the old ones. Foreign keys include the dealer. Row-level security also binds the table owner. Valuations, predictions, outcomes and appraisals refuse updates.
- **Writing both:** with `CORE_WRITES=on`, `store.put` also writes `core` in the same transaction (`core_schema.py`). `get` and `all_records` are unchanged, and every read still comes from `records`.
- **Copy and compare:** `scripts/platform/core_backfill.py`. It rebuilds each record from `core`, and also checks every column against the record.
- **Predictions:** `predictions.record` exists, with the shape agreed in the handover. `POST /api/predict` finds it and now saves its results. Predictions behind an appraisal are linked to it, using only what the decision stored.
- **Locks:** one write lock per dealer. Start-up and demo reset still wait for every dealer.
- **Direct use of `records`:** demo reset, calibration clear, `scripts/reset.py`, `governance.py`, `drift_report.py` and `nightly.py` go through `store` now.
- **Duplicate VIN:** the identity form refuses a VIN that another vehicle of the dealer already has (409). `core` allows one car per VIN per dealer, and this form was the only way to break that.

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
