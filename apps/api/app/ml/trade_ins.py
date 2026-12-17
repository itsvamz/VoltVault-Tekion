"""Model P training rows: Tekion trade-ins joined to battery health (Turn 8).

Reads the clean tables written by the platform worker (Turn 6), only for dealers with an
active pooled-training consent (governance.training_rows). One row per trade-in deal
(a deal with a trade-in ACV):

- the traded car: trade-in year, make, model and odometer from the deal, else the
  vehicles table and the latest odometer value in the 90 days before the trade. A later
  value is never used;
- only a car known to be electric. A deal is stored when either car in it is electric, so a
  petrol car traded in for an EV has a deal too. The clean tables hold electric cars only, so
  a trade-in found in none of them is skipped;
- targets: ACV at trade-in (primary), the later wholesale or auction price (alternative),
  and retail price minus reconditioning (cross-check only);
- health at trade-in: the latest confirmed battery test in the MEASURE_WINDOW_DAYS up to the
  trade date ("measured"). Only an independent test or a measured capacity on the original
  pack counts, and never one made after the trade. Otherwise Model H's estimate, with its range turned into
  an error sd ("estimated", corrected for errors-in-variables in training);
- synthetic: true if the deal came from the sandbox or any synthetic source. Synthetic
  rows may exercise the pipeline but never count towards the thresholds or performance.

Pure Python.
"""

from datetime import date

from ..domain import ALLOWANCE
from .. import health_model
from ..measurement import day as _d, first_swaps, is_label, km_on, on_original_pack

MEASURE_WINDOW_DAYS = 90
TOOL_SD = ALLOWANCE["OEM diagnostic tool"] / 2  # a diagnostic tool reading's own noise
KM_PER_MILE = 1.609344
Z80 = 1.2816


def assemble(deals, vehicles, readings, odometers, visits=()):
    """Pure join of clean rows (dicts) into trade-in rows. Returns (rows, skipped)."""
    veh = {(v["dealer_id"], v["vin"]): v for v in vehicles}
    odo = {}
    for o in odometers:
        odo.setdefault((o["dealer_id"], o["vin"]), []).append(o)
    swaps = first_swaps(visits, key=lambda x: (x["dealer_id"], x["vin"]))
    health = {}
    for r in readings:
        if not is_label(r.get("method")) or not on_original_pack(r, swaps.get((r["dealer_id"], r["vin"]))):
            continue
        if r.get("state") == "confirmed" and r.get("measurement") == "health" and r.get("value") is not None:
            health.setdefault((r["dealer_id"], r["vin"]), []).append(r)
    disposals = {}
    for d in deals:
        if d.get("deal_type") in ("retail", "wholesale") and d.get("vin") and d.get("sale_price"):
            disposals.setdefault((d["dealer_id"], d["vin"]), []).append(d)

    electric = {(r["dealer_id"], r["vin"]) for rows in (vehicles, readings, odometers, visits) for r in rows}

    rows, skipped = [], []

    def skip(d, reason):
        skipped.append({"dealer_id": d["dealer_id"], "deal_id": d["deal_id"], "synthetic": bool(d.get("synthetic")), "reason": reason})

    for d in deals:
        if d.get("trade_acv") is None:
            continue
        dealer = d["dealer_id"]
        vin = d.get("trade_vin") or (d.get("vin") if d.get("deal_type") == "trade_in" else None)
        when = _d(d.get("date"))
        if not vin or not when:
            skip(d, "No trade-in VIN or date")
            continue
        if d.get("trade_vin") and (dealer, vin) not in electric:
            skip(d, "The trade-in is not on record as an electric car")
            continue
        v = veh.get((dealer, vin), {})
        year = d.get("trade_year") or v.get("year")
        make = d.get("trade_make") or v.get("make")
        model = d.get("trade_model") or v.get("model")
        km = d.get("trade_odometer_km")
        if km is None:
            km = km_on(odo.get((dealer, vin), []), when)
        if not (year and make and model) or km is None:
            skip(d, "Trade-in year, model or odometer missing")
            continue
        start = _d(v.get("in_service")) or date(int(year), 7, 1)
        age = max(0.0, (when - start).days / 365.25)
        miles = km / KM_PER_MILE
        near = [r for r in health.get((dealer, vin), []) if _d(r["date"]) and 0 <= (when - _d(r["date"])).days <= MEASURE_WINDOW_DAYS]
        synthetic = bool(d.get("synthetic"))
        if near:
            r = max(near, key=lambda r: r["date"])
            h, sd, source, measured, method = float(r["value"]), TOOL_SD, "reading", True, r["method"]
            synthetic = synthetic or bool(r.get("synthetic"))
        else:
            est = health_model.estimate(age, miles, {"make": make, "model": model, "year": year})
            h, sd, source, measured, method = est["estimate"], est["half_width"] / Z80, "model_h", False, "model_estimate"
        later = sorted(
            (x for x in disposals.get((dealer, vin), []) if _d(x["date"]) and _d(x["date"]) >= when),
            key=lambda x: x["date"],
        )
        out = later[0] if later else None
        recon = d.get("recon_cost")
        rows.append({
            "dealer": dealer, "region": dealer, "trade_id": d["deal_id"], "vin": vin, "date": when.isoformat(),
            "year": int(year), "model": f"{make} {model}", "make": make, "model_name": model, "age_years": round(age, 3), "miles": round(miles),
            "pack_kwh": v.get("pack_kwh"),
            "acv": float(d["trade_acv"]), "allowance": d.get("trade_allowance"), "recon_cost": recon,
            "disposal_channel": out["deal_type"] if out else None, "disposal_date": out["date"] if out else None,
            "wholesale_price": float(out["sale_price"]) if out and out["deal_type"] == "wholesale" else None,
            "retail_minus_recon": float(out["sale_price"]) - float(recon or 0) if out and out["deal_type"] == "retail" else None,
            "health": h, "health_sd": round(sd, 3), "health_source": source, "health_method": method, "measured": measured,
            "synthetic": synthetic,
        })
    rows.sort(key=lambda r: (r["date"], r["trade_id"]))
    return rows, skipped


def load(scope="pooled_training", dealer=None):
    """Trade-in rows from the clean tables, consent-filtered. Returns (rows, skipped)."""
    from ..platform import governance

    tables = {t: governance.training_rows(t, scope=scope, dealer=dealer) for t in ("deals", "vehicles", "battery_readings", "odometer_events", "service_visits")}
    return assemble(tables["deals"], tables["vehicles"], tables["battery_readings"], tables["odometer_events"], tables["service_visits"])


def progress(scope="pooled_training", dealer=None):
    """The Tekion card's counter: real measured trade-ins against the thresholds."""
    from .hedonic import gate

    rows, _ = load(scope, dealer)
    g = gate(rows)
    g["trade_ins"] = len([r for r in rows if not r["synthetic"]])
    g["synthetic_trade_ins"] = len([r for r in rows if r["synthetic"]])
    return g
