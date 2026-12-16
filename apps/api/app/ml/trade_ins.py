"""Model P training rows: Tekion trade-ins joined to battery health (Turn 8).

Reads the clean tables written by the platform worker (Turn 6), only for dealers with an
active pooled-training consent (governance.training_rows). One row per trade-in deal
(a deal with a trade-in ACV):

- the traded car: trade-in year, make, model and odometer from the deal, else the
  vehicles table and the latest odometer event on or before the trade date;
- targets: ACV at trade-in (primary), the later wholesale or auction price (alternative),
  and retail price minus reconditioning (cross-check only);
- health at trade-in: the nearest confirmed health reading within MEASURE_WINDOW_DAYS of
  the trade date ("measured"); otherwise Model H's estimate, with its range turned into
  an error sd ("estimated", corrected for errors-in-variables in training);
- synthetic: true if the deal came from the sandbox or any synthetic source. Synthetic
  rows may exercise the pipeline but never count towards the thresholds or performance.

Pure Python.
"""

from datetime import date

from ..domain import ALLOWANCE
from .. import health_model

MEASURE_WINDOW_DAYS = 90
TOOL_SD = ALLOWANCE["OEM diagnostic tool"] / 2  # a diagnostic tool reading's own noise
KM_PER_MILE = 1.609344
Z80 = 1.2816


def _d(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def assemble(deals, vehicles, readings, odometers):
    """Pure join of clean rows (dicts) into trade-in rows. Returns (rows, skipped)."""
    veh = {(v["dealer_id"], v["vin"]): v for v in vehicles}
    odo = {}
    for o in odometers:
        odo.setdefault((o["dealer_id"], o["vin"]), []).append(o)
    health = {}
    for r in readings:
        if r.get("state") == "confirmed" and r.get("measurement") == "health" and r.get("value") is not None:
            health.setdefault((r["dealer_id"], r["vin"]), []).append(r)
    disposals = {}
    for d in deals:
        if d.get("deal_type") in ("retail", "wholesale") and d.get("vin") and d.get("sale_price"):
            disposals.setdefault((d["dealer_id"], d["vin"]), []).append(d)

    rows, skipped = [], []
    for d in deals:
        if d.get("trade_acv") is None:
            continue
        dealer = d["dealer_id"]
        vin = d.get("trade_vin") or (d.get("vin") if d.get("deal_type") == "trade_in" else None)
        when = _d(d.get("date"))
        if not vin or not when:
            skipped.append({"deal_id": d["deal_id"], "reason": "No trade-in VIN or date"})
            continue
        v = veh.get((dealer, vin), {})
        year = d.get("trade_year") or v.get("year")
        make = d.get("trade_make") or v.get("make")
        model = d.get("trade_model") or v.get("model")
        km = d.get("trade_odometer_km")
        if km is None:
            past = [o for o in odo.get((dealer, vin), []) if _d(o["date"]) and _d(o["date"]) <= when]
            km = max(past, key=lambda o: o["date"])["km"] if past else v.get("odometer_km")
        if not (year and make and model) or km is None:
            skipped.append({"deal_id": d["deal_id"], "reason": "Trade-in year, model or odometer missing"})
            continue
        start = _d(v.get("in_service")) or date(int(year), 7, 1)
        age = max(0.0, (when - start).days / 365.25)
        miles = km / KM_PER_MILE
        near = [r for r in health.get((dealer, vin), []) if _d(r["date"]) and abs((_d(r["date"]) - when).days) <= MEASURE_WINDOW_DAYS]
        synthetic = bool(d.get("synthetic"))
        if near:
            r = min(near, key=lambda r: abs((_d(r["date"]) - when).days))
            h, sd, source, measured = float(r["value"]), TOOL_SD, "reading", True
            synthetic = synthetic or bool(r.get("synthetic"))
        else:
            est = health_model.estimate(age, miles, {"make": make, "model": model, "year": year})
            h, sd, source, measured = est["estimate"], est["half_width"] / Z80, "model_h", False
        later = sorted(
            (x for x in disposals.get((dealer, vin), []) if _d(x["date"]) and _d(x["date"]) >= when),
            key=lambda x: x["date"],
        )
        out = later[0] if later else None
        recon = d.get("recon_cost")
        rows.append({
            "dealer": dealer, "region": dealer, "trade_id": d["deal_id"], "vin": vin, "date": when.isoformat(),
            "year": int(year), "model": f"{make} {model}", "age_years": round(age, 3), "miles": round(miles),
            "pack_kwh": v.get("pack_kwh"),
            "acv": float(d["trade_acv"]), "allowance": d.get("trade_allowance"), "recon_cost": recon,
            "disposal_channel": out["deal_type"] if out else None, "disposal_date": out["date"] if out else None,
            "wholesale_price": float(out["sale_price"]) if out and out["deal_type"] == "wholesale" else None,
            "retail_minus_recon": float(out["sale_price"]) - float(recon or 0) if out and out["deal_type"] == "retail" else None,
            "health": h, "health_sd": round(sd, 3), "health_source": source, "measured": measured,
            "synthetic": synthetic,
        })
    rows.sort(key=lambda r: (r["date"], r["trade_id"]))
    return rows, skipped


def load(scope="pooled_training", dealer=None):
    """Trade-in rows from the clean tables, consent-filtered. Returns (rows, skipped)."""
    from ..platform import governance

    tables = {t: governance.training_rows(t, scope=scope, dealer=dealer) for t in ("deals", "vehicles", "battery_readings", "odometer_events")}
    return assemble(tables["deals"], tables["vehicles"], tables["battery_readings"], tables["odometer_events"])


def progress(scope="pooled_training", dealer=None):
    """The Tekion card's counter: real measured trade-ins against the thresholds."""
    from .hedonic import gate

    rows, _ = load(scope, dealer)
    g = gate(rows)
    g["trade_ins"] = len([r for r in rows if not r["synthetic"]])
    g["synthetic_trade_ins"] = len([r for r in rows if r["synthetic"]])
    return g
