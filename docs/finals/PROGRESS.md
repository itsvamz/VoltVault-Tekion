# Finals progress: Battery Network

## 17 Dec 2026

| Phase | State |
| --- | --- |
| 0 Plan | Done |
| 1 Schema, contracts, migration | Done. Migration 004 run on local databases only |
| 2 Synthetic network | Done. Health and fade are close to the real cars but differ from them on the KS test, see `SYNTH_CALIBRATION.md` |
| 3 Bulk connector and Data Drop | Done. Not run on Vercel |
| 4 Ledger, consent switch, appraisal desk | Done |
| 5 Cohort model, proofs, Battery Network page | Done |
| 6 Tests and documents | Done |

Nothing from the cut list was cut.

### Tests

| Suite | `main` before | This branch |
| --- | --- | --- |
| pytest, SQLite | 316 passed, 3 skipped | 373 passed, 5 skipped |
| pytest, PostgreSQL 17.5 | 317 passed, 2 skipped | 375 passed, 3 skipped |
| Playwright | 19 passed, 1 skipped | 24 passed, 1 skipped |
| Smoke, flags off and flags on | not run | 13 of 13 both times |

The generator's own tests need numpy and are skipped in the normal environment. They passed separately (8). The skipped browser test needs a local OCR program.

The demo walk was run with every flag on. EV-2505 still shows 81 to 87% and $10,727 to $11,006.

### Decisions

- **Cohorts keep Model H's distance effect.** Added after the first synthetic run showed that cars with no reading did worse without it. The synthetic table is therefore a check, not an untouched test.
- **The cohort trainer refuses real dealers' readings.** Sharing in the ledger is not consent to train.
- **Sharing starts off** for the demo dealer, so the switch can be shown.
- **Other dealers' readings do not change the offer.** They feed only the Network estimate.
- **On phones the bottom menu scrolls** when the two new pages are on.
- **TECH_PLAN rule 13 was left alone**, because it describes the semifinal.

### Needs the team

- Agree on the database change, then follow `DEPLOY_CHECKLIST.md`.
- Create the Backblaze bucket and key.
- Decide on PRs #3 and #4: they are on `semifinal`, not on `main`. `main.py` and `staff.tsx` may conflict when they meet this branch.

## 17 Dec 2026, evening

Done while `semifinal` is being merged into `main`.

### Fresh seed

The seed was drawn by the system's random generator after the method (commit `9039cf7`) and the shipped model file were frozen. The model ran on it once and was not changed afterwards.

| Synthetic figure | Development seed 20261217 | Fresh seed 19344583, official |
| --- | --- | --- |
| Error, all cars: Model H, one dealer, network | 2.62, 1.90, 1.81 | 2.58, 1.86, 1.78 |
| Error, no reading at the dealer | 2.62, 2.65, 2.43 | 2.56, 2.56, 2.39 |
| Shipped model file: all cars, no reading | Not run | 1.80, 2.44 |
| 80% range holds, network | 80.9% | 82.1% |
| Reading at own dealer, any sharing dealer | 61.0%, 66.5% | 60.6%, 66.1% |
| Faults caught before the odometer fix | 6,401 of 6,600 | 6,405 of 6,600 |
| Faults caught after it | 6,411 of 6,600 | 6,417 of 6,600 |
| Good rows held, before and after | 25, 15 | 32, 20 |

The development report is kept in `docs/ml/reports/finals_synthetic_dev.json`.

### Decisions

- **One change to the checks.** When a car's odometer readings disagree, hold the visit that disagrees with the most others. It was found and tested on the development seed, then scored on the fresh one.
- **No rule for charge typed as health with no clue.** Holding every surprisingly low value would hide failing packs.
- **The run report now records** temporary disk, memory and processors, for the Vercel rehearsal.
- **Layout:** the fault check sits beside the held rows on wide screens, and the pipeline check comes before the cohort charts.

### Tests

| Suite | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite | 376 | 0 | 5 |
| pytest, PostgreSQL 17.5 | 378 | 0 | 3 |
| Playwright | 24 | 0 | 1 |

The generator's 8 tests passed separately. An earlier run had failures: two browser tests while the laptop was asleep, one new test that relied on row order (fixed), and an older rate-limit test that fails if the clock passes a full minute between its calls (not changed).

## 17 Dec 2026, night: merged with the new `main`

`main` (`0bf7a43`, the semifinal release with price rule v3) was merged into this branch.

- **EV-2505 did not change** after the demo reading: 81 to 87%, $10,727 to $11,006. Before the reading, the top of the range is $11,169 instead of $11,170.
- **Flags off:** all 120 recorded answers match the new `main`. `fleet_digest.json` was recorded again from `main`, because price rule v3 and the new life chances changed 117 of them there.
- **Synthetic numbers stand.** The trained health model has the same values. The generator gives the same 50,000-row file.

### Fixed while merging

- **A leaving dealer.** The new deletion job did not know the network's tables and files. It now deletes shared readings, loads, scores and export files, with every stored version. The API's own deletion removes the rows.
- **Separate database users.** The roles step took the network's rights away. It now gives them out again.
- **Database sessions** on two network routes now close before the reply, as everywhere else.
- **The real-car file left the repo.** The generator now uses a small file of quantiles, and three proof tests need `ML_DATABASE_URL`. They were run once by hand on the original 2,742 rows and pass.
- **Security headers** are also sent by the ingest function.

### Tests

| Suite | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite | 582 | 0 | 91 |
| pytest, PostgreSQL 17.5 | 658 | 0 | 15 |
| Playwright | 27 | 0 | 1 |
| Smoke, flags off and on | 13 and 13 | 0 | |

### Needs the team

- The landing page (`facts.ts`) and TECH_PLAN rule 13 still show the counts from `main`: 520 and 23.
- Two files are numbered 004: `004_battery_network.sql` (this work, by hand) and Alembic's `0004_core_schema_part_2.py`. They are not related.
