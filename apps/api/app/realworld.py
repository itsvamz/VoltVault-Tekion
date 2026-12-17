"""Check the forecast against real used EVs that it was never fitted on.

Data: 2,742 battery-electric cars tested at resale in Czechia, Slovakia and Poland
(Zuvala, Bucsuhazy, Kadula, Dedek, 2026; Zenodo, CC BY 4.0). Each car has two health
readings taken on the same day: the car's own BMS value and an independent Aviloo
test. That pairing is exactly the trade-in question: given what the car reports,
how close is an independent measurement?

Three checks, all deterministic:
* Dashboard reading -> independent test: feed the BMS value to the forecast as an
  "OEM dashboard" reading and ask how often its 80% range holds the Aviloo result.
* Fleet prior alone: with no reading, how often the prior's range holds the result.
* Ageing rate: least-squares loss per year in this sample, against the prior's 2.3.

The cars stay in the training database. scripts/ml/build_realworld.py runs `checks` on them
and stores the results, which is all the app needs.
"""

import json
import math
from functools import lru_cache
from pathlib import Path
from statistics import mean, median

from .domain import ALLOWANCE
from .forecast import MODEL_NOISE, PRIOR, Z

DATA = Path(__file__).parent / "data" / "realworld_validation.json"
SOURCE = {
    "label": "Zuvala, Bucsuhazy, Kadula & Dedek (2026), State of Health of used EVs in Czechia, "
    "Slovakia and Poland: Aviloo test and BMS values. Zenodo, CC BY 4.0",
    "url": "https://doi.org/10.5281/zenodo.22643868",
    "licence": "CC BY 4.0",
}
METHOD = "realworld-v1"


def inputs():
    """What the stored checks depend on. If one changes, run the script again."""
    return {"method": METHOD, "prior": PRIOR, "model_noise": MODEL_NOISE, "allowance": ALLOWANCE["OEM dashboard"], "z": Z}


def _one_reading(t, y, allowance):
    """Posterior band at age t after one reading y (same closed form as forecast.fit)."""
    pa, pb = 1 / PRIOR["start_sd"] ** 2, 1 / PRIOR["slope_sd"] ** 2
    w = 1 / ((allowance / 2) ** 2 + MODEL_NOISE**2)
    l11, l12, l22 = pa + w, w * t, pb + w * t * t
    e1, e2 = pa * PRIOR["start"] + w * y, pb * PRIOR["slope"] + w * y * t
    det = l11 * l22 - l12 * l12
    c11, c12, c22 = l22 / det, -l12 / det, l11 / det
    m0, m1 = c11 * e1 + c12 * e2, c12 * e1 + c22 * e2
    var = c11 + 2 * t * c12 + t * t * c22 + MODEL_NOISE**2
    return m0 + m1 * t, math.sqrt(var)


def _prior(t):
    var = PRIOR["start_sd"] ** 2 + (t * PRIOR["slope_sd"]) ** 2 + MODEL_NOISE**2
    return PRIOR["start"] + PRIOR["slope"] * t, math.sqrt(var)


def _pct(values, q):
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


def checks(cars):
    """cars: [{"years", "independent", "bms"}]"""
    n = len(cars)

    allowance = ALLOWANCE["OEM dashboard"]
    hits, errors = 0, []
    for c in cars:
        m, sd = _one_reading(c["years"], c["bms"], allowance)
        hits += abs(c["independent"] - m) <= Z * sd
        errors.append(abs(c["independent"] - m))

    prior_hits = sum(abs(c["independent"] - _prior(c["years"])[0]) <= Z * _prior(c["years"])[1] for c in cars)

    ts = [c["years"] for c in cars]
    ys = [c["independent"] for c in cars]
    mt, my = mean(ts), mean(ys)
    sxx = sum((t - mt) ** 2 for t in ts)
    slope = sum((t - mt) * (y - my) for t, y in zip(ts, ys)) / sxx
    intercept = my - slope * mt
    resid = math.sqrt(sum((y - intercept - slope * t) ** 2 for t, y in zip(ts, ys)) / (n - 2))
    se = resid / math.sqrt(sxx)

    gap = [c["bms"] - c["independent"] for c in cars]
    curve = []
    for lo, hi in ((0, 2), (2, 3), (3, 4), (4, 5), (5, 7), (7, 15)):
        group = [c["independent"] for c in cars if lo <= c["years"] < hi]
        if len(group) >= 20:
            curve.append(
                {
                    "years": [lo, hi],
                    "cars": len(group),
                    "median": round(median(group), 1),
                    "p10": round(_pct(group, 0.1), 1),
                    "p90": round(_pct(group, 0.9), 1),
                    "prior": round(PRIOR["start"] + PRIOR["slope"] * (lo + hi) / 2, 1),
                }
            )

    return {
        "cars": n,
        "median_age_years": round(median(ts), 1),
        "dashboard_to_independent": {
            "coverage": round(hits / n, 3),
            "target": 0.8,
            "mean_abs_error": round(mean(errors), 2),
            "allowance": allowance,
        },
        "prior_only": {"coverage": round(prior_hits / n, 3), "target": 0.8},
        "ageing": {
            "loss_per_year": round(-slope, 2),
            "ci95": [round(-slope - 1.96 * se, 2), round(-slope + 1.96 * se, 2)],
            "prior_loss_per_year": -PRIOR["slope"],
        },
        "bms_gap": {
            "mean": round(mean(gap), 2),
            "within_3_points": round(sum(abs(g) <= 3 for g in gap) / n, 3),
            "p10": round(_pct(gap, 0.1), 1),
            "p90": round(_pct(gap, 0.9), 1),
        },
        "curve": curve,
    }


@lru_cache(maxsize=1)
def stored():
    return json.loads(DATA.read_text())


@lru_cache(maxsize=1)
def validation():
    from . import health_model

    m = health_model.model()
    t = m["test_results"]
    shipped = m["chosen"]
    b0, b_age, b_km, _ = m["linear"]["coef"]
    model_summary = {
        "method": m["method"],
        "chosen": shipped,
        "selection_reason": m["selection_reason"],
        "split": m["split"],
        "no_reading": {"model": t["no_reading"][shipped], "fleet_prior": t["no_reading"]["fleet_prior"],
                       "gradient_boosting": t["no_reading"]["gradient_boosting"], "age_bins": t["no_reading"]["age_bin_percentiles"]},
        "with_reading": {"model": t["with_reading"]["model_plus_learned_reading"],
                         "previous": t["with_reading"]["app_v1_fleet_prior_plus_reading"]},
        "by_age_group": {"model": t["by_age_group"][shipped], "with_reading": t["by_age_group"]["with_reading"],
                         "previous_with_reading": t["by_age_group"]["app_v1_with_reading"]},
        "per_year": round(b_age, 2),
        "per_10k_miles": round(b_km * 1.609344, 2),
        "reading_bias": m["reading_model"]["bias"],
        "reading_noise": m["reading_model"]["noise_sd"],
    }

    return {
        "method": METHOD,
        "health_model": model_summary,
        **stored()["checks"],
        "source": SOURCE,
        "note": "Scores come from test cars held out of training. The cars are European resale "
        "tests, anonymised (no make or model), so the model speaks for a typical EV of a given "
        "age and mileage, not for any one model.",
    }
