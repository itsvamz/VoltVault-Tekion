"""Car adverts from AutoScout24, as two people published them on Kaggle: 118,382 from seven
European countries (November 2025) and 251,079 from Germany (June 2023).

Every figure is what a seller asked, not what a buyer paid. The full tables go to the lake
(scripts/ml/lake.py) and only the used electric cars come here, as price examples. The uploaders
collected the adverts from AutoScout24 and state the licences; docs/data-licences.md says what
that leaves open. No VIN, address, seller name or free text leaves the stored original.
"""

import csv
import io
import re
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

from scripts.ml import storage

DATASETS = ["autoscout24-2025-11", "germany-used-cars-2023"]
ROOT = Path(__file__).resolve().parents[3]
FOLDER = ROOT / "data/raw/listings"
DOWNLOAD = "https://www.kaggle.com/api/v1/datasets/download/"
NEARLY_NEW_KM = 1000  # dealers register new cars to themselves: below this it is not a used car
SAME = "the same car is advertised twice"
RENTED = "the battery is rented, so it is not in the price"
NEW = f"under {NEARLY_NEW_KM:,} km, or no mileage"

KWH = re.compile(r"(?<![\d.,])(\d{2,3}(?:[.,]\d{1,2})?)\s*kwh(?!\s*/)", re.I)
RENT = re.compile(r"ohne\s+(?:hv-?)?bat|zzgl\.?[^|]{0,14}(?:miet|bat)|miet-?\s?bat|bat\w*\.?-?\s?miete|batteriem\.|location\s+(?:de\s+)?(?:la\s+)?batt|accu\s?huur|huur\s?accu|noleggio\s+batt", re.I)
BOUGHT = re.compile(r"mit\s+bat|inkl\.?\s+(?:kauf)?bat|kauf-?\s?bat|batterie\s+(?:gekauft|inkl)|koop\s?accu|incl\.?\s+accu", re.I)
HEALTH = re.compile(r"(?:\bSoH\b|state\s+of\s+health|batteriezertifikat)[^\d<>&≥]{0,24}(\d{2,3}(?:[.,]\d{1,2})?)\s*%", re.I)
PRIVATE = [re.compile(p) for p in (r"[\w.+-]+@[\w-]+\.[\w.]+", r"(?:https?://|www\.)\S+", r"(?:\+|\b00?)\d[\d\s/().-]{7,}\d",
                                   r"\b(?=[A-HJ-NPR-Z0-9]*\d)(?=[A-HJ-NPR-Z0-9]*[A-Z])[A-HJ-NPR-Z0-9]{17}\b")]


def number(text):
    try:
        return float(str(text).strip())
    except ValueError:
        return None


def between(value, low, high):
    """A figure no real car has was typed wrongly: kept as not stated."""
    return value if value is not None and low <= value <= high else None


def decimal(match):
    return float(match[1].replace(",", ".")) if match else None


def pack(title):
    """The battery size in the advert's title, if it states exactly one."""
    found = {float(x.replace(",", ".")) for x in KWH.findall(title or "")}
    return between(found.pop(), 14, 220) if len(found) == 1 else None


def rented(text):
    return bool(RENT.search(text or "")) and not BOUGHT.search(text or "")


def clean(text):
    for p in PRIVATE:
        text = p.sub("[removed]", text)
    return text


class Adverts:
    """One published file: where it comes from, and how its rows read."""

    def __init__(self, source, path, member, digest, rows, seen_on, drop, text, read):
        self.SOURCE = source
        self.path, self.member, self.digest = path, member, digest
        self.published, self.seen_on = rows, seen_on
        self.drop, self.text, self.read = set(drop), set(text), read

    @property
    def id(self):
        return self.SOURCE["id"]

    def originals(self):
        target = FOLDER / f"{self.id}.zip"
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".part")
            urllib.request.urlretrieve(DOWNLOAD + self.path, part)  # noqa: S310 - a fixed https address
            part.replace(target)
        if storage.sha256(target) != self.digest:
            raise SystemExit(f"{target.name} is not the file this code was written for")
        return [(target, target.name, self.SOURCE["url"])]

    def size(self, path):
        with zipfile.ZipFile(path) as z:
            return z.getinfo(self.member).file_size

    def adverts(self, path):
        """Every row as published, one at a time: the larger file is 549 MB."""
        with zipfile.ZipFile(path) as z, z.open(self.member) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8", newline=""))

    def lake_rows(self, path):
        """Every row for the lake: text as published, without the columns that point to a person."""
        for r in self.adverts(path):
            yield {k or "row": (clean(v) if k in self.text else v) or None for k, v in r.items() if k not in self.drop}

    def rows(self, path):
        """Used electric cars. A car that cannot be used is returned with a reason, not left out."""
        out, skipped, first = [], [], {}
        for i, r in enumerate(self.adverts(path)):
            found = self.read(r)
            if found is None:
                continue
            row, twin, words = found
            ref = row.pop("ref")
            seen = next((first[t] for t in twin if t in first), None)
            for t in twin:
                first.setdefault(t, seen or ref)
            km = row["odometer_km"]
            reason = SAME if seen else RENTED if rented(words) else NEW if km is None or km < NEARLY_NEW_KM else None
            if reason:
                skipped.append((ref, reason))
                continue
            month = row.pop("registered")
            out.append({
                "source": self.id, "source_ref": ref, "source_row": i, "car_key": f"{self.id}:{ref}", "synthetic": False,
                "observed_on": self.seen_on, "currency": "EUR", "price_type": "asking", **row,
                "year": month.year if month else None,
                "extra": {"registered": month.isoformat()[:7]} if month else {},
            })
        return "price_example", out, skipped


