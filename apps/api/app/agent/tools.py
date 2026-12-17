"""LangChain tools for the appraisal agent.

Each tool wraps an existing Python function directly (no HTTP call back into the API)
and returns plain JSON. Every number the agent shows or sends comes from one of these
outputs. `how` names the "How?" panel in the web app that explains the figure.
"""

from langchain_core.tools import tool
from sqlalchemy.orm import Session

from .. import health_model, registry
from ..domain import assess
from ..ml.model_l import in_use
from ..store import all_records, engine, get, today

HOW = {
    "model_h": "measured_health",
    "model_l": "remaining_life",
    "model_p": "suggested_appraisal",
    "read_screen": "ocr",
}


def _actor(dealer):
    return {"dealer": dealer, "role": "manager"}


def _api():
    # The route helpers live in main.py; import late so main can import the agent.
    from .. import main

    return main


def _vehicle(s, dealer, vehicle_id):
    v = get(s, "vehicle", vehicle_id, dealer)
    if not v:
        raise ValueError("Vehicle not found")
    return v


def _age(v, on):
    from ..ml.drift import _age

    return _age(v, on)


def _years(months):
    return None if months is None else round(months / 12, 1)


def _percent(share):
    return round(100 * share)


def _predicted(s, dealer, v):
    """The same three records POST /api/predict returns, keyed by model."""
    from ..predict import predictions

    return {r["model"]: r for r in predictions(s, v, _actor(dealer))[0]}


@tool
def vehicle_record(dealer: str, vehicle_id: str) -> dict:
    """The vehicle as the dealer system holds it: identity, odometer, pack and starting value."""
    with Session(engine) as s:
        v = _vehicle(s, dealer, vehicle_id)
    keys = ("id", "stock", "year", "make", "model", "trim", "miles", "in_service", "pack", "base", "included", "revision")
    return {k: v.get(k) for k in keys}


@tool
def decode_vin(dealer: str, vehicle_id: str) -> dict:
    """NHTSA vPIC decode of the VIN (fixture mode returns no external data)."""
    from ..adapters import public_data

    with Session(engine) as s:
        # No write lock: this waits on NHTSA, and only the lookup cache is written.
        v = _vehicle(s, dealer, vehicle_id)
        r = public_data.vin(s, v["vin"], v["year"])
        s.commit()
    return {"status": r["status"], "decoded": r.get("data"), "message": r.get("message")}


@tool
def tekion_record(dealer: str, vehicle_id: str) -> dict:
    """Where the vehicle record came from (Tekion export or demo fixture), its repair order and outbox history."""
    with Session(engine) as s:
        v = _vehicle(s, dealer, vehicle_id)
        visit = get(s, "visit", vehicle_id, dealer)
        sent = [o for o in all_records(s, "tekion_outbox", dealer) if o.get("vehicle") == vehicle_id]
    sent.sort(key=lambda o: o.get("created_at", ""))
    return {
        "source": v.get("provenance"),
        "base_source": v.get("base_source"),
        "repair_order": (visit or {}).get("ro"),
        "outbox_entries": len(sent),
        "last_sent_at": sent[-1]["created_at"] if sent else None,
    }


@tool
def confirmed_readings(dealer: str, vehicle_id: str) -> dict:
    """Confirmed battery health readings on the current pack, as the evidence model uses them."""
    with Session(engine) as s:
        v = _vehicle(s, dealer, vehicle_id)
        rs = [r for r in all_records(s, "reading", dealer) if r["vehicle"] == vehicle_id]
    h = assess(rs, v["pack"], today())
    used = set(h["input_ids"])
    rows = sorted((r for r in rs if r["id"] in used), key=lambda r: r["date"])
    return {
        "count": len(rows),
        "reading_dates": h["count"],
        "readings": [
            {k: r.get(k) for k in ("id", "date", "value", "source", "method", "attachment")} for r in rows
        ],
    }


@tool
def read_screen(dealer: str, reading_id: str) -> dict:
    """Run a reading's saved photo through the existing reader chain. Only the
    technician-confirmed value is ever used; the reader output is kept for the audit trail."""
    from ..adapters.extraction import extract
    from ..adapters.files import images

    with Session(engine) as s:
        r = get(s, "reading", reading_id, dealer)
        att = get(s, "attachment", r["attachment"], dealer) if r and r.get("attachment") else None
        if not att:
            return {"status": "skipped", "reason": "No photo on file for the confirmed reading"}
        result = att.get("extraction")
        if result is None:
            try:
                with images.local_file(s, att["id"], dealer) as path:
                    s.commit()  # reading a photo takes seconds: hold no transaction meanwhile
                    result = extract(path)
            except FileNotFoundError:
                result = {"status": "unavailable", "message": "Attachment image not found"}
    read = result.get("value") if isinstance(result, dict) else None
    return {
        "status": result.get("status"),
        "reader_value": read,
        "confirmed_value": r["value"],
        "agrees": None if read is None else abs(float(read) - float(r["value"])) < 0.5,
        "used": "confirmed_value",
        "message": result.get("message"),
    }


