# Synthetic network: calibration against the real cars

Written by `.venv-ml/bin/python -m scripts.synth.tekion_network --calibrate-report` with seed 20261217. Do not edit by hand.

Real: 2,742 cars tested at resale (Zenodo 10.5281/zenodo.22643868, CC BY 4.0). Synthetic: the 20,000 EVs of the 1m export, each seen once at a random resale moment, with lab test noise added. This is about the test data. It is not model performance.

| Measure | Cars | Count | Mean | SD | 10th | 50th | 90th |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Age, years | real | 2,742 | 4.41 | 1.54 | 2.65 | 4.31 | 5.81 |
| Age, years | synthetic | 20,000 | 4.29 | 1.24 | 2.66 | 4.28 | 5.60 |
| Distance, km | real | 2,742 | 78,742 | 41,063 | 27,036 | 75,562 | 134,189 |
| Distance, km | synthetic | 20,000 | 77,879 | 40,521 | 27,460 | 74,112 | 133,531 |
| Health, % | real | 2,742 | 92.76 | 3.98 | 88.00 | 93.00 | 97.50 |
| Health, % | synthetic | 20,000 | 92.71 | 3.63 | 88.00 | 93.30 | 96.70 |
| Yearly fade, points (cars 1 year or older) | real | 2,710 | 1.68 | 0.77 | 0.69 | 1.67 | 2.61 |
| Yearly fade, points (cars 1 year or older) | synthetic | 19,807 | 1.74 | 0.78 | 0.87 | 1.61 | 2.77 |

All lost points divided by all years: real 1.64 a year, synthetic 1.70 a year.

## Two-sample Kolmogorov-Smirnov test

The statistic is the largest gap between the two cumulative curves: 0 is identical, 1 is fully apart.

| Measure | Statistic | p-value |
| --- | --- | --- |
| Age, years | 0.026 | 0.08 |
| Distance, km | 0.022 | 0.21 |
| Health, % | 0.063 | 7.4e-09 |
| Yearly fade, points (cars 1 year or older) | 0.060 | 6.6e-08 |

The p-value is below 0.05 for: health, yearly fade. So the two groups are not the same there. With samples this large, small differences also give small p-values, so read the statistic and the table for the size of the gap.

## Known differences

- Age and yearly distance are drawn from the real cars' quantiles, so a close match there is by design. Health comes from the fade formula, with constants set by search against the same cars.
- Model years stop at 2018, so the oldest real cars have no match. Oldest: real 14.4 years, synthetic 8.9 years.
- 43% of the real health values are whole numbers. The synthetic values are not rounded that way.
- Makes, models, dealers, and how fast each one fades, are made up. None stands for a real brand or place.
