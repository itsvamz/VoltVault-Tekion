"""Tekion dealer data: battery tests and trade-ins, only from dealers with pooled consent.

    DATABASE_URL=... CAR_KEY_SECRET=... .venv-ml/bin/python -m scripts.ml.pipeline tekion

Runs on the private training machine only, never on GitHub. It reads the app database through
governance.training_rows and changes nothing there. Nothing is copied to file storage.

What leaves the app: no VIN, dealer id, deal id or name. A car, a dealer and a deal are keyed
hashes (CAR_KEY_SECRET). Each row lists the dealers whose records it was made from, so when one
of them withdraws consent the row is deleted, and every dataset version that used it is marked
withdrawn (ml_migrations 0001).
"""

import os

from apps.api.app import health_model
from apps.api.app.measurement import car_key, car_key_ready, day
from apps.api.app.ml import service_tests, trade_ins
from apps.api.app.platform import dealers, governance
from scripts.ml import export_service_tests, locked_test

DATASETS = ["tekion-service-tests", "tekion-trade-ins"]
CONSENT_GATED = True
SCOPE = "pooled_training"
TABLES = ("battery_readings", "vehicles", "service_visits", "odometer_events", "deals")
BANDS = ((40, "<40 kWh"), (60, "40-59 kWh"), (80, "60-79 kWh"), (float("inf"), "80+ kWh"))
_COMMON = {"url": "https://tekion.com/products/apc", "licence": "Dealer data agreement", "allowed_use": "agreement", "attribution": "Not public"}
SOURCES = {
    "health_test": {"id": DATASETS[0], "name": "Tekion service capacity tests", **_COMMON},
    "price_example": {"id": DATASETS[1], "name": "Tekion trade-in and deal records", **_COMMON},
}


def band(kwh):
    return next(label for limit, label in BANDS if kwh < limit) if kwh else None


def dealer_key(dealer):
    return car_key(f"dealer:{dealer}")


def read():
    """Consented clean rows, then the dealers still consented after the read."""
    if not os.getenv("DATABASE_URL"):
        raise SystemExit("Set DATABASE_URL to the app database that holds the dealers' data")
    tables = {t: governance.training_rows(t, scope=SCOPE) for t in TABLES}
    allowed = {d["dealer_id"]: d.get("timezone") for d in dealers.all_dealers() if SCOPE in governance.scopes(d["dealer_id"])}
    # Consent withdrawn during the read: those rows go now, before anything is joined.
    return {t: [r for r in rows if r["dealer_id"] in allowed] for t, rows in tables.items()}, allowed


def health_rows(tables, timezones, state, include_synthetic=False):
    tests = service_tests.assemble(tables["battery_readings"], tables["vehicles"], tables["service_visits"], timezones, tables["odometer_events"])
    keep, counts = export_service_tests.training_rows(tests, state)
    wanted = {r["car_id"] for r in keep}
    if include_synthetic:
        wanted |= {r["car_id"] for r in tests if r["synthetic"]}
    # The first test, its mileage and its pack can come from any dealer that saw the car.
    seen = {}
    for t in ("battery_readings", "vehicles", "service_visits", "odometer_events"):
        for r in tables[t]:
            seen.setdefault(r["vin"], set()).add(dealer_key(r["dealer_id"]))
    out = []
    for r in tests:
        if r["car_id"] not in wanted:
            continue
        out.append({
            "source": DATASETS[0], "source_ref": r["car_id"], "source_row": day(r["date"]).toordinal(), "car_key": r["car_id"],
            "country": "US" if r["us"] else None, "synthetic": r["synthetic"],
            "test_date": r["date"], "age_years": r["age_years"], "odometer_km": r["km"], "make": r["make"], "model": r["model"],
            "powertrain": "BEV",  # the platform stores battery-electric cars only (apc.ELECTRIC)
            "pack_kwh": r["pack_kwh"], "pack_band": band(r["pack_kwh"]), "registration_year": r["year"],
            "measured_health": r["value"], "measured_method": r["method"], "health_basis": "rated_capacity", "bms_health": None,
            "extra": {"dealers": sorted(seen[r["vin"]])},
        })
    return out, counts


def price_rows(tables, timezones, include_synthetic=False):
    """Returns (rows, [(reference, reason)] for deals that cannot be used)."""
    trades, skipped = trade_ins.assemble(tables["deals"], tables["vehicles"], tables["battery_readings"], tables["odometer_events"], tables["service_visits"])
    rejects = [(car_key(f"deal:{s['dealer_id']}:{s['deal_id']}"), s["reason"]) for s in skipped if include_synthetic or not s["synthetic"]]
    out = []
    for r in trades:
        if r["synthetic"] and not include_synthetic:
            continue
        ref = car_key(f"deal:{r['dealer']}:{r['trade_id']}")
        if timezones.get(r["dealer"]) not in service_tests.US_TIMEZONES:
            rejects.append((ref, "Currency unknown: the platform stores none, and the dealer is not in a US time zone"))
            continue
        key = dealer_key(r["dealer"])
        out.append({
            "source": DATASETS[1], "source_ref": ref, "source_row": day(r["date"]).toordinal(), "car_key": car_key(r["vin"]),
            "country": "US", "synthetic": r["synthetic"], "observed_on": r["date"], "price": r["acv"], "currency": "USD", "price_type": "trade_in",
            "make": r["make"], "model": r["model_name"], "year": r["year"], "odometer_km": r["miles"] * trade_ins.KM_PER_MILE,
            "pack_kwh": r["pack_kwh"], "health": r["health"], "health_method": r["health_method"],
            "extra": {"dealers": [key], "region": key, "health_model": None if r["measured"] else health_model.model()["method"],
                      **{k: r[k] for k in ("age_years", "miles", "health_sd", "allowance", "recon_cost", "disposal_channel",
                                           "disposal_date", "wholesale_price", "retail_minus_recon")}},
        })
    return out, rejects


def collect(include_synthetic=False):
    """{table: (source, rows, rejects)}, the consented dealers' keys, and counts to print."""
    tables, allowed = read()
    health, counts = health_rows(tables, allowed, locked_test.read(), include_synthetic)
    price, rejects = price_rows(tables, allowed, include_synthetic)
    if any(not r["synthetic"] for r in health + price) and not car_key_ready():
        raise SystemExit("Set CAR_KEY_SECRET first: real cars' keys are never written with the local key")
    return {"health_test": (SOURCES["health_test"], health, []), "price_example": (SOURCES["price_example"], price, rejects)}, \
        sorted(dealer_key(d) for d in allowed), {**counts, "dealers": len(allowed)}
