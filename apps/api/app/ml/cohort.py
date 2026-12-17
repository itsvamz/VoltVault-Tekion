"""Cohort fade model with partial pooling ("Network estimate"). Pure Python.

A cohort is make, model, model year and pack size. Its fade rate (health points a year) is learned
from every sharing dealer's readings. One car then gets

    rate = w x own rate + (1 - w) x cohort rate,   w = own precision / (own + cohort precision)

Own precision is the sum over the car's readings of t^2 / noise^2, with t the car's age at the
reading; cohort precision is 1 / spread^2. At one age t this is the same as weighing 1 / noise^2
of a reading against 1 / (t x spread)^2, the cohort's spread in health points at that age. With no
readings w is 0 and the car gets the cohort's line and spread.

Distance: a cohort learns the loss left over after Model H's distance effect, and each car adds back
the effect of its own miles a year. Without this a cohort's average was worse than Model H for a car
with no reading, because it ignored how far that car had driven (docs/finals/PROOFS.md, section 4).

Small groups: a cohort with fewer than 30 cars uses its make, and a make with fewer than 30 uses
Model H, the global model in use. `level` says which one was used.

Every line starts from Model H's intercept for the pack size, so cohorts differ only in rate.
Ranges: split conformal. The half-width is a factor, found on cars kept out of the fit, times the
model's own spread."""

import json
import math
from functools import lru_cache
from pathlib import Path

from .. import health_model
from ..network.contracts import ASSUMED_NOISE

PARAMS = Path(__file__).resolve().parents[1] / "data" / "cohort_model.json"
MIN_CARS = 30
MIN_AGE = 0.5  # years; before that a reading says nothing about the rate
ALPHA = 0.2
MIN_SPREAD = 0.05


def noise_of(source):
    """(bias, noise sd) of one reading source."""
    if source == "dashboard":
        return health_model.reading_correction()
    return 0.0, ASSUMED_NOISE[source]


def band_of(kwh):
    return None if not kwh else 0 if kwh < 40 else 1 if kwh < 60 else 2 if kwh < 80 else 3


def start_of(kwh):
    """Model H's intercept for this pack size: health when the car was new."""
    b0, _, _, b_band = health_model.model()["linear"]["coef"]
    band = band_of(kwh)
    return b0 + b_band * (1.6 if band is None else band)


def distance_loss(km_per_year):
    """Points a year lost to distance, from Model H's coefficient (learned on real cars)."""
    return -health_model.model()["linear"]["coef"][2] * km_per_year / 10000


def cohort_key(make, model, year, kwh):
    return f"{make}|{model}|{year}|{float(kwh):g}" if kwh else f"{make}|{model}|{year}|"


def own_rate(readings, start):
    """(rate, precision) from a car's own readings: [(age in years, health, source)]. Points lost
    a year, by weighted least squares through `start`. (None, 0) when nothing can be said."""
    top = bottom = 0.0
    for age, health, source in readings:
        if age < MIN_AGE:
            continue
        bias, sd = noise_of(source)
        w = 1 / sd**2
        top += w * age * (start - (health - bias))
        bottom += w * age * age
    return (top / bottom, bottom) if bottom else (None, 0.0)


def pool(rate, precision, mean, spread):
    """Partial pooling. Returns (rate, weight on the car's own readings, sd of the pooled rate)."""
    prior = 1 / max(spread, MIN_SPREAD) ** 2
    if rate is None or precision <= 0:
        return mean, 0.0, max(spread, MIN_SPREAD)
    w = precision / (precision + prior)
    return w * rate + (1 - w) * mean, w, (precision + prior) ** -0.5


def group(rates):
    """Mean and between-car spread of a group's rates, [(rate, precision)], by the method of
    moments (DerSimonian and Laird): the noise of the readings is taken out of the spread."""
    n = len(rates)
    ws = [p for _, p in rates]
    mean = sum(r * p for r, p in rates) / sum(ws)
    q = sum(p * (r - mean) ** 2 for r, p in rates)
    c = sum(ws) - sum(w * w for w in ws) / sum(ws)
    between = max(0.0, (q - (n - 1)) / c) if n > 1 and c > 0 else 0.0
    w2 = [1 / (1 / p + between) for _, p in rates]
    mean = sum(w * r for w, (r, _) in zip(w2, rates)) / sum(w2)
    return {"rate": mean, "spread": max(between**0.5, MIN_SPREAD), "se": sum(w2) ** -0.5, "cars": n}


def fit(cars):
    """Group rates from cars: {make, model, year, kwh, km_per_year, readings: [(age, health, source)]}.
    A group's rate leaves distance out; predict() adds it back for each car."""
    cohorts, makes = {}, {}
    used = readings = 0
    for car in cars:
        rate, precision = own_rate(car["readings"], start_of(car["kwh"]))
        if rate is None:
            continue
        rate -= distance_loss(car["km_per_year"])
        used += 1
        readings += len(car["readings"])
        cohorts.setdefault(cohort_key(car["make"], car["model"], car["year"], car["kwh"]), []).append((rate, precision))
        makes.setdefault(car["make"], []).append((rate, precision))
    return {
        "cohorts": {k: group(v) for k, v in sorted(cohorts.items())},
        "makes": {k: group(v) for k, v in sorted(makes.items())},
        "cars": used,
        "readings": readings,
        "factor": 1.2816,
    }


