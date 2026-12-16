# Model L trajectories

Built by `scripts/ml/build_trajectories.py` from the files in `data/raw/field/`. The table is
`docs/ml/trajectories.csv`; usage features per car are in `docs/ml/trajectories_usage.csv`.

## Counts per dataset

| Dataset | Allowed use | Kind | Vehicles | Readings | Note |
| --- | --- | --- | --- | --- | --- |
| `bev-commercial-fleets` | train | tested | 9 | 27 | Chassis-dynamometer capacity tests, 2014 to 2016 |
| `tumftm-uds` | benchmark-only | BMS-only | 0 | 0 | not downloaded (benchmark only, no capacity or SOH labels) |
| `ieee-300-vehicles` | not-cleared | estimated | 0 | 0 | manual (IEEE DataPort subscription); not cleared |
| `changan-natcomms` | not-cleared | unknown | 0 | 0 | manual (read the data availability statement); not cleared |
| `evbattery` | benchmark-only | estimated | 0 | 0 | not downloaded (CC BY-NC-SA, benchmark only) |
| `osti-1876633` | not-cleared | tested | 0 | 0 | manual (no licence stated on the dataset page); not cleared |

No BMS-only or estimated dataset is both cleared and on disk, so the prior spread of
ageing rates comes from the tested cars alone.

## Label rule

Fixed before any model was fitted. See the docstring of `build_trajectories.py`:
one reading per test date; the dynamometer discharge is preferred, then the recharge;
a test needs a state-of-charge window of at least 85 points; health is
100 x Ah / the best valid Ah of the same model and direction in this dataset
("% of the best tested pack of that model in the dataset", not of the nameplate).

Reference Ah: Smart charge 50.9; Smart discharge 49.18; iMiEV charge 44.14; iMiEV discharge 44.82; iOn charge 42.21; iOn discharge 40.5.

## Readings per vehicle

| Vehicle | Model | Readings | First | Last | Span (years) | Health first -> last |
| --- | --- | --- | --- | --- | --- | --- |
| rwth-Smart-1 | Smart | 4 | 2014-03-11 | 2016-02-17 | 1.94 | 96.83 -> 85.56 |
| rwth-Smart-2 | Smart | 4 | 2014-10-23 | 2016-06-30 | 1.69 | 96.44 -> 97.34 |
| rwth-Smart-3 | Smart | 3 | 2015-02-03 | 2016-06-29 | 1.40 | 98.29 -> 90.23 |
| rwth-Smart-4 | Smart | 2 | 2014-09-29 | 2015-10-29 | 1.08 | 98.52 -> 97.18 |
| rwth-Smart-5 | Smart | 2 | 2014-09-29 | 2015-10-29 | 1.08 | 91.98 -> 96.74 |
| rwth-Smart-6 | Smart | 3 | 2014-09-30 | 2016-05-02 | 1.59 | 100.0 -> 93.3 |
| rwth-iMiEV-1 | iMiEV | 4 | 2014-03-12 | 2016-02-17 | 1.94 | 97.87 -> 100.0 |
| rwth-iOn-1 | iOn | 3 | 2014-10-02 | 2016-05-03 | 1.59 | 90.57 -> 100.0 |
| rwth-iOn-2 | iOn | 2 | 2015-09-29 | 2016-05-02 | 0.59 | 100.0 -> 93.01 |

## Excluded test directions (5)

| Vehicle | Test | Direction | Date | Reason |
| --- | --- | --- | --- | --- |
| rwth-Smart-1 | 4 | discharge | 2016-02-17 | discharge window 81.6 points |
| rwth-Smart-3 | 2 | discharge | 2015-10-28 | discharge window 80.2 points |
| rwth-iMiEV-1 | 4 | discharge | 2016-02-16 | discharge window 5.0 points |
| rwth-iOn-2 | 1 | charge | 2014-10-01 | charge window 82.0 points |
| rwth-iOn-2 | 2 | discharge | 2015-09-29 | discharge window 5.0 points |

Attribution: Rücker, Figgener, Schoeneberger and Sauer (RWTH Aachen, 2024), dataset DOI
10.18154/RWTH-2024-01907, CC BY 4.0. Values here are derived (integrated charge throughput).
