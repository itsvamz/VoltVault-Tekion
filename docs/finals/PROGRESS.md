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
- **Other rooftops' readings do not change the offer.** They feed only the Network estimate.
- **On phones the bottom menu scrolls** when the two new pages are on.
- **TECH_PLAN rule 13 was left alone**, because it describes the semifinal.

### Needs the team

- Agree on the database change, then follow `DEPLOY_CHECKLIST.md`.
- Create the Backblaze bucket and key.
## 17 Dec 2026, evening: brought onto the live `main`

The branch was built before PRs #3 and #4 reached `main`. It now sits on `0bf7a43`, with these fixes:

- **Bulk readings stay out of the appraisal.** A car created later in the app took a dealer's exported dashboard values as "OEM diagnostic tool" readings, which could move an offer.
- **A leaving dealer takes everything.** Both deletion jobs now cover runs, scores, held rows, consent, shared readings and export files (`network/forget.py`). They stop before deleting anything if `LEDGER_SALT` is missing while the dealer is sharing.
- **Uploads are limited** by address, by day and by size in demo mode.
- **The phone menu scrolls** from the first page. Its style used to load only with the new pages.
- **The ingest function left the website's Vercel project** (`deploy/ingest/`). With it there the deployment failed, so the site could not have been updated. Data Drop runs on a laptop until the service has a home of its own.
- **The proofs read the training database**, like every other training script, and give the same results.
- `fleet_digest.json` was made again from `0bf7a43`. With the flags off, all 120 answers match it.

**Checks:** pytest 580 passed, 93 skipped (SQLite); the five proofs that need the training database passed against it; Playwright 28 passed; ruff, typecheck, build and format pass.

## 17 Dec 2026, evening: fresh seed and checks

Done on the branch while `main` was being updated.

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

## 17 Dec 2026, night: branch and `main` brought together

Vamika put the branch on `main` (`2ef776f`) with their corrections while the evening work was still on the branch. This merge keeps their version wherever both sides had changed the same thing.

### What this adds to `main`

- The fresh-seed numbers, the odometer fix, "What did not work" and the wide-screen layout.
- `test_without_migration.py`: the app runs on a database without migration 004.
- **Separate database users:** the roles step took the network's rights away. It now gives them out again.
- **The generator works again without the real-car file.** It uses a small file of quantiles and gives the same 50,000-row file.

### Checked

- **EV-2505:** 81 to 87%, $10,727 to $11,006 after the demo reading, as before. Before the reading, the top of the range is $11,169 instead of $11,170 (price rule v3).
- **Synthetic numbers stand.** The trained health model has the same values.

### Tests

| Suite | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| pytest, SQLite | 587 | 0 | 93 |
| pytest, PostgreSQL 17.5 | 663 | 0 | 17 |
| Playwright | 27 | 0 | 1 |
| Smoke, flags off and on | 13 and 13 | 0 | 0 |

The skipped browser test needs a local text-reading tool. `main` counts it, so the landing page says 28. The landing page says 580 backend tests, its count before this merge.

## 18 Dec 2026: demo data and local demo

- Impossible cars fixed in the fleet, the Tekion sandbox and the sample CSV. Table, sources and what was left alone: `DEMO_DATA_AUDIT.md`. No quoted figure changed.
- `scripts/demo_local.sh` and `LOCAL_DEMO.md`: one way to start, reset and check the stage demo, always on the local database.
- Found in rehearsal and fixed: the one-million-row sample (34 MB) was stopped by the demo's 25 MB upload cap.
- Found, and fixed below: with a local AI model set, the worker read each repair order note inside the write lock, so the sample feed took over a minute and sign-in answered 503.
- Tests: pytest 596 passed, 93 skipped (SQLite); 672 passed, 17 skipped (PostgreSQL); Playwright 27 passed, 1 skipped; smoke 13 of 13 with the flags off and on.

