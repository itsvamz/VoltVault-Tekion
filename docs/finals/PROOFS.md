# Proofs for the Tekion Battery Network

Sections 1 to 3 use real cars only and are written by `.venv/bin/python -m scripts.ml.finals_proofs`. Do not edit them by hand. Errors are in points of battery health. A model that loses is still reported.

## 1. Network learning curve (real cars)

The shipped linear model, fitted on more and more cars. Every fit is scored on the same 549 held-out cars from Czechia, Slovakia and Poland (development test). The 549 cars are development data (TECH_PLAN rule 6): they were already used to choose the linear model, so this is not a locked test.

| Training cars | Draws | Average error (points) | 95% of draws | Worst draw | 80% range covers | Range width |
| --- | --- | --- | --- | --- | --- | --- |
| 50 | 20 | 2.37 | 2.21 to 2.79 | 2.85 | 80.3% | 7.50 |
| 100 | 20 | 2.30 | 2.20 to 2.47 | 2.51 | 81.0% | 7.34 |
| 200 | 20 | 2.28 | 2.21 to 2.42 | 2.43 | 81.0% | 7.31 |
| 500 | 20 | 2.23 | 2.20 to 2.28 | 2.29 | 81.0% | 7.12 |
| 1,000 | 20 | 2.22 | 2.20 to 2.24 | 2.24 | 81.0% | 7.08 |
| 1,645 | 1 | 2.22 | one fit | 2.22 | 80.9% | 7.07 |

"95% of draws" is the 2.5 to 97.5 percentile across 20 random picks of training cars. The full set is one fit. Its 95% interval from resampling the 549 test cars is 2.04 to 2.41. The two intervals measure different things.

By age group, average error (worst draw in brackets). Only groups with 100 or more test cars are shown:

| Training cars | 3 to 4 years (133 cars) | 4 to 5 years (148 cars) | 5 to 7 years (182 cars) |
| --- | --- | --- | --- |
| 50 | 1.74 (2.22) | 1.95 (2.39) | 3.01 (3.83) |
| 100 | 1.63 (1.77) | 1.87 (2.05) | 3.02 (3.46) |
| 200 | 1.67 (1.98) | 1.87 (2.10) | 2.96 (3.23) |
| 500 | 1.64 (1.70) | 1.83 (1.90) | 2.94 (3.09) |
| 1,000 | 1.61 (1.65) | 1.81 (1.83) | 2.94 (3.01) |
| 1,645 | 1.62 (1.62) | 1.81 (1.81) | 2.94 (2.94) |

**What it shows.** The curve flattens early. 500 cars already give an average error of 2.23, within 2% of the 2.22 from all 1,645. This model has only four numbers to learn, so it learns quickly. More cars mostly remove bad luck: the worst draw of 50 cars gives 2.85, the worst draw of 1,000 gives 2.24.

**What it does not show.** It does not show that a bigger network keeps lowering this model's average error. The ranges always use the same 548 calibration cars, and a dealer with only 50 cars would not have those, so its ranges would be less reliable than its row suggests. The draws come from one pool and the large ones share many cars, so their spread looks smaller than it would with new cars. The data has no make, model or dealer, so it cannot test what sharing does for one model of car.

Command: `.venv/bin/python -m scripts.ml.finals_proofs --only learning`. Report: `docs/ml/reports/finals_learning_curve.json`.

## 2. Pooling on real fleet cars

9 RWTH fleet cars (Germany, 2014 to 2016): last capacity test hidden, leave one car out. 27 tests in total. Health here is relative to the best tested pack of the same model, not to the pack when new. These are not the 549 cars.

| Method | Average error (points) | 95% interval |
| --- | --- | --- |
| Own line only (no pooling) | 7.45 | 3.48 to 12.36 |
| Partial pooling | 5.59 | 2.80 to 8.68 |
| No change since the last test | 4.91 | 2.40 to 7.68 |

