"""Battery circularity planner: Bayesian decisions about each pack's next life.

Works from the forecast's posterior over a pack's capacity trend (fleet prior updated by
confirmed readings). For every pack it:
  1. gives the probability of each route over the next ownership horizon,
  2. measures how much one more diagnostic reading would firm up that decision
     (preposterior value of information), so technicians test the packs where
     evidence changes outcomes,
  3. projects when the fleet's packs reach the second-life window, so the dealer
     can line up storage or recycling partners,
  4. sizes the manufacturing emissions embodied in packs kept in use.

Recommendations only: a person decides each vehicle's disposition.
Pure Python and deterministic, like the rest of the assessment engine.
"""

from statistics import NormalDist

from .domain import ALLOWANCE
from .forecast import fit

METHOD = "circularity-v1"
HORIZON_YEARS = 3  # a typical next-owner period for a used EV
RETAIL_LEVEL = 80  # retail confidence threshold used across the app
SECOND_LIFE_LEVEL = 70  # packs are generally retired from vehicle use at 70-80% capacity
CONFIDENT = 0.8
WORTH_MEASURING = 0.05  # one reading must add at least 5 points of decision confidence
PIPELINE_YEARS = 10

ROUTES = {
    "keep": "Retail: keep on the road",
    "disclose": "Retail with battery disclosure",
    "second_life": "Plan a second-life route",
}

SHORT = {"keep": "retail", "disclose": "retail with disclosure", "second_life": "a second-life route"}

# Nominal pack capacity (kWh) by model; a range where the trim decides the pack.
CAPACITY = {
    ("Chevrolet", "Bolt EV"): (65.0, 65.0),
    ("Chevrolet", "Bolt EUV"): (65.0, 65.0),
    ("Ford", "Mustang Mach-E", 2023): (70.0, 91.0),
    ("Ford", "Mustang Mach-E", 2024): (72.0, 91.0),
    ("Hyundai", "Ioniq 5"): (58.0, 77.4),
}
# Battery manufacturing emissions, kg CO2e per kWh of capacity (IVL 2019).
EMBODIED = (61.0, 106.0)

SOURCES = [
    {
        "label": "Battery manufacturing emissions: 61-106 kg CO2e/kWh (IVL Swedish Environmental Research Institute, 2019)",
        "url": "https://ivl.se/appresource/5.3caf9fbe174fee4974b8e17/12.19b39e311838a550c3c3031d/accept",
    },
    {
        "label": "EV packs are generally retired from vehicle use at 70-80% capacity and can serve stationary storage (NREL)",
        "url": "https://nrel.gov/docs/fy23osti/82683.pdf",
    },
    {
        "label": "Fleet prior: Geotab EV battery health study, 2.3%/yr average loss",
        "url": "https://www.geotab.com/press-release/ev-battery-health-degradation-fast-charging-study/",
    },
]

_N = NormalDist()
# Deterministic quadrature over the predictive distribution of one new reading.
_QUANTILES = [_N.inv_cdf((i + 0.5) / 24) for i in range(24)]


def capacity(v):
    return CAPACITY.get((v.get("make"), v.get("model"), v.get("year"))) or CAPACITY.get(
        (v.get("make"), v.get("model"))
    )


def _trend(mean, cov, t):
    """Mean and sd of the pack's true capacity trend at age t (no reading scatter)."""
    var = cov[0][0] + 2 * t * cov[0][1] + t * t * cov[1][1]
    return mean[0] + mean[1] * t, max(var, 1e-9) ** 0.5


def _route_probs(mean, cov, t):
    m, s = _trend(mean, cov, t)
    above80 = 1 - _N.cdf((RETAIL_LEVEL - m) / s)
    above70 = 1 - _N.cdf((SECOND_LIFE_LEVEL - m) / s)
    return {"keep": above80, "disclose": max(0.0, above70 - above80), "second_life": 1 - above70}


def _solve(precision, info):
    l11, l12, l22 = precision
    det = l11 * l22 - l12 * l12
    cov = [[l22 / det, -l12 / det], [-l12 / det, l11 / det]]
    mean = (cov[0][0] * info[0] + cov[0][1] * info[1], cov[1][0] * info[0] + cov[1][1] * info[1])
    return mean, cov


def _value_of_reading(f, horizon, current):
    """Expected gain in decision confidence, and chance the route changes, from one more
    OEM diagnostic reading taken today."""
    now = f["now"]
    sigma2 = (ALLOWANCE.get("OEM diagnostic tool", 4) / 2) ** 2 + f["noise"] ** 2
    m, s = _trend(f["mean"], f["cov"], now)
    spread = (s * s + sigma2) ** 0.5
    w = 1 / sigma2
    l11, l12, l22 = f["precision"]
    e1, e2 = f["info"]
    route = max(current, key=current.get)
    gain = flips = 0.0
    for z in _QUANTILES:
        y = m + z * spread
        mean, cov = _solve((l11 + w, l12 + w * now, l22 + w * now * now), (e1 + w * y, e2 + w * y * now))
        after = _route_probs(mean, cov, horizon)
        gain += max(after.values())
        flips += max(after, key=after.get) != route
    n = len(_QUANTILES)
    return max(0.0, gain / n - current[route]), flips / n


