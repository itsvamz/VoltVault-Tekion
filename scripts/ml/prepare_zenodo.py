"""Fetch and check the original Zenodo file behind the health model (build order task 2).

    .venv/bin/python -m scripts.ml.prepare_zenodo

1. Downloads `Data SO BEV,PHEV.xlsx` from Zenodo record 22643868 into data/raw/ (gitignored)
   if it is not there, and checks it against the MD5 checksum Zenodo publishes.
2. Reads the sheet with the standard library (no openpyxl) and prints every column with
   its distinct-value count and examples.
3. Checks that the processed copy, apps/api/app/data/used_ev_soh_cz_sk_pl.csv, matches the
   battery-electric rows of the original.

Result on 14 Dec 2026: the original has no make, model or chemistry column, so the
processed copy is unchanged and the Model H challengers train on the available features
until Tekion VIN-linked tests arrive. See docs/ml/zenodo-columns.md.
"""

import csv
import hashlib
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta
from pathlib import Path

DATASETS = ["zenodo-22643868"]
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/Data SO BEV,PHEV.xlsx"
URL = "https://zenodo.org/records/22643868/files/Data%20SO%20BEV%2CPHEV.xlsx?download=1"
MD5 = "31c2d8917e5fe14436cfb930bce6d521"  # published in the Zenodo record
PROCESSED = ROOT / "apps/api/app/data/used_ev_soh_cz_sk_pl.csv"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
WANTED = ("make", "model", "brand", "manufacturer", "chemistry", "znacka", "značka", "model_vozu")


def fetch():
    if not RAW.exists():
        RAW.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(URL, RAW)
    digest = hashlib.md5(RAW.read_bytes(), usedforsecurity=False).hexdigest()  # integrity check against Zenodo's published MD5
    if digest != MD5:
        raise SystemExit(f"Checksum mismatch: {digest} != {MD5}")
    return digest


def read_rows(path=RAW):
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))

    def value(c):
        v = c.find("m:v", NS)
        if v is None:
            t = c.find("m:is/m:t", NS)
            return t.text if t is not None else None
        return shared[int(v.text)] if c.get("t") == "s" else v.text

    def col(ref):
        return "".join(ch for ch in ref if ch.isalpha())

    rows = sheet.find("m:sheetData", NS).findall("m:row", NS)
    header = {col(c.get("r")): value(c) for c in rows[0].findall("m:c", NS)}
    out = []
    for r in rows[1:]:
        cells = {col(c.get("r")): value(c) for c in r.findall("m:c", NS)}
        out.append({name: cells.get(k) for k, name in header.items()})
    return list(header.values()), out


def excel_date(serial):
    return date(1899, 12, 30) + timedelta(days=int(float(serial)))


def check_processed(rows):
    """The processed CSV is the BEV rows: test date, age in days, km, Aviloo, BMS, band."""
    bev = [r for r in rows if r["typ_pohonu"] == "BEV"]
    want = sorted(
        (str(excel_date(r["date_of_test"])), int(float(r["stáří_vozidla_k_datu_testu_ve_dnech"])),
         round(float(r["Aviloo_SoH"]), 1), round(float(r["BMS_SoH"]), 1))
        for r in bev
    )
    with PROCESSED.open(newline="") as fh:
        have = sorted(
            (r["test_date"], int(r["age_days"]), round(float(r["independent_soh"]), 1), round(float(r["bms_soh"]), 1))
            for r in csv.DictReader(fh)
        )
    return len(bev), len(have), want == have


def main():
    digest = fetch()
    columns, rows = read_rows()
    print(f"{RAW.name}: md5 {digest} (matches Zenodo), {len(rows)} rows, {len(columns)} columns")
    for c in columns:
        values = [r[c] for r in rows if r[c] not in (None, "")]
        examples = list(dict.fromkeys(values))[:4]
        print(f"  {c}: {len(set(values))} distinct, e.g. {examples}")
    found = [c for c in columns if any(w in c.lower() for w in WANTED)]
    print("make / model / chemistry columns:", found or "none")
    bev, processed, same = check_processed(rows)
    print(f"BEV rows {bev}; processed CSV rows {processed}; same cars: {same}")


if __name__ == "__main__":
    main()