def autoscout(r):
    if r["fuel_category"] != "Electric" or r["is_used"] != "True":
        return None
    title = r["model_version"]
    # Text of the advert is searched here and goes no further.
    health = between(decimal(HEALTH.search(f"{title} {r['description']}")), 50, 100)
    day = date.fromisoformat(r["registration_date"]) if r["registration_date"] else None
    row = {
        "ref": r["id"], "country": r["country_code"] or None, "price": number(r["price"]), "make": r["make"], "model": r["model"],
        "registered": day, "odometer_km": number(r["mileage_km_raw"]), "power_kw": between(number(r["power_kw"]), 10, 1500),
        "range_km": between(number(r["electric_range_km"]), 50, 1000), "pack_kwh": pack(title),
        # The seller's word. Nothing says which tool or test it came from.
        "health": health, "health_method": "unknown" if health else None,
    }
    same = tuple(r[k] for k in ("make", "model", "model_version", "price", "mileage_km_raw", "registration_date"))
    return row, [x for x in (r["vin"], same) if x], f"{title} {r['description']}"


BRANDS = {"alfa-romeo": "Alfa Romeo", "aston-martin": "Aston Martin", "land-rover": "Land Rover", "mercedes-benz": "Mercedes-Benz", "ssangyong": "SsangYong", "smart": "smart"}


def germany(r):
    if r["fuel_type"] != "Electric":
        return None
    title, name, slug = r["offer_description"], r["model"], r["brand"]
    make = BRANDS.get(slug) or name[:len(slug)]
    month = re.fullmatch(r"(\d{2})/(\d{4})", r["registration_date"] or "")
    km = re.match(r"(\d+) km Reichweite", r["fuel_consumption_g_km"] or "")
    row = {
        "ref": r[""], "country": "DE", "price": number(r["price_in_euro"]), "make": make, "model": name[len(slug):].strip(),
        "registered": date(int(month[2]), int(month[1]), 1) if month else None, "odometer_km": number(r["mileage_in_km"]),
        "power_kw": between(number(r["power_kw"]), 10, 1500), "range_km": between(decimal(km), 50, 1000), "pack_kwh": pack(title),
        "health": None, "health_method": None,
    }
    same = (name, title, r["price_in_euro"], r["mileage_in_km"], r["registration_date"])
    return row, [same], title


autoscout24 = Adverts(
    {"id": DATASETS[0], "name": "AutoScout24 Car Listings Dataset, snapshot of 8 Nov 2025",
     "url": "https://www.kaggle.com/datasets/clkmuhammed/autoscout24-car-listings-dataset",
     "licence": "MIT (stated by the uploader)", "allowed_use": "train", "attribution": "Muhammed Çelik (2025), doi.org/10.34740/KAGGLE/DS/8683897"},
    path="clkmuhammed/autoscout24-car-listings-dataset", member="autoscout24_dataset_20251108.csv",
    digest="c858e0330efe9c60f5871c3b5bb43b1c3cf86f7d14b9aae2b25cf0214dfb2a0a", rows=118382, seen_on=date(2025, 11, 8),
    drop=("vin", "description", "street", "zip", "city", "latitude", "longitude", "seller_company_name", "german_hsn_tsn"),
    text=("model_version", "warranty"), read=autoscout)
germany2023 = Adverts(
    {"id": DATASETS[1], "name": "Germany Used Cars Dataset 2023",
     "url": "https://www.kaggle.com/datasets/wspirat/germany-used-cars-dataset-2023",
     "licence": "CC0 (stated by the uploader)", "allowed_use": "train", "attribution": "Kaggle user wspirat (2023)"},
    path="wspirat/germany-used-cars-dataset-2023", member="data.csv",
    digest="f1f7c6bfc5d3f94787642a30596ff15fd7167db1e5f687fc0a976d65bf541c94", rows=251079, seen_on=date(2023, 6, 24),
    drop=(), text=("offer_description",), read=germany)
ALL = {"autoscout24": autoscout24, "germany2023": germany2023}
