"""Drift monitoring for Model H (TECH_PLAN production requirements). Pure Python.

Each confirmed diagnostic-tool or independent battery test is compared with what Model H
predicted for that car at the reading's date and odometer, from age and mileage alone.
Over the latest WINDOW tests:
- coverage: share of tests inside Model H's 80% range;
- average error: mean absolute gap between the test and Model H's estimate.

An alert fires when coverage falls below 75%, or the average error rises more than 20%
above the reference value. Until the locked US test exists, the reference is the
European development test, and it is labelled as such.
"""

from datetime import date

from .. import health_model
from ..registry import registry

WINDOW = 200
MIN_COVERAGE = 0.75
MAX_ERROR_RISE = 0.20
TEST_SOURCES = {"OEM diagnostic tool", "Independent test"}


def reference():
    h = next(m for m in registry()["models"] if m["id"] == "H")["held_out"]
    return {"mean_abs_error": h["mean_abs_error"], "label": h["label"] + " (development test; no locked US test yet)"}


def _age(vehicle, on):
    if vehicle.get("in_service"):
        start = date.fromisoformat(vehicle["in_service"])
    elif vehicle.get("year"):
        start = date(int(vehicle["year"]), 7, 1)
    else:
        return None
    return max(0.0, (on - start).days / 365.25)


def eligible(reading, vehicle):
    return (
        reading.get("state") == "confirmed"
        and reading.get("measurement") == "health"
        and reading.get("basis") == "usable capacity"
        and reading.get("source") in TEST_SOURCES
        and reading.get("pack") == "original"
        and vehicle.get("pack") != "replacement"
        and isinstance(reading.get("miles"), (int, float))
        and isinstance(reading.get("value"), (int, float))
    )


def pairs(vehicles, readings):
    """(date, test value, Model H estimate) for every eligible test, oldest first."""
    by_id = {v["id"]: v for v in vehicles}
    out = []
    for r in readings:
        v = by_id.get(r.get("vehicle"))
        if not v or not eligible(r, v):
            continue
        on = date.fromisoformat(r["date"])
        est = health_model.estimate(_age(v, on), r["miles"], v)
        if est is None:
            continue
        out.append({"date": r["date"], "value": float(r["value"]), "estimate": est["estimate"], "interval": est["interval"]})
    return sorted(out, key=lambda p: p["date"])


def drift(vehicles, readings, synthetic):
    ref = reference()
    rows = pairs(vehicles, readings)[-WINDOW:]
    n = len(rows)
    base = {
        "model": "H",
        "window": WINDOW,
        "readings": n,
        "reference": ref,
        "thresholds": {"min_coverage": MIN_COVERAGE, "max_error": round(ref["mean_abs_error"] * (1 + MAX_ERROR_RISE), 2)},
        "synthetic": synthetic,
        "note": (
            "These readings are synthetic demo data, so this is not model performance."
            if synthetic
            else f"{n} confirmed test{'s' if n != 1 else ''} so far; a coverage figure from under 200 tests is uncertain."
        ),
    }
    if not n:
        return dict(base, coverage=None, mean_abs_error=None, alerts=[], status="no_data")
    coverage = sum(p["interval"][0] <= p["value"] <= p["interval"][1] for p in rows) / n
    error = sum(abs(p["value"] - p["estimate"]) for p in rows) / n
    alerts = []
    if coverage < MIN_COVERAGE:
        alerts.append(f"Coverage {coverage:.0%} is below {MIN_COVERAGE:.0%}")
    if error > base["thresholds"]["max_error"]:
        alerts.append(f"Average error {error:.2f} points is more than 20% above {ref['mean_abs_error']}")
    return dict(
        base,
        coverage=round(coverage, 3),
        mean_abs_error=round(error, 2),
        alerts=alerts,
        status="alert" if alerts else "ok",
        latest=rows[-1]["date"],
    )
