"""Drift monitoring for Model H (TECH_PLAN production requirements). Pure Python.

Each confirmed battery test (an independent test or a measured capacity, never the car's own
BMS value: measurement.py) is compared with what Model H predicted for that car at the reading's date and odometer, from age and mileage alone.
Over the latest WINDOW tests:
- coverage: share of tests inside Model H's 80% range;
- average error: mean absolute gap between the test and Model H's estimate.

An alert fires when coverage falls below 75%, or the average error rises more than 20%
above the reference value. Until the locked US test exists, the reference is the
European development test, and it is labelled as such.

Only readings with real provenance count towards monitoring. Synthetic readings (demo
fixtures, demo vehicles, anything flagged synthetic) are run through the same pipeline as
a separate "pipeline test" so the plumbing can be shown, but they never set the headline,
never raise an alert and are never model performance (CLAUDE.md rule 10).
"""

from datetime import date

from .. import health_model
from ..measurement import app_method, is_label
from ..registry import registry

WINDOW = 200
MIN_COVERAGE = 0.75
MAX_ERROR_RISE = 0.20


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
        and is_label(app_method(reading))
        and reading.get("pack") == "original"
        and vehicle.get("pack") != "replacement"
        and isinstance(reading.get("miles"), (int, float))
        and isinstance(reading.get("value"), (int, float))
    )


SYNTHETIC_MARKERS = ("demo", "synthetic")


def _marked(value):
    return any(m in str(value or "").lower() for m in SYNTHETIC_MARKERS)


def is_real(reading, vehicle):
    """True only when neither the reading nor its vehicle carries synthetic provenance."""
    return not (
        reading.get("synthetic") is True
        or vehicle.get("synthetic") is True
        or _marked(reading.get("provenance"))
        or _marked(reading.get("actor"))
        or _marked(vehicle.get("provenance"))
        or str(vehicle.get("vin") or "").upper().startswith("DEMO")
    )


def pairs(vehicles, readings, real=True):
    """(date, test value, Model H estimate) for every eligible test of one provenance, oldest first."""
    by_id = {v["id"]: v for v in vehicles}
    out = []
    for r in readings:
        v = by_id.get(r.get("vehicle"))
        if not v or not eligible(r, v) or is_real(r, v) != real:
            continue
        on = date.fromisoformat(r["date"])
        est = health_model.estimate(_age(v, on), r["miles"], v)
        if est is None:
            continue
        out.append({"date": r["date"], "value": float(r["value"]), "estimate": est["estimate"], "interval": est["interval"]})
    return sorted(out, key=lambda p: p["date"])


def _metrics(rows, max_error, ref_error):
    n = len(rows)
    if not n:
        return {"readings": 0, "coverage": None, "mean_abs_error": None, "alerts": [], "status": "no_data"}
    coverage = sum(p["interval"][0] <= p["value"] <= p["interval"][1] for p in rows) / n
    error = sum(abs(p["value"] - p["estimate"]) for p in rows) / n
    alerts = []
    if coverage < MIN_COVERAGE:
        alerts.append(f"Coverage {coverage:.0%} is below {MIN_COVERAGE:.0%}")
    if error > max_error:
        alerts.append(f"Average error {error:.2f} points is more than 20% above {ref_error}")
    return {
        "readings": n,
        "coverage": round(coverage, 3),
        "mean_abs_error": round(error, 2),
        "alerts": alerts,
        "status": "alert" if alerts else "ok",
        "latest": rows[-1]["date"],
    }


def drift(vehicles, readings):
    """Monitoring on real tests only; synthetic readings go to a labelled pipeline test."""
    ref = reference()
    max_error = round(ref["mean_abs_error"] * (1 + MAX_ERROR_RISE), 2)
    real = _metrics(pairs(vehicles, readings, real=True)[-WINDOW:], max_error, ref["mean_abs_error"])
    n = real["readings"]
    fake = _metrics(pairs(vehicles, readings, real=False)[-WINDOW:], max_error, ref["mean_abs_error"])
    pipeline = None
    if fake["readings"]:
        pipeline = {
            "readings": fake["readings"],
            "coverage": fake["coverage"],
            "mean_abs_error": fake["mean_abs_error"],
            "would_flag": fake["alerts"],
            "note": "Synthetic demo readings run through the same checks. This shows the pipeline works; it is not model performance.",
        }
    return dict(
        real,
        model="H",
        window=WINDOW,
        target=WINDOW,
        headline=f"Monitoring ready: {n} of {WINDOW} real battery tests",
        reference=ref,
        thresholds={"min_coverage": MIN_COVERAGE, "max_error": max_error},
        note=(
            "No real battery tests yet, so there is no coverage figure and no alert."
            if not n
            else f"{n} real confirmed test{'s' if n != 1 else ''} so far; a coverage figure from under {WINDOW} tests is uncertain."
        ),
        pipeline_test=pipeline,
    )
