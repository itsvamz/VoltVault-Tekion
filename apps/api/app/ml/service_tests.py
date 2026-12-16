"""Tekion VIN-linked service tests as Model H data (Turn 9). Pure Python.

A service test is a confirmed battery test whose method is an independent test or a measured
capacity (measurement.LABEL_METHODS), joined to the vehicle (year, make, model, pack kWh,
in-service date) and the mileage known on that day. A tool that repeats the car's own BMS
value is not a test: it never becomes a label and never counts towards the 200.

- One row per car, across dealers: its first test. Repeat tests stay with it (rule 2).
- The original pack only: a replaced battery must not be judged by the car's age.
- Mileage comes from the test's repair order, else the latest value in the 90 days before
  the test. A later value is never used.
- Read only through governance.training_rows (pooled-training consent).
- US: the dealer's time zone is a US zone. The platform stores no country, so this is the
  stand-in until dealer onboarding records one.
- Synthetic rows (sandbox) are flagged and never count towards the locked test or training.
- car_id is a keyed hash of the VIN (measurement.car_key), so files in Git never hold a VIN.
"""

from datetime import date

from ..measurement import car_key, day, first_swaps, is_label, km_on, on_original_pack
from ..platform import dealers, governance

US_TIMEZONES = {
    "America/New_York", "America/Detroit", "America/Chicago", "America/Denver", "America/Phoenix",
    "America/Los_Angeles", "America/Anchorage", "America/Boise", "America/Juneau", "America/Indiana/Indianapolis",
    "America/Kentucky/Louisville", "America/Menominee", "America/North_Dakota/Center", "Pacific/Honolulu",
}
LOCKED_SIZE = 200


def assemble(readings, vehicles, visits, timezones, odometers=()):
    """Pure join of clean rows into one first-test row per car, oldest first."""
    veh = {(v["dealer_id"], v["vin"]): v for v in vehicles}
    swaps = first_swaps(visits)  # a replacement at any dealer counts
    odo = {}
    for o in odometers:
        odo.setdefault(o["vin"], []).append(o)
    ro = {(v["dealer_id"], v["ro_id"]): v for v in visits}
    first = {}
    for r in readings:
        if not (is_label(r.get("method")) and r.get("state") == "confirmed" and r.get("measurement") == "health"):
            continue
        if r.get("value") is None or not day(r.get("date")) or not on_original_pack(r, swaps.get(r["vin"])):
            continue
        k = r["vin"]
        if k not in first or (r["date"], r["id"]) < (first[k]["date"], first[k]["id"]):
            first[k] = r
    rows = []
    for vin, r in first.items():
        dealer = r["dealer_id"]
        v = veh.get((dealer, vin), {})
        when = day(r["date"])
        start = day(v.get("in_service")) or (date(int(v["year"]), 7, 1) if v.get("year") else None)
        visit = ro.get((dealer, r.get("repair_order_id"))) or {}
        known = [{"date": visit.get("date"), "km": visit.get("odometer_km")}, *odo.get(vin, [])]
        km = km_on(known, when)
        rows.append({
            "car_id": car_key(vin), "dealer": dealer, "vin": vin, "date": r["date"][:10], "value": float(r["value"]), "method": r["method"],
            "age_years": round(max(0.0, (when - start).days / 365.25), 3) if start else None,
            "km": km, "year": v.get("year"), "make": v.get("make"), "model": v.get("model"), "pack_kwh": v.get("pack_kwh"),
            "us": timezones.get(dealer) in US_TIMEZONES,
            "synthetic": bool(r.get("synthetic") or v.get("synthetic")),
        })
    rows.sort(key=lambda x: (x["date"], x["car_id"]))
    return rows


def load(scope="pooled_training"):
    tables = {t: governance.training_rows(t, scope=scope) for t in ("battery_readings", "vehicles", "service_visits", "odometer_events")}
    tz = {d["dealer_id"]: d.get("timezone") for d in dealers.all_dealers()}
    return assemble(tables["battery_readings"], tables["vehicles"], tables["service_visits"], tz, tables["odometer_events"])


def locked_candidates(rows):
    """Real US first tests usable for validation (age and odometer known), oldest first."""
    return [r for r in rows if r["us"] and not r["synthetic"] and r["age_years"] is not None and r["km"] is not None]


def progress(rows=None):
    n = len(locked_candidates(load() if rows is None else rows))
    return {"tests": min(n, LOCKED_SIZE), "needed": LOCKED_SIZE, "label": f"US validation: {min(n, LOCKED_SIZE)} of {LOCKED_SIZE} tests"}
