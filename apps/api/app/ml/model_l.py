"""Model L: remaining life from a two-state Kalman filter (TECH_PLAN "Model L", Turn 7.2).

State per car: x = [health %, ageing rate in points per year], covariance P (2x2).
Between readings dt years apart:  x <- F x,  P <- F P F' + Q dt,  F = [[1, dt], [0, 1]].
Each reading z of a given kind updates with H = [1, 0] and that kind's noise variance R.

Pure Python (no numpy) so it runs in the Vercel function. Parameters come from
apps/api/app/data/model_l.json, written by scripts/ml/train_model_l.py:
- R for capacity tests and Q, learned with OKF on labelled trajectories only (rule 1);
- the prior ageing rate and its spread, from the same cars;
- an optional usage adjuster (LightGBM trees exported to JSON), kept only if it passed
  rule 9; walked by predict_trees().

Every output carries "noise learned from N labelled vehicles".

Version 2 (model_l2.json, step 4) keeps each car's rate constant (Q = 0), so its filter is the
same arithmetic as the forecast's line. When it is in use, health_model.car_prior takes its
spread of wear rates; nothing else in the app changes.
"""

import json
import math
from functools import lru_cache
from pathlib import Path

PARAMS = Path(__file__).resolve().parents[1] / "data" / "model_l.json"
PARAMS2 = PARAMS.with_name("model_l2.json")
HORIZON_YEARS = 20.0
STEP_YEARS = 1 / 12
THRESHOLDS = (80, 70)
Z80 = 1.2816


def load(path=PARAMS):
    return json.loads(Path(path).read_text()) if Path(path).exists() else None


@lru_cache(maxsize=1)
def in_use():
    """Version 2's parameters when it passed the selection rule (scripts/ml/evaluate_model_l.py), else None."""
    p = load(PARAMS2)
    return p if p and p["status"] == "in_use" else None


# ---- Kalman filter -----------------------------------------------------------------


def predict(x, P, dt, Q):
    """Advance the state dt years. Q is the process-noise covariance per year."""
    h, r = x
    (p11, p12), (_, p22) = P
    x2 = [h + r * dt, r]
    n11 = p11 + 2 * dt * p12 + dt * dt * p22 + Q[0][0] * dt
    n12 = p12 + dt * p22 + Q[0][1] * dt
    n22 = p22 + Q[1][1] * dt
    return x2, [[n11, n12], [n12, n22]]


def update(x, P, z, r2):
    """Fold in one reading z with noise variance r2. Returns (x, P, innovation, S)."""
    (p11, p12), (_, p22) = P
    s = p11 + r2
    k1, k2 = p11 / s, p12 / s
    v = z - x[0]
    x2 = [x[0] + k1 * v, x[1] + k2 * v]
    n11 = (1 - k1) * p11
    n12 = (1 - k1) * p12
    n22 = p22 - k2 * p12
    return x2, [[n11, n12], [n12, n22]], v, s


def noise_of(params, kind):
    """Noise sd of a reading kind. Kinds without labelled data use the documented fallback."""
    n = params["noise_sd"]
    return n.get(kind, n["fallback"])


def run(readings, prior, params):
    """Filter a car's readings, oldest first: [{"t": years, "value": %, "kind": str,
    "pack_reset": bool}]. prior = {"health", "health_sd", "t"} sets the state at time t
    (Model H's estimate); the rate prior comes from params. A reading marked pack_reset
    (first reading on a replacement pack) restarts the state from the prior.

    Returns the posterior at the last reading (or at the prior's time with no readings)."""
    rate, rate_sd = params["rate_prior"]["mean"], params["rate_prior"]["sd"]
    Q = params["process_noise"]

    def start(t, health, sd):
        return [health, rate], [[sd * sd, 0.0], [0.0, rate_sd * rate_sd]], t

    x, P, t = start(prior["t"], prior["health"], prior["health_sd"])
    first_t = None
    for r in sorted(readings, key=lambda r: r["t"]):
        if r.get("pack_reset"):
            x, P, t = start(r["t"], prior.get("reset_health", 100.0), prior.get("reset_sd", prior["health_sd"]))
            first_t = None
        dt = max(0.0, r["t"] - t)
        x, P = predict(x, P, dt, Q)
        sd = noise_of(params, r.get("kind", "capacity_test"))
        x, P, _, _ = update(x, P, r["value"], sd * sd)
        t = r["t"]
        first_t = t if first_t is None else first_t
    return {"x": x, "P": P, "t": t, "span_years": 0.0 if first_t is None else t - first_t}