@tool
def model_h(dealer: str, vehicle_id: str) -> dict:
    """Model H: battery health today from the confirmed readings, with the model's age-and-mileage
    expectation and whether the car sits inside the training range."""
    m = _api()
    a = _actor(dealer)
    with Session(engine) as s:
        v = _vehicle(s, dealer, vehicle_id)
        h = m.assessment(s, v, a)
        now = _predicted(s, dealer, v).get("H") or {}
    age = _age(v, today())
    prior = health_model.estimate(age, v.get("miles"), v) if v.get("pack") != "replacement" else None
    domain = health_model.domain_check(v, age)
    last = h.get("last") or {}
    return {
        "model": "H",
        "version": registry.versions().get("H"),
        "range_level": 80,
        "interval": h.get("interval"),
        "forecast_today": {k: now[k] for k in ("estimate", "low", "high")} if now else None,
        "needs_measured_test": now.get("extra", {}).get("needs_measured_test"),
        "quality": h.get("quality"),
        "reading_dates": h.get("count"),
        "latest": {"value": last.get("value"), "date": last.get("date"), "source": last.get("source")} if last else None,
        "warnings": h.get("warnings", []),
        "expected_from_age_and_mileage": {"estimate": prior["estimate"], "interval": prior["interval"]} if prior else None,
        "inside_training_range": None if domain is None else domain["inside"],
        "domain_message": None if domain is None else domain["message"],
    }


@tool
def model_l(dealer: str, vehicle_id: str) -> dict:
    """Remaining life to each health threshold, with the chance of staying above 80% and 70%.
    `applied` says which method answered: "model_l" (version 2) once it passes the selection
    rule, until then "bayesian_line", the forecast in use today."""
    m = _api()
    a = _actor(dealer)
    with Session(engine) as s:
        v = _vehicle(s, dealer, vehicle_id)
        h = m.assessment(s, v, a)
        policy = m.current_policy(s, a)
        life = m.life(s, v, a, h, policy["reference_health"])
        chances = (_predicted(s, dealer, v).get("L") or {}).get("extra", {}).get("chances") or []
    return {
        "model": "L",
        "version": registry.versions().get("L"),
        "applied": "model_l" if in_use() else "bayesian_line",
        "tested_on": registry.life_test(),
        "chance_above_percent": [{"years": c["months"] // 12, **{k: _percent(x) for k, x in c["above"].items()}} for c in chances if c["months"] in (36, 60)],
        "status": life["status"],
        "reason": life["reason"],
        "annual_loss_pp": life.get("annual_loss_pp"),
        "thresholds": [
            {
                "percent": t["percent"],
                "label": t["label"],
                "state": t["state"],
                "years_range": None if not t["months_range"] else [_years(x) for x in t["months_range"]],
                "miles_range": t["miles_range"],
                "open_ended": t["open_ended"],
                "beyond_horizon": t["beyond_horizon"],
            }
            for t in life["thresholds"]
        ],
    }


@tool
def model_p(dealer: str, vehicle_id: str) -> dict:
    """Suggested offer: the pack's forecast health against a typical car, with one health
    point priced by Model P when it is in use, otherwise by the dealer pricing rule.
    `applied` and `price_model_reason` say which and why."""
    m = _api()
    a = _actor(dealer)
    with Session(engine) as s:
        v = _vehicle(s, dealer, vehicle_id)
        h = m.assessment(s, v, a)
        policy = m.current_policy(s, a)
        rec = m.appraisal(h, v["base"], v["included"], policy, m._pricing(s, v, a, h, policy))
    pricing = rec.get("pricing") or {}
    interval = rec.get("interval")
    return {
        "model": "P",
        "version": registry.versions().get("P"),
        "applied": (pricing.get("price_model") or {}).get("applied", "rule"),
        "price_model_reason": (pricing.get("price_model") or {}).get("reason"),
        "range_level": 90,
        "starting_value": v["base"],
        "battery_included": v["included"],
        "adjustment": rec.get("adjustment"),
        "reserve": rec.get("reserve"),
        "interval": interval,
        "draft_offer": round(sum(interval) / 2) if interval else None,
        "reason": rec.get("reason"),
        "policy_version": policy["version"],
        "horizon_years": pricing.get("horizon_years"),
        "health_at_horizon": [round(x) for x in pricing["health_at_horizon"]] if pricing.get("health_at_horizon") else None,
        "typical_at_horizon": pricing.get("typical_at_horizon"),
        "per_point": pricing.get("per_point"),
        "rate": pricing.get("rate"),
        "uncapped": rec.get("uncapped"),
        "replacement": None if not pricing.get("replacement") else {
            "below_percent_health": pricing["replacement"]["below"],
            "chance_percent": _percent(pricing["replacement"]["chance"]),
            "typical_chance_percent": _percent(pricing["replacement"]["typical_chance"]),
            **{k: pricing["replacement"][k] for k in ("pack_cost", "warranty_months", "amount")},
        },
    }


TOOLS = [vehicle_record, decode_vin, tekion_record, confirmed_readings, read_screen, model_h, model_l, model_p]