## 18 Dec 2026, later: learn step, quick scan, wording, AI freeze

- **Learn from Tekion data.** Step 7 on the Tekion data integration page, behind `FEATURE_TEKION_LEARN` (off by default, on in the local demo). Synthetic sandbox data only. The sample feed brings 300 made-up past trade-ins, each with a later independent test. "Train on this Tekion data" matches our saved predictions to those tests, refits Model H's line on the 1,645 real Zenodo training cars plus 151 of the made-up cars, adds a wear rate per car model, and scores both models on 93 held-out made-up cars. It never writes the live model or an offer. Code: `platform/learn.py`, data: `scripts/sandbox/learn_data.py`.

| Synthetic, 93 held-out cars | Current model | Challenger |
| --- | --- | --- |
| Average error | 2.65 points | 2.27 points |
| True health inside the 80% range | 69% | 84% |
| Width of the range | 6.5 points | 7.9 points |

  Decision under TECH_PLAN rule 9: **Keep current model**, because the range is wider. This is the first result we got; the data and method were not changed after seeing it.
- **Quick scan.** With thin evidence the appraisal desk shows "Take a 1-minute scan now", which opens Add reading.
- **Wording.** Shared readings are now described as between rooftops in one dealer group (consented). The ledger does not check that two dealers are in the same group, see `BATTERY_NETWORK.md`, Limits.
- **AI freeze fixed.** Notes are read before the write lock is taken. The chat, the appraisal agent and photo reading hold no transaction while a model answers. The worker also stops at its time limit inside a batch. With the real local model on, the feed stopped at 54 seconds with 27 events waiting, and the slowest sign-in was 0.6 s. Tests: `test_ai_holds_no_lock.py`.
- **Three 2024 Mach-Es** now start on 15 January 2024. Second-life supply by 2036 is **1.18 MWh** (was 1.16), or 1.20 after the demo reading (was 1.18). Capacity kept in use is 2 to 2.26 MWh (was 2.25). Every figure: `DEMO_DATA_AUDIT.md`.
- `demo_local.sh reset` also clears the Tekion sandbox data.

Decision: the learn step got its own flag, so merging changes nothing on the live site until someone turns it on.

Needs the team: Vamika to approve the dealer-group wording; any slide that says 1.16 or 1.18 MWh, or 2.25 MWh, needs the new figure.

Tests: pytest 609 passed, 93 skipped (SQLite); 685 passed, 17 skipped (PostgreSQL); Playwright 29 passed, 1 skipped; smoke 13 of 13 with the flags off and on. Build, format, ruff and function size pass. The landing page still says 580 and 28.

## 18 Dec 2026, night: after Vamika's review

- **Dealer sharing is out of the product.** No Network page, menu item or appraisal desk cards, even with the flags on. Both flags stay off by default. Code, tables and backend tests are kept.
- **One Tekion page.** Data Drop moved into "Tekion data integration", which now reads top to bottom: Live events, History import, What the model found, Learn, Back to Tekion. `/data-drop` leads there.
- **What the model found** is new: health spread, the five cars most worth a test (the dashboard's own ranking) and how many cars have no reading. It is worked out during the import and kept in the run report, with VINs cut to six characters. Code: `network/findings.py`.
- **On Vercel** part 2 says "History import runs as a separate service; shown from the local demo", and part 3 is hidden. The learn step shows only with its flag.
- **Back to Tekion** lists the five sample appraisals with "Needs a check" in place of a price: the sample feed does not say whether the starting value already counts the battery, so the pricing rule holds back.
- **Learning curve** (549 real held-out cars) moved to the Technology page, health tab.

Tests: pytest 612 passed, 93 skipped (SQLite); 688 passed, 17 skipped (PostgreSQL); Playwright 30 passed, 1 skipped; smoke 13 of 13 with the flags off and on. Build, format, ruff and function size pass. Local demo rehearsed on PostgreSQL, then reset. No quoted figure moved.
