"""Saved predictions and what really happened afterwards (FULL_PLAN step 8).

Both are records (`prediction`, `prediction_outcome`), added and never changed, and only written
with LEARNING_LOOP=on. An outcome is either

- a battery test: an independent test or a measured capacity on the same pack (measurement.py).
  The car's own BMS value is never an outcome; or
- a deal for the car: its trade-in value, or its wholesale or retail price.

It must be dated on or after the day the prediction was made for, and recorded after the
prediction, so nothing the model already knew can count as its check.
"""

import hashlib
import json
import logging
import uuid
from datetime import date

from sqlalchemy.exc import DBAPIError

from . import switches
from .measurement import app_method, is_label
from .store import all_records, get, now, put, serialize_write, today

log = logging.getLogger("voltvault.predictions")
FIELDS = {"model", "model_version", "dataset_version", "inputs", "estimate", "low", "high", "coverage", "extra"}
LIFE_LEVEL = 80  # % health: what Model L's estimate counts down to


def record(s, dealer, vehicle_id, outputs):
    """Save model outputs for one car and return their new ids. None when saving is off."""
    if not switches.learning():
        return None
    return _save(s, dealer, vehicle_id, outputs, [str(uuid.uuid4()) for _ in outputs])


def _save(s, dealer, vehicle_id, outputs, ids):
    for output in outputs:
        if set(output) != FIELDS:
            raise ValueError(f"A prediction needs exactly these fields: {', '.join(sorted(FIELDS))}")
    v = get(s, "vehicle", vehicle_id, dealer) or {}
    about = {"vehicle": vehicle_id, "predicted_at": now(), "as_of": str(today()), "pack": v.get("pack"), "revision": v.get("revision")}
    for id, output in zip(ids, outputs):
        put(s, "prediction", id, {"id": id, **about, **output}, dealer)
    return ids


def save_shown(s, v, dealer):
    """Save what the app now predicts for a car: once for each state of its evidence, models and
    prices, however often the page is opened. Returns the number saved. A save that fails is
    logged and never breaks the page."""
    if not switches.learning():
        return 0
    from . import main, predict, registry

    a = {"dealer": dealer, "role": "manager"}
    state = [v["id"], v["revision"], registry.versions(), main.current_policy(s, a)["version"], get(s, "calibration", "current", dealer)]
    key = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()[:32]
    if get(s, "prediction", f"{key}-H", dealer):
        return 0
    outputs, _ = predict.predictions(s, v, a)
    if not outputs:
        return 0
    try:
        with s.begin_nested():
            if s.get_bind().dialect.name == "postgresql":
                serialize_write(s, dealer=dealer)  # two people can open the same page at once
            if get(s, "prediction", f"{key}-H", dealer):
                return 0
            return len(_save(s, dealer, v["id"], outputs, [f"{key}-{o['model']}" for o in outputs]))
    except DBAPIError as e:
        log.warning("Predictions for a car were not saved: %s", type(e).__name__)
        return 0


# --- outcomes ---------------------------------------------------------------------------


def _tests(s, dealer, vehicle_id):
    found = [
        r for r in all_records(s, "reading", dealer)
        if r["vehicle"] == vehicle_id and r.get("state") == "confirmed" and r.get("measurement") == "health" and is_label(app_method(r))
    ]
    return sorted(found, key=lambda r: (r["date"], r["id"]))


def _checks(p, tests, deals):
    """(method, actual, date, evidence) for one prediction: its first check of each kind."""
    later = [t for t in tests if t["date"] >= p["as_of"] and t["pack"] == p["pack"] and t["created_at"] > p["predicted_at"]]
    if p["model"] == "H" and later:
        t = later[0]
        yield app_method(t), t["value"], t["date"], {"reading": t["id"]}
    if p["model"] == "L" and p["estimate"] != 0:
        t = next((t for t in later if t["value"] <= LIFE_LEVEL), None)
        if t:
            # The pack crossed 80% some time before this test, so this is the longest it can be.
            years = (date.fromisoformat(t["date"]) - date.fromisoformat(p["as_of"])).days / 365.25
            yield app_method(t), round(years, 2), t["date"], {"reading": t["id"], "at_most": True}
    if p["model"] == "P":
        seen = set()
        for method, amount, d in deals:
            if method not in seen and d["date"] >= p["as_of"] and d["received_at"] > p["predicted_at"]:
                seen.add(method)
                yield method, amount, d["date"], {"deal": d["deal_id"]}


def _prices(rows, vin):
    """(method, amount, deal) for the car's deals, oldest first."""
    out = []
    for d in sorted((r for r in rows if r.get("date")), key=lambda r: (r["date"], r["deal_id"])):
        if d.get("trade_vin") == vin and d.get("trade_acv") is not None:
            out.append(("trade_in_value", d["trade_acv"], d))
        if d.get("vin") == vin and d.get("deal_type") in ("wholesale", "retail") and d.get("sale_price") is not None:
            out.append((d["deal_type"] + "_sale", d["sale_price"], d))
    return out


def match(s, dealer, vehicle_id, deals=()):
    """Add the outcomes that are now known for one car's predictions. Returns how many."""
    if not switches.learning():
        return 0
    from .ml.drift import is_real

    mine = [p for p in all_records(s, "prediction", dealer) if p["vehicle"] == vehicle_id]
    v = get(s, "vehicle", vehicle_id, dealer)
    if not mine or not v:
        return 0
    tests, prices, added = _tests(s, dealer, vehicle_id), _prices(deals, v.get("vin")), 0
    synthetic = {t["id"] for t in tests if not is_real(t, v)} | {d["deal_id"] for _, _, d in prices if d.get("synthetic")}
    for p in mine:
        for method, actual, when, evidence in _checks(p, tests, prices):
            # The id names the prediction and its evidence. A corrected test is new evidence, so
            # it adds an outcome; the old row stays and points at the reading that was replaced.
            source = evidence.get("reading") or evidence.get("deal")
            id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"voltvault:outcome:{json.dumps([dealer, p['id'], method, source])}"))
            if get(s, "prediction_outcome", id, dealer):
                continue
            put(s, "prediction_outcome", id, {
                "id": id, "prediction": p["id"], "vehicle": vehicle_id, "model": p["model"], "actual": actual, "method": method, "observed_at": when,
                "days_after": (date.fromisoformat(when) - date.fromisoformat(p["as_of"])).days, "evidence": evidence,
                "synthetic": source in synthetic or not is_real({}, v), "recorded_at": now(),
            }, dealer)
            added += 1
    return added