| Car | Earlier tests | Last test | Own line | Pooled | No change | Weight on own rate |
| --- | --- | --- | --- | --- | --- | --- |
| Smart-1 | 3 | 85.6 | 91.0 (off 5.4) | 91.5 (off 5.9) | 92.8 (off 7.2) | 0.81 |
| Smart-2 | 3 | 97.3 | 99.9 (off 2.6) | 96.8 (off 0.6) | 97.7 (off 0.4) | 0.57 |
| Smart-3 | 2 | 90.2 | 68.1 (off 22.1) | 80.9 (off 9.3) | 82.6 (off 7.7) | 0.54 |
| Smart-4 | 1 | 97.2 | 98.5 (off 1.3) | 96.2 (off 1.0) | 98.5 (off 1.3) | 0.00 |
| Smart-5 | 1 | 96.7 | 92.0 (off 4.8) | 88.9 (off 7.8) | 92.0 (off 4.8) | 0.00 |
| Smart-6 | 2 | 93.3 | 86.4 (off 6.9) | 91.0 (off 2.3) | 91.4 (off 1.9) | 0.58 |
| iMiEV-1 | 3 | 100.0 | 100.2 (off 0.2) | 98.8 (off 1.2) | 100.0 (off 0.0) | 0.79 |
| iOn-1 | 2 | 100.0 | 83.3 (off 16.7) | 84.3 (off 15.7) | 86.0 (off 14.0) | 0.61 |
| iOn-2 | 1 | 93.0 | 100.0 (off 7.0) | 99.5 (off 6.5) | 100.0 (off 7.0) | 0.00 |

**How pooling works.** Car rate = w x own rate + (1 - w) x rate of the other cars. w = own precision / (own precision + cohort precision). Own precision is the sum of t² / noise² over the car's earlier tests, with t in years from its first test. That is the same as adding 1 / noise² for each test and comparing it with the cohort's spread in health points at that age. The rate, spread and noise come from the other cars only. With one earlier test there is no own rate, so w is 0.

**What it shows.** Pooling has an average error 1.86 points lower than the own line (better on 6 cars, worse on 3). The 95% interval of the improvement, -0.50 to 5.01, includes zero, so this is not a proven difference. Pooling has an average error 0.68 points higher than assuming no change (better on 3 cars, worse on 6). The 95% interval of the improvement, -1.55 to 0.12, includes zero, so this is not a proven difference. On the 6 cars with two or more earlier tests the errors are 8.99 (own line), 5.83 (pooled) and 5.18 (no change).

**What it does not show.** 9 cars is early evidence only, whichever way it comes out. One car can move every average here. The tests are noisy: some cars appear to gain health. The first test is treated as exact, so the weights on the own rate (0.54 to 0.81) are somewhat too high. With test noise taken out of the cars' spread, the spread left is zero in 6 of 9 runs, so this data cannot show that these cars really fade at different rates.

Other versions, for comparison only: other cars' rate only 6.53; own line, free start 7.33; partial pooling, free start 5.64; partial pooling, noise taken out of the spread 6.08. "Free start" does not force the line through the first test.

Command: `.venv/bin/python -m scripts.ml.finals_proofs --only pooling`. Report: `docs/ml/reports/finals_pooling.json`.

## 3. Curve shape (real cars)

If batteries fade faster at first, a curve should fit better than a line. We tried the square root of age in place of age, and both together. Ranges are calibrated the same way. Scored on the 549 held-out cars from Czechia, Slovakia and Poland (development test) and in cross-validation. The 549 cars are development data (TECH_PLAN rule 6): they were already used to choose the linear model, so this is not a locked test.

| Model | Scored on | Average error | 95% interval of the improvement | 80% range covers | Range width | Rule 9 |
| --- | --- | --- | --- | --- | --- | --- |
| Straight line in age (in use) | 549 cars | 2.220 | in use | 80.9% | 7.07 | in use |
| Square root of age | 549 cars | 2.234 | -0.040 to 0.012 | 81.6% | 7.30 | not passed |
| Age and square root of age | 549 cars | 2.250 | -0.059 to -0.001 | 81.4% | 7.01 | not passed |
| Straight line in age (in use) | 5 x 3 cross-validation | 2.169 | in use | 81.2% | 7.10 | in use |
| Square root of age | 5 x 3 cross-validation | 2.178 | -0.018 to 0.001 | 81.0% | 7.15 | not passed |
| Age and square root of age | 5 x 3 cross-validation | 2.186 | -0.026 to -0.007 | 80.9% | 7.08 | not passed |

**What it shows.** Neither curve passed rule 9, so the straight line stays in use. Rule 9 needs an average error at least 5% lower, an improvement interval above zero, no wider range and no loss of coverage, on both.

Every reason:

