"""POST /api/predict: battery health, remaining life and the battery price for one car, in order.

Model H (health today) feeds Model L (years left), which feeds Model P (price). The numbers are
the ones the rest of the app shows: this module calls the same functions and adds no model of
its own. Each answer is one record in the shape agreed in docs/semifinal/HANDOVER_SNEHA.md,
"Saving a prediction", ready for predictions.record once that module exists.

Managers see all three. Other roles see health and life only: price is internal (CLAUDE.md rule 3).
"""

from importlib.util import find_spec

from fastapi import Depends
from pydantic import BaseModel, Field

from . import forecast as fc
from . import health_model, main, registry

LEVELS = (80, 70)


class PredictIn(BaseModel):
    vehicle_id: str = Field(min_length=1, max_length=100)


def _record(model, version, estimate, low, high, coverage, inputs, dataset=None, **extra):
    return {"model": model, "model_version": version, "dataset_version": dataset, "inputs": inputs, "estimate": estimate, "low": low, "high": high,
            "coverage": coverage, "extra": extra}


def _years(months):
    return None if months is None else round(months / 12, 1)


def _health(v, f, readings, h, versions, dataset):
    used = set(h.get("input_ids") or [])
    latest = max((r for r in readings if r["id"] in used), key=lambda r: r["date"], default=None)
    inputs = {"age_years": round(f["now"], 2), "miles": v.get("miles"), "pack": v.get("pack"), "pack_band": health_model._band_index(v),
              "readings_used": len(f["obs"]), "latest_reading": latest and {k: latest.get(k) for k in ("value", "date", "source", "method")}}
    mid, sd = fc._band(f["mean"], f["cov"], f["now"], f["noise"])
    return _record(
        "H", versions["H"], round(fc._clamp(mid), 1), round(fc._clamp(mid - fc.Z * sd), 1), round(fc._clamp(mid + fc.Z * sd), 1), 0.8, inputs, dataset,
        unit="% of original capacity", method=f["health"], prior=f["prior"]["kind"], evidence=h.get("quality"), conflicts=f["conflicts"],
        inside_training_range=None if f["domain"] is None else f["domain"]["inside"], needs_measured_test=fc.needs_measured_test(f, readings, used))


def _life(v, f, health, versions, dataset):
    hits = fc.crossings(f, LEVELS)
    per_month = (v.get("miles") or 0) / max(f["now"], 0.5) / 12 if v.get("pack") == "original" else 0
    levels = {}
    for level in LEVELS:
        row = hits[level]
        levels[str(level)] = {
            "years": [_years(row[k]) for k in ("pessimistic", "expected", "optimistic")],
            "miles": [None if row[k] is None or not per_month else round(row[k] * per_month, -2) for k in ("pessimistic", "expected", "optimistic")],
        }
    low, mid, high = levels["80"]["years"]
    return _record(
        "L", versions["L"], mid, low, high, 0.8,
        {"health_today": health["estimate"], "annual_loss": round(-f["mean"][1], 2), "miles_per_month": round(per_month)}, dataset,
        unit="years until 80% health; null means beyond 20 years", levels=levels, chances=fc.chances(f), tested_on=registry.life_test())


def _price(v, h, policy, pricing, versions):
    rec = main.appraisal(h, v["base"], v["included"], policy, pricing)
    low, high = rec["interval"] or (None, None)
    inputs = {"starting_value": v["base"], "battery_included": v["included"], "policy_version": policy["version"]}
    return _record("P", versions["P"], None if low is None else round((low + high) / 2), low, high, 0.9, inputs, unit="USD trade-in offer",
                   adjustment=rec["adjustment"], uncapped=rec.get("uncapped"), reserve=rec["reserve"], reason=rec["reason"], pricing=rec.get("pricing"))


def predictions(s, v, a):
    """The three records for a car, or a reason when its pack age is unknown."""
    readings, h, policy = main.readings(s, v["id"], a), main.assessment(s, v, a), main.current_policy(s, a)
    events = [e for e in main.all_records(s, "event", a["dealer"]) if e["vehicle"] == v["id"]]
    f = fc.fit(v, readings, h, events, main.today())
    if f is None:
        return [], "Pack age is unknown, so health and life cannot be placed in time"
    versions, dataset = registry.versions(), health_model.model().get("dataset_version")
    health = _health(v, f, readings, h, versions, dataset)
    return [health, _life(v, f, health, versions, dataset), _price(v, h, policy, main._pricing(s, v, a, h, policy), versions)], None


def _save(s, v, a, records):
    """Store the records once predictions.py (step 7) is there. Returns the new ids or None."""
    if not records or not find_spec(f"{__package__}.predictions"):
        return None
    from .predictions import record

    return record(s, a["dealer"], v["id"], records)


@main.app.post("/api/predict")
def predict(body: PredictIn, a=Depends(main.actor), s=Depends(main.db, scope="function")):
    v = main.vehicle(s, body.vehicle_id, a)
    records, reason = predictions(s, v, a)
    saved = _save(s, v, a, records)
    manager = a["role"] == "manager"
    return {
        "vehicle_id": v["id"], "as_of": str(main.today()), "reason": reason, "saved": saved is not None,
        "predictions": [r for r in records if manager or r["model"] != "P"],
        "hidden": [] if manager else ["P"],
    }
