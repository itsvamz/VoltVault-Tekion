# Demo data audit

Every real make, model and year in the demo and sample data, checked against US model years and pack sizes. `apps/api/tests/test_demo_data_years.py` keeps it that way. The synthetic network uses fictional makes and is not part of this.

## Fixed

| Car | Where | Problem | Fix |
| --- | --- | --- | --- |
| 2024 Chevrolet Bolt EUV (EV-2404, 2408, 2412, 2416, 2420, 2424) | Demo fleet, and screenshots of it | Last model year was 2023 | 2023. Price, health and route are the same. The warranty card now has the 2023 rule |
| 2019 Ford Mustang Mach-E, 88 kWh (S1004) | Tekion sample feed | Sold from model year 2021 | 2022, 91 kWh |
| 2019 Hyundai Ioniq 5 (S1008) | Tekion sample feed | Sold in the US from model year 2022 | 2022 |
| 2019 Chevrolet Bolt EV, 65 kWh (S1001) | Tekion sample feed | The 2019 pack was 60 kWh | 60 kWh |
| 2019 and 2020 Mach-E; 2020 and 2021 Ioniq 5; 2019 to 2021 Kia EV6; 2022 Mach-E with 88 kWh (S1009, S1010, S1013, S1014 and 13 cars of the other two dealers) | Tekion sandbox file | Not sold that year, or wrong pack | Mach-E 2021 or 2022, Ioniq 5 and EV6 2022, 2022 Mach-E 91 kWh |
| 2026 Chevrolet Bolt EV, bought new | Sandbox deals | GM sold no 2026 Bolt | 2026 Equinox EV |
| 2020 and 2021 Bolt EUV (D-5105, 5109, 5113, 5137, 5157) | Sales CSV to download | Sold from model year 2022 | 2022 |
| 2024 Bolt EUV (D-5101, 5121, 5125, 5129, 5145, 5153) and 2024 Bolt EV (D-5120) | Sales CSV to download | Last model year was 2023 | 2023 |
| Nissan Leaf tested with Ford FDRS, Bolt with Kia KDS, and similar | Sandbox repair orders and notes | A car maker's tool tests its own cars, and LeafSpy is for the Leaf | The car maker's own tool |
| EV-2407, EV-2415, EV-2423 ("Stale evidence") | Demo fleet readings | Up to 37,844 miles at 8 months old | Reading miles follow the car's age. Only the miles-remaining line of these three cars moves |

A sandbox car with an impossible year was drawn again, so its miles, dates and value fit the new year. All other sandbox cars kept their year, miles and value.

## Odd, left alone

| What | Why it stays |
| --- | --- |
| EV-2422: 2024 Mach-E, 56,317 miles, no in-service date | High, but possible. The missing date is the point of the car |
| EV-2425: 99,500 miles at 3.7 years | Labelled "Warranty near mileage limit" |
| EV-2403, EV-2411, EV-2419: 99% after 91% | Labelled "Conflicting reading" |
| TK-3103 in the inventory CSV: 2024 Mach-E in service on 20 January 2024 | Early, but after the order book opened |
| S1001: 2019 Bolt EV, 98,358 miles, $4,200 | Low. It is a starting value in synthetic data, and nothing quotes it |
| Sales CSV: 2023 Bolt EUV at $28,930 to $30,820 | High for a used one. The file only shows the format |
| Sandbox deals: a new 2026 Leaf at $43,994 | High. Not shown in the app |

Checked with no problem: EV-2501 to EV-2512 (Leaf 40 and 62 kWh, Bolt EV 60 and 65, EV6 77.4, Kona Electric), the export CSV, the inventory CSV, the agent and report examples, and the pictures on the landing page.

## Quoted figures

### 18 Dec: the three 2024 Mach-Es

EV-2402, EV-2410 and EV-2418 were in service on 18 April 2023, before Ford opened the 2024 order book in November 2023. They now start on 15 January 2024. Moving the year to 2023 instead gives 1.06 MWh, a bigger change.

| Figure, fresh demo | Before | After |
| --- | --- | --- |
| Second-life supply by 2036 | 1.16 MWh (0.99 to 1.34), 17.8 packs | **1.18 MWh (1.00 to 1.37), 18.1 packs** |
| The same, after the EV-2505 demo reading | 1.18 MWh (1.00 to 1.35), 18.1 packs | **1.20 MWh (1.02 to 1.38), 18.4 packs** |
| Battery capacity kept in use | 2 to 2.25 MWh | **2 to 2.26 MWh** (2,254.8 to 2,256.5 kWh) |
| Second-life supply by 2035 | 0.91 MWh (0.74 to 1.08) | 0.92 MWh (0.75 to 1.10) |
| Forecast health, EV-2402 / 2410 / 2418 | 95.0 / 94.3 / 93.6% | 95.6 / 94.9 / 94.2% |

Every date we tried, December 2023 to September 2024, turns 2.25 into 2.26, because the old value sat just under the rounding edge. Not changed: every offer, every route, 134 to 262 t, the other 35 cars and EV-2505.

### First pass, 17 Dec

Compared on a fresh database before and after: every circularity figure (134 to 262 t, 2 to 2.25 MWh, 1.16 MWh), every offer of the 38 cars, and the forecast check (85%, 1.9 points) are identical. This was before the three Mach-Es above. EV-2505 is $10,748 to $11,169 before the demo reading, then 81 to 87% and $10,727 to $11,006. No model, rule or network file was touched.

## Sources

- [Bolt EV and EUV ended with model year 2023](https://gmauthority.com/blog/2024/01/chevy-bolt-ev-and-bolt-euv-production-is-officially-over/), [EUV model years](https://en.wikipedia.org/wiki/Chevrolet_Bolt_EUV), [the Bolt returns as a 2027](https://news.gm.com/home.detail.html/Pages/news/us/en/2025/oct/1009-2027-Chevrolet-Bolt.html)
- [Ioniq 5 went on sale in the US as a 2022](https://www.cars.com/articles/2022-hyundai-ioniq-5-arrives-this-month-for-45k-this-spring-for-under-41k-445041)
- [EV6 first US model year 2022, 58 and 77.4 kWh](https://www.kbb.com/car-news/2022-kia-ev6-electric-car-lineup)
- [Mach-E 2021 packs: 68 and 88 kWh, 2022: 70 and 91](https://insideevs.com/news/537347/mustang-mach-e-range-battery), [2024: 72 and 91](https://insideevs.com/news/722612/2024-ford-mustang-mache-epa-range/), [2024 order book](https://fordauthority.com/2023/11/2024-ford-mustang-mach-e-order-banks-open-tomorrow/amp)
- Bolt EV 2019 and Leaf packs: the sources in `apps/api/app/circularity.py`

fueleconomy.gov was down for maintenance on the day of the audit, so these are maker pages and trade press.
