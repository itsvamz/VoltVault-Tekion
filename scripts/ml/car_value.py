"""What sellers ask for a used electric car like this one, (TECH_PLAN Model P).

Not used by the app: no version has passed its test yet (docs/ml/reports/car_value.json), and it
learned from European asking prices in euros, not from trade-ins. It could only ever be a
reference for the manager, never an input to an offer. Trained by scripts/ml/train_car_value.py.

Inputs are numbers only. The car's make, model and country enter as the regression's own effects
(`effects`), so the trees need no lists of names.
"""

import math

from apps.api.app.ml.model_l import predict_trees

MIN_CARS = 10  # fewer adverts of a model than this: its make's effect is used
FEATURES = ("model_effect", "age_years", "odometer_10k_km", "log_power_kw", "country_effect", "year_2025")


def name(text):
    """One spelling for a make or model: lower case, no accents that matter, single spaces."""
    return " ".join(str(text or "").lower().replace("-", " ").replace("_", " ").split())


def key(make, model):
    return f"{name(make)}|{name(model)}"


def effect(effects, car):
    make = name(car["make"])
    return effects["model"].get(key(car["make"], car["model"]), effects["make"].get(make, effects["other"]))


def features(effects, car):
    """`car`: make, model, age_years, odometer_km, power_kw (or None), country, late (0 or 1)."""
    power = math.log(car["power_kw"]) if car.get("power_kw") else math.nan
    return [effect(effects, car), car["age_years"], car["odometer_km"] / 10000, power, effects["country"].get(car.get("country"), 0.0), float(car["late"])]


def band(params, x):
    """(low, middle, high) of the log price, 80% range."""
    lo, mid, hi = sorted(m["base"] + predict_trees(m, x) for m in params["models"])
    return lo - params["margin"], mid, hi + params["margin"]
