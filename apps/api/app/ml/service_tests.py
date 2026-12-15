"""Tekion VIN-linked service tests as Model H data (Turn 9). Pure Python.

A service test is a confirmed diagnostic-tool battery health result from a repair order
(clean table battery_readings, kind "diagnostic_test"), joined to the vehicle (year,
make, model, pack kWh, in-service date) and the repair order's odometer.

- One row per car: its first test. Repeat tests of the same car stay with it (rule 2).
- Read only through governance.training_rows (pooled-training consent).
- US: the dealer's time zone is a US zone. The platform stores no country, so this is the
  stand-in until dealer onboarding records one.
- Synthetic rows (sandbox) are flagged and never count towards the locked test or training.
- car_id is a hash of dealer and VIN, so files in Git never hold a VIN.
"""

import hashlib
from datetime import date

from ..platform import dealers, governance

US_TIMEZONES = {
    "America/New_York", "America/Detroit", "America/Chicago", "America/Denver", "America/Phoenix",
    "America/Los_Angeles", "America/Anchorage", "America/Boise", "America/Juneau", "America/Indiana/Indianapolis",
    "America/Kentucky/Louisville", "America/Menominee", "America/North_Dakota/Center", "Pacific/Honolulu",
}
LOCKED_SIZE = 200


def car_id(dealer, vin):
    return hashlib.sha256(f"{dealer}:{vin}".encode()).hexdigest()[:16]


def _d(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def assemble(readings, vehicles, visits, timezones):
    """Pure join of clean rows into one first-test row per car, oldest first."""
    veh = {(v["dealer_id"], v["vin"]): v for v in vehicles}
    ro = {(v["dealer_id"], v["ro_id"]): v for v in visits}
    first = {}
    for r in readings:
        if not (r.get("kind") == "diagnostic_test" and r.get("state") == "confirmed" and r.get("measurement") == "health"):
            continue
        if r.get("value") is None or not _d(r.get("date")):
            continue
        k = (r["dealer_id"], r["vin"])
        if k not in first or (r["date"], r["id"]) < (first[k]["date"], first[k]["id"]):
            first[k] = r
    rows = []
    for (dealer, vin), r in first.items():
        v = veh.get((dealer, vin), {})
        when = _d(r["date"])
        start = _d(v.get("in_service")) or (date(int(v["year"]), 7, 1) if v.get("year") else None)
        km = (ro.get((dealer, r.get("repair_order_id"))) or {}).get("odometer_km")
        km = km if km is not None else v.get("odometer_km")
        rows.append({
            "car_id": car_id(dealer, vin), "dealer": dealer, "vin": vin, "date": r["date"][:10], "value": float(r["value"]),
            "age_years": round(max(0.0, (when - start).days / 365.25), 3) if start else None,
            "km": km, "year": v.get("year"), "make": v.get("make"), "model": v.get("model"), "pack_kwh": v.get("pack_kwh"),
            "us": timezones.get(dealer) in US_TIMEZONES,
            "synthetic": bool(r.get("synthetic") or v.get("synthetic")),
        })
    rows.sort(key=lambda x: (x["date"], x["car_id"]))
    return rows


def load(scope="pooled_training"):
    tables = {t: governance.training_rows(t, scope=scope) for t in ("battery_readings", "vehicles", "service_visits")}
    tz = {d["dealer_id"]: d.get("timezone") for d in dealers.all_dealers()}
    return assemble(tables["battery_readings"], tables["vehicles"], tables["service_visits"], tz)


def locked_candidates(rows):
    """Real US first tests usable for validation (age and odometer known), oldest first."""
    return [r for r in rows if r["us"] and not r["synthetic"] and r["age_years"] is not None and r["km"] is not None]


def progress(rows=None):
    n = len(locked_candidates(load() if rows is None else rows))
    return {"tests": min(n, LOCKED_SIZE), "needed": LOCKED_SIZE, "label": f"US validation: {min(n, LOCKED_SIZE)} of {LOCKED_SIZE} tests"}
