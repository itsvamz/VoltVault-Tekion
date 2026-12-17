"""Battery-aware trade-in pricing: forecast health over the next owner's horizon, priced
by this model's pack size.

A starting appraisal (book or market value for the year, model and mileage) already
assumes a typical battery for a car of that age. So the battery adjustment prices only
the difference between this pack and a typical one:

    cost of a pack = capacity lost, down to 70%, x value of one point
                   + chance of falling below 70% within N years without warranty cover
                     x what a new pack costs beyond that lost capacity
    adjustment     = cost of a typical pack at the same vehicle age - cost of this pack

* This pack's health in N years comes from the Bayesian forecast (fleet prior updated by
  this pack's confirmed readings), as a 90% range, so thin evidence gives a wide offer.
  Money decisions care about the low tail, so pricing uses 90% while health and life
  displays stay at 80% (TECH_PLAN rule 10).
* A typical pack follows the same published fleet prior the forecast starts from.
* One point of capacity is worth 1% of the pack's replacement cost: nominal capacity
  (kWh) x the dealer's pack replacement cost per kWh, with an optional per-model
  override. BNEF's pack price is a lower bound on what a buyer would pay.

* The same loss is never priced twice: below 70% the pack is priced as replaced, so capacity
  stops counting there. A rate learned from real sales already contains the replacement risk,
  so nothing is added to it.
* Only a verified warranty counts as cover. The chance comes from the life model in use.

Pure Python and deterministic. An illustrative dealer policy, not a market valuation.
"""

from datetime import date

from .circularity import HORIZON_YEARS, capacity
from .forecast import MODEL_NOISE, PRIOR, _band, chance_below
from .warranty import coverage

METHOD = "forecast-pricing-v3"
BEFORE_RISK = "forecast-pricing-v2"  # decisions saved with this version had no replacement term
REPLACE_BELOW = 70  # % health: the warranty floor reference (domain.LIFE_REFERENCES)
Z90 = 1.645  # two-sided 90% range for pricing (TECH_PLAN rule 10)
PRICING_COVERAGE = 0.9
PACK_COST_USD = 108
PACK_COST_SOURCE = {
    "label": "BloombergNEF 2025 battery price survey: $108/kWh global average pack price",
    "url": "https://about.bnef.com/insights/clean-transport/lithium-ion-battery-pack-prices-fall-to-108-per-kilowatt-hour",
}


def _vehicle_age(vehicle, today):
    """Age of the car (not the pack): what a starting appraisal is priced against."""
    if vehicle.get("in_service"):
        start = date.fromisoformat(vehicle["in_service"])
    elif vehicle.get("year"):
        start = date(int(vehicle["year"]), 7, 1)
    else:
        return None
    return max(0.0, (today - start).days / 365.25)


def pack_cost(vehicle, policy):
    """Replacement cost per kWh for this car: a per-model override if the dealer set one,
    otherwise the policy value. Returns (cost, overridden)."""
    cost, overridden, _ = pack_cost_with_source(vehicle, policy)
    return cost, overridden


def pack_cost_with_source(vehicle, policy):
    """(cost, overridden, source). Each override stores where it comes from (a dealer
    service quote, for example); overrides saved before Turn 8 say the source is not recorded."""
    key = f"{vehicle.get('make', '')} {vehicle.get('model', '')}".strip().lower()
    sources = policy.get("pack_cost_sources") or {}
    for name, cost in (policy.get("pack_cost_overrides") or {}).items():
        if name.strip().lower() == key and cost:
            return float(cost), True, (sources.get(name) or "source not recorded").strip()
    return float(policy["pack_cost_per_kwh"]), False, None


def covered_months(vehicle, age, today):
    """(months of the next N years the battery warranty still runs, its capacity floor). (0, None)
    unless the rule, the owner's eligibility and the dates are all verified."""
    c = coverage(vehicle, today)
    if c["status"] != "Coverage headroom" or not c["rule"].get("capacity_threshold"):
        return 0, None
    months = c["time_remaining"] / 30.4375
    per_month = (vehicle.get("miles") or 0) / max(age, 0.5) / 12
    if per_month:
        months = min(months, c["miles_remaining"] / per_month)
    return min(int(months), 12 * HORIZON_YEARS), c["rule"]["capacity_threshold"]


