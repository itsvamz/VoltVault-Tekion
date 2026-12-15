"""Model P serving: hedonic trade-in value from JSON coefficients (Turn 8).

apps/api/app/data/model_p.json is written by scripts/ml/train_model_p.py. Pricing uses it
only when its status is "in_use", which needs the data volume (300 measured trade-ins,
50 per model for a model's own health effect) and the ship rules in
docs/ml/reports/model_p.json. Otherwise the rule-based adjustment applies and this
module only says why.

log(trade-in value) = x . beta, so the value of one health point for this car is
value x (beta_health + beta_health:model). The 90% offer range uses the conformal
quantiles of held-out log residuals; health uncertainty widens it, and an estimated
(not measured) health adds a discount from the low end (TECH_PLAN rule 10).

Pure Python.
"""

import json
import math
from datetime import date
from functools import lru_cache
from pathlib import Path

from .hedonic import Z90, row_x

PARAMS = Path(__file__).resolve().parents[1] / "data" / "model_p.json"


@lru_cache(maxsize=1)
def load(path=str(PARAMS)):
    p = Path(path)
    return json.loads(p.read_text()) if p.exists() else None


def in_use(params):
    return bool(params) and params.get("status") == "in_use" and bool(params.get("beta"))


def row(vehicle, today, health, region=None):
    """A serving row in the training layout."""
    year = int(vehicle["year"])
    start = date.fromisoformat(vehicle["in_service"]) if vehicle.get("in_service") else date(year, 7, 1)
    return {
        "age_years": max(0.0, (today - start).days / 365.25),
        "miles": float(vehicle.get("miles") or 0),
        "date": today.isoformat(),
        "model": f"{vehicle.get('make', '')} {vehicle.get('model', '')}".strip(),
        "region": region,
        "health": float(health),
    }


def _health_slope(params, r):
    beta = params["beta"]
    names = params["names"]
    slope = beta[names.index("health")]
    key = f"health:{r['model']}"
    return slope + (beta[names.index(key)] if key in names else 0.0)


def predict_log(params, r):
    return sum(b * x for b, x in zip(params["beta"], row_x(r, params["spec"])))


def predict(params, r):
    return math.exp(predict_log(params, r))


def value_per_point(params, r):
    return predict(params, r) * _health_slope(params, r)


def offer(params, r, health_sd, measured):
    """Trade-in value with a 90% range, value per point and the thin-evidence discount."""
    mid = predict_log(params, r)
    lo_q, hi_q = params["residual_quantiles_90"]
    extra = abs(_health_slope(params, r)) * health_sd  # log-value sd from health uncertainty
    lo = mid + lo_q - Z90 * extra
    hi = mid + hi_q + Z90 * extra
    value = math.exp(mid)
    discount = 0.0 if measured else value * (1 - math.exp(-Z90 * extra))
    return {
        "value": round(value),
        "range_90": [round(math.exp(lo)), round(math.exp(hi))],
        "per_point": round(value * _health_slope(params, r)),
        "discount": round(discount),
        "measured": measured,
    }


def status_line(params):
    """Which pricing applies and why, for the desk, the agent and the snapshot."""
    if in_use(params):
        g = params.get("gate", {})
        return {
            "applied": "model_p",
            "version": params["version"],
            "reason": f"Model P is in use: it passed its ship rules on {g.get('measured_trade_ins')} measured trade-ins",
        }
    if not params:
        return {"applied": "rule", "version": None, "reason": "Model P has not been trained yet; the pricing rule applies"}
    g = params.get("gate") or {}
    label = g.get("label") or "Model P is not trained"
    why = params.get("reason") or "it has not passed its ship rules"
    return {
        "applied": "rule",
        "version": params.get("version"),
        "as_of": params.get("as_of"),
        "progress": {"measured": g.get("measured_trade_ins", 0), "needed": g.get("min_pooled", 300)},
        "reason": f"{label} (as of {params.get('as_of')}); {why}, so the pricing rule applies",
    }
