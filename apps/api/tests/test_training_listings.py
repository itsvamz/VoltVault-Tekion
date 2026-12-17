"""Car adverts (data plan step 10): what is kept, what is refused, and what never leaves the file."""

import csv
import io
import math
import random
import zipfile
from datetime import date

import pytest
from sqlalchemy import text

from scripts.ml import car_value as V
from scripts.ml import datasets, db, pipeline
from scripts.ml import evaluate_pack_value as P
from scripts.ml import train_car_value as T
from scripts.ml.sources import listings as L

VIN = "WVWZZZE1ZMP000001"  # made up, in the shape of a real one
AUTOSCOUT = {  # a made-up advert in the file's format
    "id": "a1", "description": "Call +49 170 1234567", "price": "30000.0", "vin": VIN, "make": "Volkswagen", "model": "ID.3", "model_version": "Pro 58 kWh",
    "mileage_km_raw": "25000.0", "registration_date": "2021-05-01", "power_kw": "150.0", "fuel_category": "Electric", "electric_range_km": "420.0",
    "is_used": "True", "country_code": "DE", "street": "Hauptstr. 1", "zip": "10115", "city": "Berlin", "latitude": "1", "longitude": "1",
    "seller_company_name": "Autohaus", "german_hsn_tsn": "x", "warranty": "12",
}
GERMANY = {
    "": "7", "brand": "renault", "model": "Renault ZOE", "registration_date": "03/2020", "price_in_euro": "15000", "power_kw": "80", "fuel_type": "Electric",
    "fuel_consumption_g_km": "386 km Reichweite", "mileage_in_km": "30000.0", "offer_description": "R110 ZE50 52 kWh (mit Batterie)",
}


def packed(tmp_path, adapter, rows):
    body = io.StringIO(newline="")
    w = csv.DictWriter(body, list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    path = tmp_path / f"{adapter.id}.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo(adapter.member), body.getvalue())  # a fixed date: same rows, same file
    return path


def test_a_used_electric_car_becomes_a_price_example(tmp_path):
    _, rows, skipped = L.autoscout24.rows(packed(tmp_path, L.autoscout24, [AUTOSCOUT]))
    good, bad = pipeline.validate("price_example", rows)
    assert not bad and not skipped
    r = good[0]
    assert (r.price_type, r.currency, r.observed_on) == ("asking", "EUR", date(2025, 11, 8))
    assert (r.make, r.model, r.year, r.odometer_km, r.pack_kwh, r.range_km, r.extra) == ("Volkswagen", "ID.3", 2021, 25000, 58, 420, {"registered": "2021-05"})
    assert r.health is None


def test_nothing_that_points_to_a_person_leaves_the_file(tmp_path):
    advert = dict(AUTOSCOUT, model_version="Pro 58 kWh 0170 1234567 a@b.de", vin=VIN)
    path = packed(tmp_path, L.autoscout24, [advert])
    table, rows, skipped = L.autoscout24.rows(path)
    lake = list(L.autoscout24.lake_rows(path))
    for out in (str(rows), str(skipped), str(lake)):
        for private in (VIN, "1234567", "a@b.de", "Hauptstr", "Autohaus", "Berlin", "10115"):
            assert private not in out
    assert lake[0]["model_version"] == "Pro 58 kWh [removed] [removed]" and "vin" not in lake[0] and "description" not in lake[0]


def test_other_cars_are_not_taken_and_unusable_ones_get_a_reason(tmp_path):
    adverts = [
        AUTOSCOUT,
        dict(AUTOSCOUT, id="petrol", fuel_category="Gasoline"), dict(AUTOSCOUT, id="new", is_used="False"),
        dict(AUTOSCOUT, id="same-vin", price="29000.0"),
        dict(AUTOSCOUT, id="same-advert", vin=""),
        dict(AUTOSCOUT, id="nearly-new", vin="", model="ID.4", mileage_km_raw="10.0"),
        dict(AUTOSCOUT, id="no-model", vin="", model="", price="1.0"),
    ]
    _, rows, skipped = L.autoscout24.rows(packed(tmp_path, L.autoscout24, adverts))
    good, bad = pipeline.validate("price_example", rows)
    assert [g.source_ref for g in good] == ["a1"]
    assert dict(skipped) == {"same-vin": L.SAME, "same-advert": L.SAME, "nearly-new": L.NEW}
    assert bad == [("no-model", "model: string_too_short")]


def test_a_rented_battery_is_not_in_the_price(tmp_path):
    adverts = [GERMANY, dict(GERMANY, **{"": "8", "offer_description": "(ohne Batterie) Z.E. 50 LIFE"}),
               dict(GERMANY, **{"": "9", "offer_description": "Zoe ZE40 R90 Intens zzgl. ab 74 Miet-Bat. Nav"})]
    _, rows, skipped = L.germany2023.rows(packed(tmp_path, L.germany2023, adverts))
    assert [(r["source_ref"], r["make"], r["model"], r["range_km"], r["pack_kwh"]) for r in rows] == [("7", "Renault", "ZOE", 386, 52)]
    assert dict(skipped) == {"8": L.RENTED, "9": L.RENTED}


@pytest.mark.parametrize("title, size", [("55 quattro 95 kWh", 95), ("Z.E. 50 41kwh", 41), ("93,4 kWh", 93.4), ("16 kWh/100 km", None), ("58 kWh oder 77 kWh", None), ("", None)])
def test_pack_size_comes_from_the_title_only_when_it_names_one(title, size):
    assert L.pack(title) == size


@pytest.mark.parametrize("words, health", [("SOH 92% Let op", 92), ("Batteriezertifikat (SOH) 98 %", 98), ("Garantie SOH &gt; 70%", None), ("SoH BMS", None)])
def test_stated_health_is_kept_as_the_sellers_word(words, health, tmp_path):
    _, rows, _ = L.autoscout24.rows(packed(tmp_path, L.autoscout24, [dict(AUTOSCOUT, description=words)]))
    assert rows[0]["health"] == health
    assert rows[0]["health_method"] == ("unknown" if health else None)


def test_a_changed_file_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "FOLDER", tmp_path)
    (tmp_path / f"{L.germany2023.id}.zip").write_bytes(b"something else")
    with pytest.raises(SystemExit, match="not the file"):
        L.germany2023.originals()