def replacement(vehicle, fit, line, age, per_point, kwh_cost, today):
    """What the chance of an uncovered pack replacement adds, against a typical car."""
    horizon = 12 * HORIZON_YEARS
    months, floor = covered_months(vehicle, age, today)
    cov = line.get("cov", 0.0)
    typical = {"mean": (line["start"], line["slope"]), "cov": [[line["start_sd"] ** 2, cov], [cov, line["slope_sd"] ** 2]], "now": age, "noise": MODEL_NOISE}

    def uncovered(f):
        below = chance_below(f, REPLACE_BELOW, [horizon])[horizon]
        paid = chance_below(f, floor, [months])[months] if months else 0.0
        return max(0.0, below - paid)

    chance, usual = uncovered(fit), uncovered(typical)
    beyond = kwh_cost - (100 - REPLACE_BELOW) * per_point  # capacity lost down to 70% is priced already
    return {
        "below": REPLACE_BELOW,
        "chance": round(chance, 3),
        "typical_chance": round(usual, 3),
        "pack_cost": round(kwh_cost),
        "warranty_months": months,
        "amount": round((usual - chance) * beyond),
    }


def battery_pricing(vehicle, fit, policy, today, calibration=None, model_p=None, price_model=None, method=METHOD):
    """Inputs for appraisal(); None when the policy or the evidence cannot support it.

    Model P (ml/model_p.py), when `model_p` holds parameters that are in use, prices one
    health point for this car from measured trade-ins. Otherwise a calibrated market value
    (calibration.py, from the dealer's own EV sales) replaces the pack-cost rate, and
    anything less leaves the policy rate in place. `price_model` says which applied and
    why (model_p.status_line); callers store it so a decision reproduces exactly.
    """
    from .ml import model_p as mp

    use_p = model_p if mp.in_use(model_p) else None
    price_model = price_model or mp.status_line(use_p)
    market = calibration if calibration and calibration.get("status") == "calibrated" else None
    if fit is None or not (policy.get("pack_cost_per_kwh") or market or use_p):
        return None
    age = _vehicle_age(vehicle, today)
    if age is None:
        return None
    cap = capacity(vehicle)
    source = PACK_COST_SOURCE
    pack = None
    if use_p and vehicle.get("year"):
        r = mp.row(vehicle, today, fit["mean"][0] + fit["mean"][1] * fit["now"])
        per_point = mp.value_per_point(use_p, r)
        g = use_p.get("gate", {})
        basis = f"Model P ({use_p['version']}): value of one health point for this car, from {g.get('measured_trade_ins')} measured trade-ins"
        source = {"label": "Model P, hedonic trade-in value (" + use_p["version"] + ")", "url": None}
    elif market:
        per_point = market["per_point"]
        basis = f"market value from {market['sales']} of this dealer's EV sales, 80% range ${market['interval'][0]:,}–${market['interval'][1]:,} a point"
        source = {"label": "Dealer sales calibration (" + market["method"] + ")", "url": None}
    elif cap:
        kwh = (cap[0] + cap[1]) / 2
        cost, override, cost_source = pack_cost_with_source(vehicle, policy)
        pack = kwh * cost
        per_point = pack / 100
        basis = f"{kwh:g} kWh nominal pack x ${cost:g}/kWh" + (
            f" (dealer override for this model; source: {cost_source})" if override
            else ", a lower bound on what a buyer would pay" if cost == PACK_COST_USD and method != BEFORE_RISK else "")
    else:
        per_point = policy["dollars_per_point"]
        basis = "pack size unknown, so the flat policy rate applies"
    mean, sd = _band(fit["mean"], fit["cov"], fit["now"] + HORIZON_YEARS)
    # "Typical" is what the starting value already assumes: for the health model, a car of
    # this age and mileage; otherwise the fleet average for the age.
    line = fit.get("prior") or PRIOR
    typical = line["start"] + line["slope"] * (age + HORIZON_YEARS)
    risk = replacement(vehicle, fit, line, age, per_point, pack, today) if pack and method != BEFORE_RISK else None
    return {
        "method": method,
        "replacement": risk,
        "horizon_years": HORIZON_YEARS,
        "health_at_horizon": [round(mean - Z90 * sd, 1), round(mean + Z90 * sd, 1)],
        "coverage": PRICING_COVERAGE,
        "expected_at_horizon": round(mean, 1),
        "typical_at_horizon": round(typical, 1),
        "per_point": round(per_point),
        "per_point_basis": basis,
        "capacity_kwh": list(cap) if cap else None,
        "source": source,
        "rate": "model_p" if use_p and vehicle.get("year") else ("market" if market else ("pack_cost" if cap else "flat")),
        "price_model": price_model,
    }
