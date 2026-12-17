# Battery Network: the standard schema

Every lane maps into this. The code is `apps/api/app/network/contracts.py` (Pydantic), `apps/api/migrations/004_battery_network.sql` (tables) and `apps/api/app/network/contract.sql` (the checks, run by DuckDB).

## Records

| Record | Fields |
| --- | --- |
| `repair_order` | dealer_id, ro_id, vin, open_date, close_date, odometer, odometer_unit, op_codes, has_battery_check, source |
| `vehicle` | vin, make, model, model_year, pack_kwh, first_seen, in_service |
| `battery_reading` | vin, dealer_id, measured_at, health_pct, source (`lab_test`, `scan_tool`, `dashboard`), method, tool, evidence_grade, raw_event_id |
| `ledger_entry` | vin_hash, measured_at, health_pct, source, evidence_grade, contributing_dealer_hash, consent_version, synthetic. **No customer fields, no prices, no VIN, no dealer name** |
| `ingest_run` | run_id, file_sha256, rows_in, rows_clean, duplicates, unit_fixes, quarantined (by reason), cars_scored, started_at, finished_at, status |

`in_service` is an addition: a car's age needs it. Without it, age starts on 1 July of the model year, as the forecast does.

Evidence grade: `lab_test` A, `scan_tool` B, `dashboard` C.

## The export file (adapter `tekion_export_v1`)

One row per repair order, with at most one battery reading. CSV (also `.csv.gz`) or Parquet. Column names are ours, shaped like the APC contract, until Tekion gives the real ones. Then only the adapter (`apps/api/app/adapters/tekion_bulk.py`) changes.

| Column | Maps to | Required column |
| --- | --- | --- |
| `dealerId` | dealer_id | yes |
| `repairOrderId` | ro_id | yes |
| `vin` | vin | yes |
| `openDate`, `closeDate` | open_date, close_date (`YYYY-MM-DD`) | yes |
| `odometer`, `odometerUnit` (`MI`, `KM`, blank) | odometer in miles | yes |
| `opCodes` | op_codes, `;` between codes | yes |
| `fuelType` (`ELECTRIC`, `GASOLINE`, `HYBRID`) | only `ELECTRIC` is kept | yes |
| `make`, `model`, `modelYear`, `packKwh`, `inServiceDate` | vehicle | yes |
| `batteryTestAt` (`YYYY-MM-DDTHH:MM`) | measured_at | yes |
| `batteryTestType` (`LAB`, `SCAN_TOOL`, `DASHBOARD`) | source | yes |
| `batteryTestTool`, `batteryTestLabel` | tool, method; the label is the name of the field on the tool, such as `SOH` or `SOC` | yes |
| `batteryHealthPct` | health_pct | yes |
| `customerName`, `customerPhone` | **dropped on read, never stored** | no |

A required column that is missing or renamed stops the file with `schema_drift` and a list of the unknown columns and the likely match. It is never mapped by guess.

## Checks, in order

Each row keeps the first reason it fails. All rejected rows go to the bucket as Parquet; the database keeps counts and up to 20 examples per reason.

| Reason code | Rule |
| --- | --- |
| `missing_field` | dealer, repair order, VIN or close date is blank |
| `wrong_dealer` | the row belongs to a dealer this upload may not write |
| `bad_vin` | not 17 characters, or has I, O or Q |
| `bad_type` | a date or number cannot be read, or the test type is unknown |
| `future_date` | a date after today |
| `date_order` | closed before it was opened |
| `odometer_range` | negative, or above 1,000,000 |
| `charge_not_health` | the label says charge, or the same car's values rise more than 5 points within one day, as they do while charging |
| `health_range` | health outside 40 to 105 |
| `odometer_drop` | mileage goes down for the VIN, after unit fixes |
| `health_jump` | health rises by more than the two sources' noise allows |
| `untrusted_dealer` | at least half of a dealer's rows (20 or more) failed, so the rest are held too |

Counted, not errors: `not_ev` rows are dropped before any check, because a service history is mostly petrol cars. `duplicate_ro` (dealer, repair order) and `duplicate_reading` (VIN, time, source) keep the first copy. `unit_fix` is an odometer sent in km as miles and corrected. `reordered` is a row that arrived after a later one for the same car.

Noise allowance for a rise: 3 × √(a² + b²), where a and b are the noise of the two sources: dashboard 2.6 (learned on Zenodo, `health_model.json`), scan tool 1.0 and lab test 0.5 (assumed: half of the app's `ALLOWANCE` for a diagnostic tool is 1.0; the lab test is set by hand).

## Synthetic network files

Written by `scripts/synth/tekion_network.py` to `data/synthetic/` (gitignored).

| File | Contents |
| --- | --- |
| `network_<size>.csv.gz`, `.parquet` | the export, columns above |
| `network_<size>.manifest.csv` | `row_number,fault,detail`; row 1 is the first data row |
| `network_<size>.truth.csv` | `vin,cohort,true_rate,...` and true health at each reading. The pipeline never reads it |
| `network_<size>.drift.csv` | a small file with renamed columns |

Dealer ids start with `synth-`. VINs start with `SYN`. Makes and models are fictional. A run whose dealers all start with `synth-` is marked synthetic.

Faults: `duplicate`, `out_of_order`, `km_as_miles`, `charge_as_health`, `missing_vin`, `junk_dealer`. A row has at most one, and only `ELECTRIC` rows get one.
