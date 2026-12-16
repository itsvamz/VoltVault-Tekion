# Data licences

Every dataset named in `docs/TECH_PLAN.md`, checked at its source on 14 Dec 2026 (TECH_PLAN rule 3). `bev-commercial-fleets` was re-checked on 15 Dec 2026, then downloaded by hand (the repository blocks scripts) and recorded file by file in `scripts/ml/field_manifest.json`.

**Allowed use** has four values:
- `train`: may train a shipped model.
- `benchmark-only`: research and comparison only. It never trains a shipped model (non-commercial licence).
- `not-cleared`: the terms could not be confirmed at the source. It may not be used until someone checks it by hand and changes this row.
- `agreement`: covered by a signed dealer data agreement, which does not exist yet.

A training script lists the IDs it reads in a `DATASETS` constant. `apps/api/tests/test_data_licences.py` fails if a script reads a dataset that is missing from this table or is not `train`.

| ID | Dataset | URL | Licence (as stated at source) | Allowed use | Independent capacity labels |
| --- | --- | --- | --- | --- | --- |
| `zenodo-22643868` | Used-EV state-of-health tests, Czechia, Slovakia and Poland (Zuvala, Bucsuhazy, Kadula & Dedek, 2026). One file, `Data SO BEV,PHEV.xlsx` | https://doi.org/10.5281/zenodo.22643868 | Creative Commons Attribution 4.0 International (CC BY 4.0) | `train` | Yes. An Aviloo diagnostic test, independent of the car's BMS. It is not a lab teardown, so its own error is a floor on provable accuracy. The record does not say whether it was Aviloo's full-discharge (PREMIUM) or three-minute (FLASH) test (checked 17 Dec 2026). |
| `tekion-service-tests` | Tekion service capacity tests (US, VIN-linked) | https://tekion.com/products/apc | Dealer data agreement (not signed yet) | `agreement` | Only for an independent or measured capacity test. A tool that repeats the car's BMS value is not a label. |
| `tekion-trade-ins` | Tekion trade-in and deal records (ACV, wholesale, retail, reconditioning) | https://tekion.com/products/apc | Dealer data agreement (not signed yet) | `agreement` | Not applicable (price labels) |
| `bev-commercial-fleets` | Dataset to "Battery Electric Vehicles in Commercial Fleets: Use profiles, battery aging, and open-access data" (Rücker, Figgener, Schoeneberger & Sauer, RWTH Aachen, 2024), record RWTH-2024-01907, DOI 10.18154/RWTH-2024-01907. One file, `Electric_Vehicle_and_Battery_Data.zip`. 9 vehicles in a care-service fleet, field test 2014 to 2016 | https://publications.rwth-aachen.de/record/979878/ | Creative Commons Attribution CC BY 4.0. Open access. Checked 15 Dec 2026 in the repository's OAI-PMH record (marcxml and oai_dc); the HTML page shows a bot check to scripts. | `train` | Yes. Periodic capacity tests on a chassis dynamometer, independent of the car's BMS. The record reports 3.1% to 13% capacity fade over three years. |
| `autoscout24-2025-11` | AutoScout24 Car Listings Dataset: 118,382 car adverts from seven European countries, file of 8 Nov 2025 (Muhammed Çelik) | https://www.kaggle.com/datasets/clkmuhammed/autoscout24-car-listings-dataset | MIT, as stated by the uploader. Checked 17 Dec 2026. The uploader collected public adverts from AutoScout24, so AutoScout24's own terms are an open point (below). | `train` | Not applicable (asking prices). A few sellers state a battery health with no source; it is stored as "unknown" and is never a label. |
| `germany-used-cars-2023` | Germany Used Cars Dataset 2023: 251,079 car adverts from AutoScout24 Germany, file of 24 Jun 2023 (Kaggle user wspirat) | https://www.kaggle.com/datasets/wspirat/germany-used-cars-dataset-2023 | CC0, as stated by the uploader. Checked 17 Dec 2026. Same open point. | `train` | Not applicable (asking prices) |
| `ev-specs-2025` | Electric Vehicle Specifications Dataset 2025: 478 cars (Urvish Ahir) | https://www.kaggle.com/datasets/urvishahir/electric-vehicle-specifications-dataset-2025 | CC BY 4.0, as stated by the uploader. Checked 17 Dec 2026. Collected from ev-database.org, whose own terms were not checked. | `benchmark-only` | No. Pack size and range of new cars, used in one comparison. |
| `tumftm-uds` | TUMFTM electric-vehicle UDS dataset, 7 cars (VW ID.3, CUPRA Born), 72,000+ km | https://github.com/tumftm/electric-vehicle-uds-dataset | CC BY-NC 4.0 ("Creative Commons Attribution - NonCommercial 4.0 International") | `benchmark-only` | No. UDS logs (charge level, voltage, temperature); no SOH values and no capacity tests. |
| `ieee-300-vehicles` | Real-world battery dataset, 300 mass-produced vehicles, 104,621 charge cycles (DOI 10.21227/jyrv-2179) | https://ieee-dataport.org/documents/real-world-battery-dataset-comprising-operational-data-battery-packs-300-mass-produced | Creative Commons Attribution (links to CC BY 4.0). Download needs an IEEE DataPort subscription. | `not-cleared` | No lab reference tests are described. SOH per cycle; its source is not stated on the page. Ageing-rate spread only. |
| `changan-natcomms` | Changan production-EV field data (Nature Communications, 2025) | https://www.nature.com/articles/s41467-025-56485-7 | Not verified: the publisher page redirects automated access to a login | `not-cleared` | Unknown until the data statement is read |
| `evbattery` | EVBattery: charging records from hundreds of EVs, three makers | https://arxiv.org/abs/2201.12358 | Treated as CC BY-NC-SA, research only (TECH_PLAN). The arXiv paper itself is CC BY-NC-ND 4.0, and no dataset licence was shown on the paper page. | `benchmark-only` | No lab tests described. Health and capacity labels appear to come from charging data. |
| `osti-1876633` | INL/DOE High-Mileage Courier Fleet Vehicle Laboratory Battery Pack Testing (DOI 10.15483/1876633) | https://www.osti.gov/biblio/1876633 | Not stated on the dataset page (only the DOE website policies link) | `not-cleared` | Yes. Packs removed and lab tested (static capacity and HPPC, by Intertek) at the start and end of fleet use, some at intervals: two or more test rounds for 21 year/make/model vehicles. |
| `batterylife` | BatteryLife benchmark (990 lab batteries from 16 source datasets) | https://github.com/Ruifeng-Tan/BatteryLife | Code MIT. Dataset licence not stated on the repo page; each source dataset keeps its own terms. | `not-cleared` | Lab cell cycling, not road vehicles. Research track only (TECH_PLAN Model L). |
| `pbt` | PBT battery foundation model | https://github.com/Ruifeng-Tan/PBT | Code Apache-2.0. Uses BatteryLife data (terms above). | `not-cleared` | Lab cells. Research track only. |
| `batteryml` | Microsoft BatteryML baselines | https://github.com/microsoft/BatteryML | MIT (repository archived) | `benchmark-only` | Code for baselines, not a dataset |

