# New figures and where each comes from

Figures already in the deck are unchanged. `test_fleet_unchanged.py` compares 120 answers (every demo car, three roles) with `main`, with the flags off.

## Real cars

| Figure | Value | From |
| --- | --- | --- |
| Error with 50, 500 and 1,645 training cars, on 549 held-out cars | 2.37, 2.23, 2.22 points | `scripts/ml/finals_proofs.py` |
| Worst of 20 draws, 50 and 500 cars | 2.85, 2.29 points | same |
| Pooling against each car's own line, 9 fleet cars | 5.59 against 7.45; improvement 1.86 (-0.50 to 5.01), not proven | same |
| Assuming no change, same 9 cars | 4.91 | same |
| Square root of age against a straight line, 549 cars | 2.234 against 2.220, did not pass rule 9 | same |

The 549 cars were already used to choose the model, so they are a development test, not a locked one.

## Synthetic: checks the pipeline, not real-world accuracy

Seed 19344583, drawn at random after the method and the shipped model file were frozen. The model was run on it once. These replace the development figures, which are in [PROGRESS.md](PROGRESS.md).

| Figure | Value | From |
| --- | --- | --- |
| Error, all cars: Model H only, one dealer, network | 2.58, 1.86, 1.78 points | `scripts/synth/harness.py` |
| Error, cars with no reading at their dealer | 2.56, 2.56, 2.39 points | same |
| The same two with the shipped model file, not refitted | 1.80, 2.44 points | same |
| 80% range holds: network, shipped file | 82.1%, 81.3% | same |
| Cars with a reading: own dealer, any sharing dealer | 60.6%, 66.1% | same |
| Planted faults caught, 1,000,000 rows | 6,417 of 6,600 (97.2%), precision 99.6% | same, after one fix to the odometer check |
| Same, before the fix | 6,405 of 6,600 (97.0%), precision 99.4% | same |
| Good rows held by mistake | 20 of 103,400 (32 before the fix), and 5 changed | same |
| Planted faults caught, 50,000-row sample in the demo | 322 of 330 | `scripts/synth/load_local.py` |

### The 183 missed faults

| Fault | Missed | Why |
| --- | --- | --- |
| Charge sent as health | 160 of 1,100 | A plain number under the normal health label. Nothing in the file says it is charge |
| Kilometres sent as miles | 23 of 1,100 | 13 are on cars with one or two visits, so there is little to compare with |
| Duplicates, junk dealer, missing VIN, out of order | 0 of 4,400 | |

### The 20 good rows held by mistake

| Reason given | Rows | Why |
| --- | --- | --- |
| Health rose too fast | 13 | Two noisy readings far apart. 5 of these cars also had a planted fault |
| Odometer went down | 7 | All on cars with a planted fault |

## Speed, on one laptop with synthetic files

| Figure | Value | From |
| --- | --- | --- |
| 1,000,000 rows, three runs | 27.0, 17.6, 18.8 s | `scripts/synth/load_local.py` |
| 1,000,000 rows with one thread | 22.8 s, 57 MB of temporary files | same, `INGEST_THREADS=1` |
| Ten files of 1,000,000 rows at once | 78.7 s, 228,080 of 228,080 readings stored | same, `--side-by-side` |

## Not yet evaluated

- Speed on Vercel, Neon and Backblaze B2.
- The benefit of sharing between dealers on real cars.
- Cohorts of real cars.

## What did not work

- The square-root curve failed rule 9, so fade stays a straight line.
- Pooling on the nine RWTH fleet cars is inconclusive, and assuming no change did better.
- The learning curve is flat after about 500 cars. Say "steadier", not "more accurate with every car".