# ---- Outputs -----------------------------------------------------------------------


def _cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def at(state, years, Q):
    """Mean and sd of the true health trend `years` after the state's time."""
    x, P = predict(state["x"], state["P"], years, Q)
    return x[0], max(P[0][0], 1e-12) ** 0.5


def crossing(state, threshold, Q, horizon=HORIZON_YEARS, step=STEP_YEARS):
    """Years until the trend falls below threshold: (early, median, late) for an 80% range.
    None for a quantile not reached within the horizon."""
    want = {0.1: None, 0.5: None, 0.9: None}
    n = int(round(horizon / step))
    for i in range(0, n + 1):
        t = i * step
        m, s = at(state, t, Q)
        p = _cdf((threshold - m) / s)
        for q in want:
            if want[q] is None and p >= q:
                want[q] = round(t, 2)
        if all(v is not None for v in want.values()):
            break
    return want[0.1], want[0.5], want[0.9]


def routes(state, Q, years=3.0, retail=80, second_life=70):
    m, s = at(state, years, Q)
    above80 = 1 - _cdf((retail - m) / s)
    above70 = 1 - _cdf((second_life - m) / s)
    return {"keep": round(above80, 3), "disclose": round(max(0.0, above70 - above80), 3), "second_life": round(1 - above70, 3)}


def evidence_weight(state, params):
    """Share of the ageing-rate certainty that comes from this car's readings, not the prior."""
    prior_var = params["rate_prior"]["sd"] ** 2
    return round(max(0.0, min(1.0, 1 - state["P"][1][1] / prior_var)), 2)


def remaining_life(readings, prior, params, km_per_year=None):
    """Years and km to 80% and 70% with 80% ranges, route probabilities, readings span,
    evidence weight and the labelled-data note."""
    state = run(readings, prior, params)
    Q = params["process_noise"]
    out = {"version": params["version"], "thresholds": [], "note": params["note"]}
    for thr in THRESHOLDS:
        early, mid, late = crossing(state, thr, Q)
        row = {"percent": thr, "years": mid, "years_range": [early, late]}
        if km_per_year:
            row["km"] = None if mid is None else round(mid * km_per_year)
            row["km_range"] = [None if v is None else round(v * km_per_year) for v in (early, late)]
        out["thresholds"].append(row)
    out["routes"] = routes(state, Q)
    out["readings_span_years"] = round(state["span_years"], 2)
    out["evidence_weight"] = evidence_weight(state, params)
    m, s = at(state, 0.0, Q)
    out["health_now"] = {"value": round(m, 1), "range": [round(m - Z80 * s, 1), round(m + Z80 * s, 1)]}
    return out


# ---- Usage adjuster: LightGBM trees exported to JSON ----------------------------------


def _walk(node, x):
    while "leaf_value" not in node:
        v = x[node["split_feature"]]
        missing = v is None or (isinstance(v, float) and math.isnan(v))
        mtype = node.get("missing_type", "None")
        if missing and mtype == "NaN":
            left = node["default_left"]
        else:
            if missing:
                v = 0.0
            if mtype == "Zero" and v == 0.0:
                left = node["default_left"]
            else:
                left = v <= node["threshold"]
        node = node["left_child"] if left else node["right_child"]
    return node["leaf_value"]


def predict_trees(model, x):
    """Raw prediction of a LightGBM regression model dumped with Booster.dump_model()."""
    return sum(_walk(t["tree_structure"], x) for t in model["tree_info"])
