"""Battery-aware trade-in pricing: forecast health over the next owner's horizon, priced
by this model's pack size.

A starting appraisal (book or market value for the year, model and mileage) already
assumes a typical battery for a car of that age. So the battery adjustment prices only
the difference between this pack and a typical one:

    adjustment = (this pack's health in N years - a typical pack's health at the same
                  vehicle age) x value of one point of capacity

* This pack's health in N years comes from the Bayesian forecast (fleet prior updated by
  this pack's confirmed readings), as a 90% range, so thin evidence gives a wide offer.
  Money decisions care about the low tail, so pricing uses 90% while health and life
  displays stay at 80% (TECH_PLAN rule 10).
* A typical pack follows the same published fleet prior the forecast starts from.
* One point of capacity is worth 1% of the pack's replacement cost: nominal capacity
  (kWh) x the dealer's pack replacement cost per kWh, with an optional per-model
  override. BNEF's pack price is a lower bound on what a buyer would pay.

Pure Python and deterministic. An illustrative dealer policy, not a market valuation.
"""

from datetime import date

from .circularity import HORIZON_YEARS, capacity
from .forecast import PRIOR, _band

METHOD = "forecast-pricing-v2"
Z90 = 1.645  # two-sided 90% range for pricing (TECH_PLAN rule 10)
PRICING_COVERAGE = 0.9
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
    key = f"{vehicle.get('make', '')} {vehicle.get('model', '')}".strip().lower()
    for name, cost in (policy.get("pack_cost_overrides") or {}).items():
        if name.strip().lower() == key and cost:
            return float(cost), True
    return float(policy["pack_cost_per_kwh"]), False


def battery_pricing(vehicle, fit, policy, today, calibration=None):
    """Inputs for appraisal(); None when the policy or the evidence cannot support it.

    A calibrated market value (calibration.py, from the dealer's own EV sales) replaces
    the pack-cost rate; anything less than "calibrated" leaves the policy rate in place.
    """
    market = calibration if calibration and calibration.get("status") == "calibrated" else None
    if fit is None or not (policy.get("pack_cost_per_kwh") or market):
        return None
    age = _vehicle_age(vehicle, today)
    if age is None:
        return None
    cap = capacity(vehicle)
    source = PACK_COST_SOURCE
    if market:
        per_point = market["per_point"]
        basis = f"market value from {market['sales']} of this dealer's EV sales, 80% range ${market['interval'][0]:,}–${market['interval'][1]:,} a point"
        source = {"label": "Dealer sales calibration (" + market["method"] + ")", "url": None}
    elif cap:
        kwh = (cap[0] + cap[1]) / 2
        cost, override = pack_cost(vehicle, policy)
        per_point = kwh * cost / 100
        basis = f"{kwh:g} kWh nominal pack x ${cost:g}/kWh" + (" (dealer override for this model)" if override else "")
    else:
        per_point = policy["dollars_per_point"]
        basis = "pack size unknown, so the flat policy rate applies"
    mean, sd = _band(fit["mean"], fit["cov"], fit["now"] + HORIZON_YEARS)
    # "Typical" is what the starting value already assumes: for the health model, a car of
    # this age and mileage; otherwise the fleet average for the age.
    line = fit.get("prior") or PRIOR
    typical = line["start"] + line["slope"] * (age + HORIZON_YEARS)
    return {
        "method": METHOD,
        "horizon_years": HORIZON_YEARS,
        "health_at_horizon": [round(mean - Z90 * sd, 1), round(mean + Z90 * sd, 1)],
        "coverage": PRICING_COVERAGE,
        "expected_at_horizon": round(mean, 1),
        "typical_at_horizon": round(typical, 1),
        "per_point": round(per_point),
        "per_point_basis": basis,
        "capacity_kwh": list(cap) if cap else None,
        "source": source,
        "rate": "market" if market else ("pack_cost" if cap else "flat"),
    }