def lookup(params, make, model, year, kwh):
    """(level, group) for a car, following the small-group rule. ("global", None) is Model H."""
    if params:
        g = params["cohorts"].get(cohort_key(make, model, year, kwh))
        if g and g["cars"] >= MIN_CARS:
            return "cohort", g
        g = params["makes"].get(make)
        if g and g["cars"] >= MIN_CARS:
            return "make", g
    return "global", None


def predict(params, car, age):
    """Health at `age`, with its 80% range, for a car with a cohort or a make. None otherwise."""
    level, g = lookup(params, car["make"], car["model"], car["year"], car["kwh"])
    if g is None:
        return None
    start = start_of(car["kwh"])
    rate, precision = own_rate(car["readings"], start)
    expected = g["rate"] + distance_loss(car["km_per_year"])
    pooled, w, sd = pool(rate, precision, expected, g["spread"])
    half = params["factor"] * math.hypot(sd * age, health_model.START_SD)
    mid = start - pooled * age
    return {
        "level": level, "cars": g["cars"], "cohort_rate": expected, "spread": g["spread"], "own_rate": rate,
        "rate": pooled, "rate_sd": sd, "weight": w, "start": start, "health": mid, "low": mid - half, "high": mid + half,
    }


def conformal_factor(scores, alpha=ALPHA):
    """The split conformal quantile of |miss| / spread over cars kept out of the fit."""
    s = sorted(scores)
    return s[min(len(s), math.ceil((len(s) + 1) * (1 - alpha))) - 1]


def calibrate(params, cases):
    """Set the range factor from held-out cases: (car without the hidden reading, age, health, source).
    The hidden reading's own noise is part of the miss, so a lab test makes the fairest target."""
    scores = []
    for car, age, health, source in cases:
        p = predict(dict(params, factor=1.0), car, age)
        if p:
            bias, _ = noise_of(source)
            scores.append(abs(health - bias - p["health"]) / (p["high"] - p["health"]))
    if scores:
        params["factor"] = conformal_factor(scores)
    params["calibration_cars"] = len(scores)
    return params


@lru_cache(maxsize=1)
def load():
    return json.loads(PARAMS.read_text()) if PARAMS.exists() else None


def curve(params, car, until=10):
    """The line by age, for a chart."""
    out = []
    for i in range(0, until * 2 + 1):
        p = predict(params, car, i / 2)
        out.append({"age": i / 2, "mean": round(min(100, p["health"]), 1), "low": round(max(0, p["low"]), 1), "high": round(min(100, p["high"]), 1)})
    return out


def network_estimate(vehicle, readings, age, params=None):
    """The "Network estimate" card: health now by the network, which level it used, and Model L's
    years to 80% started from it. Shown beside the estimate in use; it never replaces it.

    `readings` are the car's own eligible ones: [(age, health, source)]."""
    from ..circularity import capacity
    from . import model_l

    params = params if params is not None else load()
    if age is None or vehicle.get("miles") is None or vehicle.get("pack") == "replacement":
        return {"status": "unavailable", "reason": "Needs the original pack, its age and the mileage"}
    cap = capacity(vehicle)
    kwh = vehicle.get("pack_kwh") or (sum(cap) / 2 if cap else None)
    car = {"make": vehicle.get("make"), "model": vehicle.get("model"), "year": vehicle.get("year"), "kwh": kwh, "readings": readings,
           "km_per_year": vehicle["miles"] * health_model.KM_PER_MILE / max(age, 0.5)}
    p = predict(params, car, age) if params else None
    if p:
        synthetic = bool(params.get("synthetic"))
        source = {"level": p["level"], "cars": p["cars"], "synthetic": synthetic}
        prior_rate, prior_sd = p["cohort_rate"], p["spread"]
        health, low, high, rate, weight = p["health"], p["low"], p["high"], p["rate"], p["weight"]
    else:
        prior = health_model.car_prior(vehicle, age)
        if prior is None:
            return {"status": "unavailable", "reason": "Outside the range of cars the model was trained on"}
        prior_rate, prior_sd = -prior["slope"], prior["slope_sd"]
        own, precision = own_rate(readings, prior["start"])
        rate, weight, sd = pool(own, precision, prior_rate, prior_sd)
        health = prior["start"] - rate * age
        shrink = sd / max(prior_sd, MIN_SPREAD)
        # As for a cohort, the spread of health when new stays in however many readings there are.
        half = math.hypot(prior["estimate_now"]["half_width"] * shrink, 1.2816 * health_model.START_SD)
        low, high = health - half, health + half
        m = health_model.model()
        source = {"level": "global", "cars": m["split"]["train"], "synthetic": False}
    clamp = lambda x: round(max(0.0, min(100.0, x)), 1)  # noqa: E731
    life = None
    lp = model_l.load()
    if lp:
        lp = dict(lp, rate_prior={"mean": -rate, "sd": max(prior_sd * (1 - weight) ** 0.5, MIN_SPREAD)})
        out = model_l.remaining_life([], {"health": health, "health_sd": (high - low) / 2 / model_l.Z80, "t": age}, lp)
        life = next({"years": t["years"], "range": t["years_range"]} for t in out["thresholds"] if t["percent"] == 80)
    return {
        "status": "ready", **source, "estimate": clamp(health), "interval": [clamp(low), clamp(high)], "annual_loss": round(rate, 2),
        "group_loss": round(prior_rate, 2), "own_weight": round(weight, 2), "readings": len([r for r in readings if r[0] >= MIN_AGE]),
        "years_to_80": life, "min_cars": MIN_CARS,
    }
