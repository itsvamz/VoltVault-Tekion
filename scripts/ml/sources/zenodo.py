"""Zenodo record 22643868: 3,171 used cars (2,742 BEV, 429 PHEV) with an Aviloo battery test.

The workbook is read with the standard library. It has no make, model, chemistry, country or
vehicle id, so each row is one car (docs/ml/zenodo-columns.md). 999999 means "no value".
"""

import hashlib
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta
from pathlib import Path

DATASETS = ["zenodo-22643868"]
ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "data/raw/Data SO BEV,PHEV.xlsx"
URL = "https://zenodo.org/records/22643868/files/Data%20SO%20BEV%2CPHEV.xlsx?download=1"
MD5 = "31c2d8917e5fe14436cfb930bce6d521"  # published in the Zenodo record
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
MISSING = 999999.0
SOURCE = {
    "id": DATASETS[0],
    "name": "State of Health of used EVs in Czechia, Slovakia and Poland",
    "url": "https://doi.org/10.5281/zenodo.22643868",
    "licence": "CC BY 4.0",
    "allowed_use": "train",
    "attribution": "Zuvala, Bucsuhazy, Kadula & Dedek (2026)",
}
BEV_BANDS = {"do 39 kWh": "<40 kWh", "40 - 59 kWh": "40-59 kWh", "60 - 79 kWh": "60-79 kWh", "80 kWh a více": "80+ kWh"}
PHEV_BANDS = {"do 9 kWh": "<10 kWh", "10 - 19 kWh": "10-19 kWh", "20 a více kWh": "20+ kWh"}


def original(path=RAW):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        urllib.request.urlretrieve(URL, part)
        part.replace(path)
    digest = hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()  # Zenodo publishes MD5
    if digest != MD5:
        raise SystemExit(f"{path.name} is not the published file: MD5 {digest}, expected {MD5}")
    return path, path.name, URL


def originals():
    return [original()]


def read_rows(path=RAW):
    """(column names, one dict per row), every value as text."""
    with zipfile.ZipFile(path) as z:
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

    found = sheet.find("m:sheetData", NS).findall("m:row", NS)
    header = {col(c.get("r")): value(c) for c in found[0].findall("m:c", NS)}
    out = []
    for r in found[1:]:
        cells = {col(c.get("r")): value(c) for c in r.findall("m:c", NS)}
        out.append({name: cells.get(k) for k, name in header.items()})
    return list(header.values()), out


def excel_date(serial):
    return date(1899, 12, 30) + timedelta(days=int(float(serial)))


def number(text):
    if text in (None, "", "#NULL!") or float(text) == MISSING:
        return None
    return float(text)


def convert(i, r):
    kind = r["typ_pohonu"]
    days = int(float(r["stáří_vozidla_k_datu_testu_ve_dnech"]))
    km = number(r["odo_km"])
    if km == 0 and days > 30:
        km = None  # a car months old with 0 km: the reading was not taken
    return {
        "source": SOURCE["id"],
        "source_ref": f"row-{i + 1}",
        "source_row": i,
        "car_key": f"{SOURCE['id']}:{i + 1}",
        "country": None,  # the file does not say which of the three countries
        "synthetic": False,
        "test_date": excel_date(r["date_of_test"]),
        "age_years": days / 365.25,
        "odometer_km": km,
        "powertrain": kind,
        "pack_band": BEV_BANDS[r["baterka_BEV"]] if kind == "BEV" else PHEV_BANDS[r["baterka_PHEV"]],
        "registration_year": int(r["rok_registrace"]),
        "measured_health": number(r["Aviloo_SoH"]),
        "measured_method": "independent_test",
        "health_basis": "rated_capacity",
        "bms_health": number(r["BMS_SoH"]),
        "extra": {"age_days": days},
    }


def rows(path=RAW):
    return "health_test", [convert(i, r) for i, r in enumerate(read_rows(path)[1])]