def plan(v, readings, assessment, events, today):
    cap = capacity(v)
    f = fit(v, readings, assessment, events, today)
    base = {
        "id": v["id"],
        "stock": v.get("stock"),
        "year": v.get("year"),
        "make": v.get("make"),
        "model": v.get("model"),
        "capacity_kwh": list(cap) if cap else None,
    }
    if f is None:
        return dict(
            base,
            route=None,
            status="measure",
            label="Measure first",
            confident=False,
            reason="Pack age is unknown, so the route cannot be estimated. A dated reading fixes this.",
            value_of_reading=1.0,
            route_change_chance=None,
        )
    horizon = f["now"] + HORIZON_YEARS
    probs = _route_probs(f["mean"], f["cov"], horizon)
    route = max(probs, key=probs.get)
    # Same-day readings count once in the forecast, so a second reading today adds nothing.
    measured_today = any(d == str(today) for *_, d in f["obs"])
    gain, flips = (0.0, 0.0) if measured_today else _value_of_reading(f, horizon, probs)
    health, health_sd = _trend(f["mean"], f["cov"], f["now"])
    at_horizon, _ = _trend(f["mean"], f["cov"], horizon)
    confident = probs[route] >= CONFIDENT
    status = "confident" if confident else "measure" if gain >= WORTH_MEASURING else "borderline"
    # Year the expected trend reaches the second-life window (None if beyond 20 years).
    slope = f["mean"][1]
    years_to_window = (SECOND_LIFE_LEVEL - health) / slope if slope < 0 and health > SECOND_LIFE_LEVEL else None
    out = dict(
        base,
        route=route,
        label={"confident": ROUTES[route], "measure": "Measure first", "borderline": "Borderline"}[status],
        status=status,
        likely=ROUTES[route],
        confident=confident,
        probabilities={k: round(p, 3) for k, p in probs.items()},
        confidence=round(probs[route], 3),
        health_now=round(health, 1),
        health_at_horizon=round(at_horizon, 1),
        readings_used=len(f["obs"]),
        years_to_second_life=round(years_to_window, 1) if years_to_window is not None and years_to_window <= 20 else None,
        value_of_reading=round(gain, 3),
        route_change_chance=round(flips, 3),
        reason={
            "confident": f"{round(probs[route] * 100)}% likely to suit {SHORT[route]} over the next {HORIZON_YEARS} years",
            "measure": f"Leaning {SHORT[route]} ({round(probs[route] * 100)}%), but evidence is thin: "
            f"one diagnostic reading adds about {round(gain * 100)} points of confidence",
            "borderline": f"Leaning {SHORT[route]} ({round(probs[route] * 100)}%). The pack sits near a "
            "threshold; readings over the coming months will settle it more than one reading today",
        }[status],
        _fit=f,
    )
    if cap:
        out["kwh_in_use"] = [round(cap[0] * health / 100, 1), round(cap[1] * health / 100, 1)]
        out["embodied_t_co2e"] = [round(cap[0] * EMBODIED[0] / 1000, 1), round(cap[1] * EMBODIED[1] / 1000, 1)]
    return out


def _pipeline(items, start_year):
    """Expected nominal capacity (MWh) entering the second-life window, cumulative by year,
    with an 80% band from the per-pack crossing probabilities."""
    rows = []
    z = 1.2816
    for k in range(1, PIPELINE_YEARS + 1):
        expected = var = packs = 0.0
        for it in items:
            f, cap = it.get("_fit"), it.get("capacity_kwh")
            if not f or not cap:
                continue
            mid = (cap[0] + cap[1]) / 2 / 1000
            m, s = _trend(f["mean"], f["cov"], f["now"] + k)
            p = _N.cdf((SECOND_LIFE_LEVEL - m) / s)
            expected += p * mid
            var += p * (1 - p) * mid * mid
            packs += p
        sd = var**0.5
        rows.append({
            "year": start_year + k,
            "mwh": round(expected, 2),
            "low": round(max(0.0, expected - z * sd), 2),
            "high": round(expected + z * sd, 2),
            "packs": round(packs, 1),
        })
    return rows


def fleet(items, today):
    planned = [i for i in items if i.get("route")]
    counts = {k: sum(1 for i in planned if i["confident"] and i["route"] == k) for k in ROUTES}
    counts["measure_first"] = sum(1 for i in items if i["status"] == "measure")
    counts["borderline"] = sum(1 for i in items if i["status"] == "borderline")
    in_use = [i for i in items if i.get("kwh_in_use") and i.get("route") in ("keep", "disclose")]
    queue = sorted(
        (i for i in items if i["status"] == "measure"),
        key=lambda i: (-(i["value_of_reading"]), i["id"]),
    )[:5]
    summary = {
        "method": METHOD,
        "as_of": str(today),
        "horizon_years": HORIZON_YEARS,
        "thresholds": {"retail": RETAIL_LEVEL, "second_life": SECOND_LIFE_LEVEL},
        "counts": counts,
        "packs": len(items),
        "mwh_in_use": [
            round(sum(i["kwh_in_use"][0] for i in in_use) / 1000, 2),
            round(sum(i["kwh_in_use"][1] for i in in_use) / 1000, 2),
        ],
        "embodied_t_co2e_in_use": [
            round(sum(i["embodied_t_co2e"][0] for i in in_use), 1),
            round(sum(i["embodied_t_co2e"][1] for i in in_use), 1),
        ],
        "measure_next": [i["id"] for i in queue],
        "pipeline": _pipeline(items, today.year),
        "sources": SOURCES,
        "disclaimer": "Recommendations from a statistical model, not disposition decisions. Capacities are nominal "
        "manufacturer figures (trim not confirmed). Embodied emissions are the manufacturing footprint of packs kept "
        "in use, not a claim of avoided emissions.",
    }
    for i in items:
        i.pop("_fit", None)
    return summary