- Square root of age, 549 cars: average error 2.234 is not at least 5% below 2.22; the improvement's 95% interval [-0.04, 0.012] does not exclude zero; the range is wider (7.299 vs 7.071); coverage is no lower overall.
- Square root of age, cross-validation: average error 2.178 is not at least 5% below 2.169; the improvement's 95% interval [-0.018, 0.001] does not exclude zero; the range is wider (7.148 vs 7.098); coverage is lower overall (0.81 vs 0.812); coverage is lower in age 0+ (369 cars): 0.807 vs 0.816; coverage is lower in age 4+ (768 cars): 0.812 vs 0.813; coverage is lower in age 5+ (879 cars): 0.81 vs 0.812; coverage is lower in age 7+ (111 cars): 0.829 vs 0.835.
- Age and square root of age, 549 cars: average error 2.25 is not at least 5% below 2.22; the improvement's 95% interval [-0.059, -0.001] does not exclude zero; the range is no wider; coverage is no lower overall.
- Age and square root of age, cross-validation: average error 2.186 is not at least 5% below 2.169; the improvement's 95% interval [-0.026, -0.007] does not exclude zero; the range is no wider; coverage is lower overall (0.809 vs 0.812); coverage is lower in age 0+ (369 cars): 0.8 vs 0.816; coverage is lower in age 4+ (768 cars): 0.812 vs 0.813; coverage is lower in age 5+ (879 cars): 0.811 vs 0.812; coverage is lower in age 7+ (111 cars): 0.82 vs 0.835.

**What it does not show.** Each car was tested once, so this compares cars of different ages. It does not follow one battery over time. It does not prove that batteries fade in a straight line, only that a curve in age does not help enough on these cars.

Command: `.venv/bin/python -m scripts.ml.finals_proofs --only shape`. Report: `docs/ml/reports/finals_curve_shape.json`.

## 4. Synthetic harness

**Synthetic. This checks that the pipeline works. It is not real-world accuracy.**

20,391 car and dealer pairs, 6 sharing dealers, fictional makes. Each estimate is compared with the true health the generator wrote, which the pipeline never reads.

| Estimate | Error, all cars | Error, cars with no reading at their dealer | 80% range covers | Range width |
| --- | --- | --- | --- | --- |
| Model H only, no readings | 2.58 | 2.56 | 78.1% | 8.23 |
| One dealer's readings | 1.86 | 2.56 | 82.0% | 6.03 |
| All sharing dealers | 1.78 | 2.39 | 82.1% | 5.57 |
| All sharing dealers, shipped model file | 1.80 | 2.44 | 81.3% | 5.57 |

- Cars with a battery reading: 60.6% at their own dealer, 66.1% at any sharing dealer.
- Fault checks on the 1,000,000-row file: 6,417 of 6,600 injected faults caught (recall 97.2%, precision 99.6%). 20 good rows were stopped and 5 were changed by mistake, out of 103,400.

| Fault | Injected | Caught | Missed |
| --- | --- | --- | --- |
| charge_as_health | 1,100 | 940 | 160 |
| duplicate | 1,100 | 1,100 | 0 |
| junk_dealer | 1,100 | 1,100 | 0 |
| km_as_miles | 1,100 | 1,077 | 23 |
| missing_vin | 1,100 | 1,100 | 0 |
| out_of_order | 1,100 | 1,100 | 0 |

Before one fix to the odometer check, the same file gave 6,405 caught, 32 good rows stopped and 5 changed. The fix was found on the development seed: hold the visit that disagrees with the most others, not the ones after it.

What it misses: charge percentages typed under the normal health label with nothing else to give them away, and some km readings, about half of them on cars with only one or two visits to compare. We add no rule that holds every surprisingly low value, because it would also hide packs that are really failing.

Seed 19344583, drawn at random after the method and the shipped model file were frozen, and run once. The shipped row uses a model file learned on the earlier development seed. Development figures are in PROGRESS.md.

Commands, on a local database: `python -m scripts.synth.tekion_network --size 1m --seed 19344583 --tag fresh`, `python -m scripts.synth.load_local data/synthetic/network_fresh.csv.gz`, `python -m scripts.synth.harness`.

## 5. What did not work

- **A curve instead of a line.** The square root of age did not pass rule 9 on real cars: 2.234 points of error against 2.220 for the straight line (section 3). The line stays.
- **Pooling on the RWTH fleet cars is inconclusive.** Over nine cars it beats each car's own line by 1.86 points, but the interval, -0.50 to 5.01, includes zero. Assuming no change since the last test did better than both (section 2).
- **More cars stop helping at about 500.** Error is 2.23 with 500 real cars and 2.22 with 1,645 (section 1). More cars make the estimate steadier, not much more accurate.
- **Charge typed as health, with no other clue, still gets through:** 160 of 1,100 in the synthetic file (section 4).