## Reference figures used by the app

These are published figures, not training data. They appear in the app with their source.

| ID | Source | Used for |
| --- | --- | --- |
| `geotab-2026` | Geotab EV battery health study (2026) | Fallback ageing rate when mileage is unknown or the pack was replaced |
| `bnef-2025` | BloombergNEF battery price survey (2025), $108/kWh | Lower bound for pack cost per kWh |
| `ivl-2019` | IVL battery production footprint (2019) | Manufacturing emissions kept in use |
| `nrel-second-use` | NREL battery second-use analysis | Second-life window |

## Open checks (Needs the team)

- `changan-natcomms`: open the article in a browser and record the data availability statement and data licence.
- `bev-commercial-fleets`: cleared to train on 15 Dec 2026 (CC BY 4.0). Cite the RWTH record and keep the attribution in any model card that uses it.
- `osti-1876633`: confirm the terms of use with OSTI or INL before any use. It is the largest public set of repeat lab capacity tests on road EVs found so far, so it matters for Model L (Turn 7).
- `evbattery`: find the dataset's own licence. It stays benchmark-only either way.
- `autoscout24-2025-11`, `germany-used-cars-2023`: the licences are the uploaders' word, and both collected the adverts from AutoScout24. Ask someone with legal knowledge before any commercial use. No model trained on them is in the app today.
- `batterylife`, `pbt`: research track only; check each source dataset's terms before any use.
