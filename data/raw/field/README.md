# Field datasets for Model L

Everything in this folder except this file is gitignored. Check what is here with:

    .venv-ml/bin/python -m scripts.ml.fetch_field_data

Licences and allowed uses are in `docs/data-licences.md`. Only datasets marked `train` may train the shipped model.

## bev-commercial-fleets (RWTH Aachen, CC BY 4.0): the labelled set

The repository serves the file behind a JavaScript bot check, so scripts cannot download it.

1. Open https://publications.rwth-aachen.de/record/979878/files/Electric_Vehicle_and_Battery_Data.zip in a browser (about 82 MB).
2. Extract it so the folder is `data/raw/field/bev-commercial-fleets/Electric_Vehicle_and_Battery_Data/` (Safari extracts it on its own). It holds `Readme.pdf` and the folders `capacity_test`, `charging_curves`, `field_test` and `trip_data`: 42 files, 199,275,120 bytes.
3. Run the check above. It compares every file's size and SHA-256 with `scripts/ml/field_manifest.json`, recorded from the team's download on 15 Dec 2026. The repository publishes no checksum of its own.

Cite: Rücker, Figgener, Schoeneberger and Sauer, "Battery Electric Vehicles in Commercial Fleets: Use profiles, battery aging, and open-access data", Journal of Energy Storage (2024), dataset DOI 10.18154/RWTH-2024-01907.

## Not downloaded

| ID | Why | Manual steps if it is ever cleared |
| --- | --- | --- |
| `tumftm-uds` | CC BY-NC 4.0, benchmark only. No SOH values or capacity tests. | `git clone https://github.com/tumftm/electric-vehicle-uds-dataset data/raw/field/tumftm-uds` |
| `evbattery` | Treated as CC BY-NC-SA, benchmark only. Labels come from charging data. | Follow the data link in https://arxiv.org/abs/2201.12358 and save under `data/raw/field/evbattery/`. |
| `ieee-300-vehicles` | Needs an IEEE DataPort subscription. Not cleared. | Sign in at the IEEE DataPort page, download, save under `data/raw/field/ieee-300-vehicles/`, then confirm the licence and update `docs/data-licences.md`. |
| `changan-natcomms` | Terms not verified. Not cleared. | Read the data availability statement at https://www.nature.com/articles/s41467-025-56485-7, record the licence, then download. |
| `osti-1876633` | No licence stated on the dataset page. Not cleared. | Ask the INL contact on https://www.osti.gov/biblio/1876633 for terms; record them before any download. |
