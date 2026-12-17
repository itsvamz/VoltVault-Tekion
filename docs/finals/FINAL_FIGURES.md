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

| Figure | Value | From |
| --- | --- | --- |
| Error, all cars: Model H only, one dealer, network | 2.62, 1.90, 1.81 points | `scripts/synth/harness.py` |
| Error, cars with no reading at their dealer | 2.62, 2.65, 2.43 points | same |
| 80% range holds, network | 80.9% | same |
| Cars with a reading: own dealer, any sharing dealer | 61.0%, 66.5% | same |
| Planted faults caught, 1,000,000 rows | 6,401 of 6,600 (97.0%), precision 99.6% | same |
| Good rows held by mistake | 25 of 103,400, and 4 changed | same |
| Planted faults caught, 50,000-row sample | 322 of 330 | `scripts/synth/load_local.py` |

## Speed, on one laptop with synthetic files

| Figure | Value | From |
| --- | --- | --- |
| 1,000,000 rows, three runs | 27.0, 17.6, 18.8 s | `scripts/synth/load_local.py` |
| Ten files of 1,000,000 rows at once | 78.7 s, 228,080 of 228,080 readings stored | same, `--side-by-side` |

## Not yet evaluated

- Speed on Vercel, Neon and Backblaze B2.
- The benefit of sharing between dealers on real cars.
- Cohorts of real cars.