def test_an_unknown_model_takes_its_makes_effect():
    effects = {"model": {"kia|ev6": 10.5}, "make": {"kia": 10.2}, "other": 10.0, "country": {"NL": 0.1}}
    car = {"make": "Kia", "model": "EV6", "age_years": 2, "odometer_km": 20000, "power_kw": None, "country": "NL", "late": 1}
    x = V.features(effects, car)
    assert x[:3] == [10.5, 2, 2.0] and math.isnan(x[3]) and x[4:] == [0.1, 1.0] and len(x) == len(V.FEATURES)
    assert V.effect(effects, dict(car, model="EV9")) == 10.2
    assert V.effect(effects, dict(car, make="Other", model="Car")) == 10.0
    assert V.key("Mercedes-Benz", "EQA 250") == V.key("mercedes benz", "eqa  250")


def test_pack_sizes_are_grouped_and_rare_ones_left_out():
    assert P.sizes([93.4, 79, 93, 94]) == [[79], [93, 93.4, 94]]
    cars = [{"make": "Kia", "model": "EV6", "pack_kwh": k, "power_kw": 100} for k in [58] * 5 + [77.4] * 5 + [99]]
    assert sorted({c["capacity"] for c in P.two_packs(cars)}) == [58, 77.4]
    assert P.two_packs(cars[:5]) == []


def test_the_capacity_effect_is_found_when_it_is_there():
    pytest.importorskip("numpy")
    rng, rows = random.Random(1), []
    for i in range(400):
        size, model = rng.choice([40, 60]), rng.choice(["a", "b"])
        c = {"group": model, "unit": model, "capacity": size, "age_years": rng.uniform(1, 6), "odometer_km": rng.uniform(5e3, 9e4), "late": 0, "country": "DE", "power_kw": rng.uniform(90, 200)}
        rows.append(dict(c, y=9 + (model == "a") + 0.4 * math.log(size) - 0.1 * c["age_years"] + rng.gauss(0, 0.02)))
    assert abs(P.effect(rows) - 0.4) < 0.03


def test_the_conformal_margin_covers_the_stated_share():
    assert T.margin(list(range(1, 100)), 0.8) == 80


# ---- with a database -----------------------------------------------------------------


@pytest.fixture
def training(tmp_path, monkeypatch):
    import os

    url = os.getenv("ML_TEST_DATABASE_URL")
    if not url:
        pytest.skip("needs ML_TEST_DATABASE_URL")
    monkeypatch.setenv("ML_DATABASE_URL", url)
    monkeypatch.setenv("ML_STORE_URL", str(tmp_path / "store"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db.migrate()
    yield
    with db.engine().begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS test_lake CASCADE"))


def test_the_lake_holds_every_row_once(training, tmp_path, monkeypatch):
    pytest.importorskip("pyiceberg")
    from scripts.ml import lake

    monkeypatch.setattr(lake, "SCHEMA", "test_lake")
    rows = [dict(GERMANY, **{"": str(i), "fuel_type": "Petrol"}) for i in range(25)]
    path = packed(tmp_path, L.germany2023, rows)
    monkeypatch.setattr(L.germany2023, "published", 25)
    monkeypatch.setattr(lake, "BATCH", 10)
    assert lake.write(L.germany2023, path) == ("listings.germany_used_cars_2023", 25, True)
    assert lake.write(L.germany2023, path)[1:] == (25, False)
    # A corrected file replaces the rows instead of adding to them.
    path = packed(tmp_path, L.germany2023, rows[:12])
    monkeypatch.setattr(L.germany2023, "published", 12)
    assert lake.write(L.germany2023, path)[1:] == (12, True)
    monkeypatch.setattr(L.germany2023, "published", 99)
    with pytest.raises(SystemExit, match="published file has 99"):
        lake.write(L.germany2023, packed(tmp_path, L.germany2023, rows))
    monkeypatch.setattr(L.germany2023, "published", 12)
    assert lake.write(L.germany2023, packed(tmp_path, L.germany2023, rows[:12]))[1:] == (12, False)  # the wrong load left nothing behind


def test_listings_are_optional_for_the_other_datasets(training):
    with db.engine().connect() as c:
        with c.begin() as t:
            c.execute(text("DELETE FROM ml.dataset_current WHERE name = 'adverts-ev'"))
            c.execute(text("UPDATE ml.price_example SET active = false WHERE price_type = 'asking'"))
            assert datasets.build(c, "adverts-ev") == (None, 0, False)
            t.rollback()
