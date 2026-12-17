"""Model H challengers served from JSON in pure Python (Turn 9; TECH_PLAN "Model H").

Features are what the Zenodo file has (docs/ml/zenodo-columns.md): age (years), odometer
(10,000 km), pack-size band (0..3) and registration year, plus the car's BMS reading for
the with-reading variants. No make, model, chemistry or climate exists in that file.

- Quantile LightGBM (10/50/90): trees dumped with Booster.dump_model() and walked with
  Model L's tree walker; ranges widened by a conformal margin per age group.
- Hierarchical Bayesian (PyMC): fleet -> powertrain -> pack band. Posterior means and
  covariance of each band's coefficients, and a residual sd per age group; the 80%
  range is the posterior predictive interval (no conformal step).
- Reading correction by group: the learned bias and noise of the BMS reading per group,
  fused with the prior by the Kalman update Model L uses.
"""

import math

from .model_l import predict_trees, update

Z80 = 1.2815515655446004
GROUPS = [0, 3, 4, 5, 7]  # age-group lower edges (years), as in health_model.json


def age_group(age, edges=GROUPS):
    return max(i for i, e in enumerate(edges) if age >= e)


def features(age_years, km_10k, band, reg_year, bms=None):
    return [float(x) for x in (age_years, km_10k, band, reg_year, bms) if x is not None]


# --- quantile LightGBM ------------------------------------------------------------------


def lgbm_band(params, x):
    """(low, mid, high) of the 80% range. Quantile crossings are sorted out first."""
    lo, mid, hi = sorted(m.get("base", 0.0) + predict_trees(m, x) for m in params["models"])
    w = params["conformal"][age_group(x[0], params.get("groups", GROUPS))]
    return lo - w, mid, hi + w


NODE = ("split_feature", "threshold", "missing_type", "default_left")


def compact(params):
    """The same trees with only what the walker reads, to keep the shipped file small."""

    def node(n):
        if "leaf_value" in n:
            return {"leaf_value": n["leaf_value"]}
        return {**{k: n[k] for k in NODE if k in n}, "left_child": node(n["left_child"]), "right_child": node(n["right_child"])}

    models = [{"base": m.get("base", 0.0), "tree_info": [{"tree_structure": node(t["tree_structure"])} for t in m["tree_info"]]} for m in params["models"]]
    return dict(params, models=models)


# --- hierarchical Bayesian --------------------------------------------------------------


def bayes_design(x):
    """Intercept, age, odometer, registration year centred (the band is the group)."""
    return [1.0, x[0], x[1], x[3] - 2021.0]


def bayes_band(params, x, group, z=Z80):
    g = params["groups"].get(group) or params["groups"][params["fallback"]]
    d = bayes_design(x)
    mean = sum(b * v for b, v in zip(g["mean"], d))
    var_param = sum(d[i] * g["cov"][i][j] * d[j] for i in range(len(d)) for j in range(len(d)))
    sigma = params["sigma"][age_group(x[0], params.get("age_groups", GROUPS))]
    sd = math.sqrt(max(var_param, 0.0) + sigma**2)
    return mean - z * sd, mean, mean + z * sd


# --- reading correction by group --------------------------------------------------------


def fuse(prior_mid, prior_sd, reading, bias, noise_sd):
    """Kalman update of the prior with the bias-corrected reading (Model L's update)."""
    x, *_ = update([prior_mid, 0.0], [[prior_sd**2, 0.0], [0.0, 1.0]], reading - bias, noise_sd**2)
    return x[0]


def reading_params(params, group):
    g = params["groups"].get(str(group))
    return (g["bias"], g["noise_sd"]) if g else (params["pooled"]["bias"], params["pooled"]["noise_sd"])
