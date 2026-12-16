# Zenodo record 22643868: original columns

Checked on 14 Dec 2026, and again on 17 Dec 2026 by the loader that replaced that script (`scripts/ml/sources/zenodo.py`).

- **File:** `Data SO BEV,PHEV.xlsx`, 270,860 bytes. MD5 `31c2d8917e5fe14436cfb930bce6d521`, which matches the checksum Zenodo publishes. SHA-256 `31d6797ecd928692e8ddcb025b8600db7a2cd930abf0afddcd0ecb5604ec16cc`.
- **Location:** `data/raw/` (gitignored). The script downloads it again if it is missing.
- **Size:** one sheet (`List1`), 3,171 rows: 2,742 battery-electric (BEV) and 429 plug-in hybrid (PHEV).
- **Licence:** CC BY 4.0 (see `docs/data-licences.md`).

| Column (as in the file) | Our reading of the Czech header | Example |
| --- | --- | --- |
| `date_of_test` | Test date (Excel serial day) | 45874 = 5 Aug 2025 |
| `odo_km` | Odometer, km | 3740 |
| `rok_registrace` | Registration year | 2025 |
| `nájezd_kat` | Mileage category code | 1 |
| `datum_registrace` | Registration date (Excel serial day) | 45838 |
| `Aviloo_SoH` | Aviloo battery test result, % (the label) | 100.7 |
| `BMS_SoH` | Car's own BMS state of health, % | 102 |
| `typ_pohonu` | Powertrain: BEV or PHEV | BEV |
| `stáří_vozidla_k_datu_testu_ve_dnech` | Vehicle age at the test, days | 123 |
| `najezd_kat2` | Mileage category (under 40k, 40k to 100k, 100k+ km) | do 40 tisíc km |
| `diff_AVILOO_BMS` | Aviloo minus BMS | -1.3 |
| `stari_kategorie` | Age category | do 3 let |
| `SoH_Aviloo_minus_SoH_BMS` | Aviloo minus BMS (same values as the previous difference column) | -1.3 |
| `baterka_BEV` | BEV pack size band | 40 - 59 kWh |
| `baterka_PHEV` | PHEV pack size band (999999 = not a PHEV) | 10 - 19 kWh |

## Result

- **One PHEV row has missing values.** Row 2,744 has `999999` as its BMS reading and 0 km at 650 days old. The loader stores both as missing. No BEV row is affected.
- **No make, model, trim, chemistry or climate column.** The pack-size band is the only vehicle attribute. Chemistry cannot be derived without make and model, so no chemistry lookup table is built.
- **The processed copy is complete.** `apps/api/app/data/used_ev_soh_cz_sk_pl.csv` holds exactly the 2,742 BEV rows (test date, age in days, Aviloo and BMS values match row for row), so it was unchanged. On 17 Dec 2026 that copy left the repo: the same 2,742 rows, in the same order, are dataset `health-bev-6c39779101dc`.
- **The Model H challengers (Turn 9) train on the available features:** age, odometer, pack-size band, registration year and the BMS reading. Make, model and chemistry features wait for Tekion VIN-linked service tests.
- **Not used yet:** the 429 PHEV rows and the registration year. PHEV packs are a different product, so they stay out of the BEV model unless a challenger tests them under rule 9.
