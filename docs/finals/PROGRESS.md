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
