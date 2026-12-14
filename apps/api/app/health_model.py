"""Battery health from what a trade-in desk always knows: age, mileage and pack size.

Trained by scripts/train_health_model.py on 2,742 real used EVs whose health was measured
by an independent test (Zenodo 10.5281/zenodo.22643868, CC BY 4.0), and checked on 549
cars it never saw. Gradient boosting was benchmarked and did not clearly beat a linear
model, so the linear model ships:

    health = b0 + b_age * age + b_km * odometer/10,000 km + b_band * pack-size band

with an 80% range from Mondrian (per age group) conformal calibration, so the promise
holds for young and old cars separately, not just on average.

Because it knows mileage, it gives each car its own expected degradation rate,
b_age + b_km * (10,000 km driven per year), which the forecast uses as its prior. The
learned reading model (bias and noise of the car's own BMS value, fitted on the same
data) corrects dashboard readings before they update that prior.

Limits, stated wherever the estimate is shown: European resale cars, anonymised (no make
or model), mostly under 8 years and 160,000 km.
"""

import json
from functools import lru_cache
from pathlib import Path

from .circularity import capacity

MODEL_FILE = Path(__file__).parent / "data" / "health_model.json"
KM_PER_MILE = 1.609344
Z80 = 1.2816
START_SD = 1.0  # new packs measure close to the model's intercept (see the age-0 band)
MIN_SLOPE_SD = 0.3


@lru_cache(maxsize=1)
def model():
    return json.loads(MODEL_FILE.read_text())


def _band_index(vehicle):
    cap = capacity(vehicle)
    if not cap:
        return None
    kwh = (cap[0] + cap[1]) / 2
    return 0 if kwh < 40 else 1 if kwh < 60 else 2 if kwh < 80 else 3


def _group(age):
    groups = model()["groups"]
    return max(i for i, edge in enumerate(groups) if age >= edge)


def estimate(age_years, miles, vehicle=None):
    """Health now from age and odometer, with its 80% range. None if inputs are missing."""
    if age_years is None or miles is None:
        return None
    m = model()
    b0, b_age, b_km, b_band = m["linear"]["coef"]
    band = _band_index(vehicle or {})
    band_value = band if band is not None else 1.6  # training average when pack size is unknown
    km10k = miles * KM_PER_MILE / 10000
    mean = b0 + b_age * age_years + b_km * km10k + b_band * band_value
    half = m["linear"]["half_width"][_group(age_years)]
    domain = m["domain"]
    inside = age_years <= domain["age_years"][1] and km10k <= domain["odometer_10k_km"][1]
    return {
        "method": m["method"],
        "estimate": round(min(100.0, mean), 1),
        "interval": [round(mean - half, 1), round(min(100.0, mean + half), 1)],
        "half_width": half,
        "inside_training_range": inside,
        "pack_band_known": band is not None,
        "inputs": {"age_years": round(age_years, 2), "miles": round(miles), "pack_band": band},
    }


def domain_message():
    """The training range in words, read from health_model.json (TECH_PLAN rule 4)."""
    d = model()["domain"]
    km = round(d["odometer_10k_km"][1] * 10000)
    return (
        f"Outside the model's training range (ages {d['age_years'][0]:g}–{d['age_years'][1]:.1f} yrs, "
        f"up to {km:,} km): using the fleet prior"
    )


def domain_check(vehicle, age_years):
    """Whether this car sits inside the training domain; None when the model does not apply."""
    if vehicle.get("pack") == "replacement" or vehicle.get("miles") is None or age_years is None:
        return None
    est = estimate(age_years, vehicle["miles"], vehicle)
    inside = est["inside_training_range"]
    return {"inside": inside, "message": None if inside else domain_message()}


def car_prior(vehicle, age_years):
    """Per-car prior over (start, slope) for forecast.fit, or None to use the fleet prior.

    Applies to the original pack only: the model learned age and mileage of the car,
    which say nothing about a replacement pack's own history. Outside the training
    domain stored in health_model.json it returns None, so the fleet prior is used.
    """
    if vehicle.get("pack") == "replacement" or vehicle.get("miles") is None or age_years is None:
        return None
    est = estimate(age_years, vehicle["miles"], vehicle)
    if not est["inside_training_range"]:
        return None
    m = model()
    b0, b_age, b_km, b_band = m["linear"]["coef"]
    band = est["inputs"]["pack_band"]
    start = b0 + b_band * (band if band is not None else 1.6)
    t = max(age_years, 0.5)
    km_per_year = vehicle["miles"] * KM_PER_MILE / t
    slope = b_age + b_km * km_per_year / 10000
    # Match the prior's predicted spread today to the model's calibrated band:
    # var_now = start_sd^2 + t^2 * slope_sd^2 + scatter^2 (scatter added in forecast.fit).
    from .forecast import MODEL_NOISE

    sd_now = est["half_width"] / Z80
    slope_sd = max(MIN_SLOPE_SD, max(sd_now**2 - START_SD**2 - MODEL_NOISE**2, 0.0) ** 0.5 / max(t, 1.0))
    test = m["test_results"]
    return {
        "kind": "health_model",
        "start": round(start, 3),
        "start_sd": START_SD,
        "slope": round(slope, 3),
        "slope_sd": round(slope_sd, 3),
        "km_per_year": round(km_per_year),
        "estimate_now": est,
        "source": (
            f"VoltVault health model trained on {m['split']['train'] + m['split']['calibration']:,} real used EVs "
            f"(independent battery tests, Zuvala et al. 2026, CC BY 4.0). On {m['split']['test']} held-out cars from Czechia, Slovakia and Poland: "
            f"{test['no_reading']['linear']['mean_abs_error']}-point average error without a reading, "
            f"{test['with_reading']['model_plus_learned_reading']['mean_abs_error']} with the car's BMS reading."
        ),
        "url": m["source"]["url"],
    }


def reading_correction():
    """Learned bias and noise of a car's own BMS (dashboard) reading."""
    r = model()["reading_model"]
    return r["bias"], r["noise_sd"]
