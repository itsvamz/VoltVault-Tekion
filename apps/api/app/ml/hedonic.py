"""Model P core: hedonic trade-in value maths in pure Python (Turn 8).

Used by scripts/ml/train_model_p.py and scripts/ml/evaluate_model_p.py (which also fit
the same model with statsmodels and check they agree), and by the tests, which run
without numpy.

- design(): log trade-in value on age, mileage, model, region, calendar month, a time
  trend and health; a model-specific health slope only for models with MIN_PER_MODEL
  measured trade-ins (TECH_PLAN Model P data volume).
- wls(): weighted least squares with classical and HC1 standard errors.
- logit(): logistic regression by iteratively reweighted least squares, for the
  propensity of a trade-in to be measured (selection bias).
- ipw_weights(): inverse-probability weights for the measured rows, normalised to sum to
  the number of measured rows.
- regression_calibration(): errors-in-variables correction of a noisy health covariate
  given each row's error variance (Carroll et al., "Measurement Error in Nonlinear
  Models", ch. 4).
- time_split(), rolling_splits(): hold out the latest months; leakage guard.
- gate(): the 300 pooled / 50 per model thresholds.
"""

import math
from datetime import date

MIN_POOLED = 300
MIN_PER_MODEL = 50
Z90 = 1.645


class Leakage(Exception):
    pass


# ---- linear algebra ---------------------------------------------------------------


def _solve(a, b):
    n = len(a)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            return None
        m[col], m[piv] = m[piv], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                if f:
                    for c in range(col, n + 1):
                        m[r][c] -= f * m[col][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def _qr(A):
    """Householder QR of an n x k matrix (n >= k). Returns (R, apply_qt) where
    apply_qt(v) computes Q' v."""
    n, k = len(A), len(A[0])
    R = [row[:] for row in A]
    vs = []
    for j in range(k):
        x = [R[i][j] for i in range(j, n)]
        norm = math.sqrt(sum(t * t for t in x))
        if norm == 0.0:
            vs.append(None)
            continue
        alpha = -norm if x[0] >= 0 else norm
        v = x[:]
        v[0] -= alpha
        vn = math.sqrt(sum(t * t for t in v))
        if vn == 0.0:
            vs.append(None)
            continue
        v = [t / vn for t in v]
        vs.append(v)
        for c in range(j, k):
            d = 2 * sum(v[i] * R[j + i][c] for i in range(len(v)))
            if d:
                for i in range(len(v)):
                    R[j + i][c] -= d * v[i]

    def apply_qt(vec):
        out = vec[:]
        for j, v in enumerate(vs):
            if v is None:
                continue
            d = 2 * sum(v[i] * out[j + i] for i in range(len(v)))
            for i in range(len(v)):
                out[j + i] -= d * v[i]
        return out

    return [row[:k] for row in R[:k]], apply_qt


def _upper_inverse(R):
    k = len(R)
    inv = [[0.0] * k for _ in range(k)]
    for j in range(k):
        inv[j][j] = 1 / R[j][j]
        for i in range(j - 1, -1, -1):
            inv[i][j] = -sum(R[i][m] * inv[m][j] for m in range(i + 1, j + 1)) / R[i][i]
    return inv


def wls(X, y, w=None, rank_tol=1e-10):
    """Weighted least squares by Householder QR (numerically stable, like statsmodels).
    Returns beta, classical and HC1 covariance and residuals; None if the design is
    rank-deficient (a column is a combination of others in these rows)."""
    n, k = len(X), len(X[0])
    if n <= k:
        return None
    w = w or [1.0] * n
    sw = [math.sqrt(x) for x in w]
    A = [[sw[r] * X[r][j] for j in range(k)] for r in range(n)]
    R, apply_qt = _qr(A)
    scale = max(abs(R[i][i]) for i in range(k))
    if scale == 0 or min(abs(R[i][i]) for i in range(k)) < rank_tol * scale:
        return None
    qty = apply_qt([sw[r] * y[r] for r in range(n)])
    beta = [0.0] * k
    for i in range(k - 1, -1, -1):
        beta[i] = (qty[i] - sum(R[i][j] * beta[j] for j in range(i + 1, k))) / R[i][i]
    resid = [y[r] - sum(beta[i] * X[r][i] for i in range(k)) for r in range(n)]
    dof = n - k
    s2 = sum(w[r] * resid[r] ** 2 for r in range(n)) / dof
    Ri = _upper_inverse(R)
    inv = [[sum(Ri[i][m] * Ri[j][m] for m in range(k)) for j in range(k)] for i in range(k)]  # (X'WX)^-1
    cov = [[inv[i][j] * s2 for j in range(k)] for i in range(k)]
    meat = [[sum((w[r] * resid[r]) ** 2 * X[r][i] * X[r][j] for r in range(n)) for j in range(k)] for i in range(k)]
    tmp = [[sum(inv[i][a] * meat[a][j] for a in range(k)) for j in range(k)] for i in range(k)]
    sandwich = [[sum(tmp[i][b] * inv[b][j] for b in range(k)) * n / dof for j in range(k)] for i in range(k)]
    return {"beta": beta, "cov": cov, "cov_hc1": sandwich, "resid": resid, "dof": dof}


def logit(X, y, iters=50, ridge=1e-6):
    """Logistic regression by IRLS. Returns beta."""
    k = len(X[0])
    beta = [0.0] * k
    for _ in range(iters):
        p = [1 / (1 + math.exp(-max(-30, min(30, sum(b * x for b, x in zip(beta, row)))))) for row in X]
        w = [max(pi * (1 - pi), 1e-9) for pi in p]
        z = [sum(b * x for b, x in zip(beta, row)) + (yi - pi) / wi for row, yi, pi, wi in zip(X, y, p, w)]
        xtx = [[sum(w[r] * X[r][i] * X[r][j] for r in range(len(X))) + (ridge if i == j else 0) for j in range(k)] for i in range(k)]
        xtz = [sum(w[r] * X[r][i] * z[r] for r in range(len(X))) for i in range(k)]
        new = _solve(xtx, xtz)
        if new is None:
            break
        done = max(abs(a - b) for a, b in zip(new, beta)) < 1e-10
        beta = new
        if done:
            break
    return beta


def predict_logit(beta, X):
    return [1 / (1 + math.exp(-max(-30, min(30, sum(b * x for b, x in zip(beta, row)))))) for row in X]


# ---- features ----------------------------------------------------------------------


def levels(rows, key, min_count=1):
    counts = {}
    for r in rows:
        counts[r[key]] = counts.get(r[key], 0) + 1
    return sorted(k for k, c in counts.items() if c >= min_count)


def _years_since_2020(d):
    return (date.fromisoformat(d) - date(2020, 1, 1)).days / 365.25


def spec_for(rows, measured_rows=None):
    """Which dummies and model-specific slopes a fit uses, from its training rows."""
    measured_rows = measured_rows if measured_rows is not None else [r for r in rows if r["measured"]]
    models = levels(rows, "model")
    regions = levels(rows, "region")
    months = sorted({r["date"][5:7] for r in rows})
    own = levels(measured_rows, "model", MIN_PER_MODEL)
    if own and set(own) >= set(models):
        # Every model has its own slope: the pooled column would be their sum, so the
        # first model keeps the pooled slope and the others get differences from it.
        own = own[1:]
    return {
        "models": models[1:],  # first level is the baseline
        "regions": regions[1:],
        "months": months[1:],
        "health_by_model": own,
    }


def names(spec):
    return (
        ["intercept", "age_years", "miles_10k", "trend_years", "health"]
        + [f"model:{m}" for m in spec["models"]]
        + [f"region:{g}" for g in spec["regions"]]
        + [f"month:{m}" for m in spec["months"]]
        + [f"health:{m}" for m in spec["health_by_model"]]
    )


def row_x(r, spec, health=None):
    h = r["health"] if health is None else health
    return (
        [1.0, r["age_years"], r["miles"] / 10000, _years_since_2020(r["date"]), h]
        + [1.0 if r["model"] == m else 0.0 for m in spec["models"]]
        + [1.0 if r["region"] == g else 0.0 for g in spec["regions"]]
        + [1.0 if r["date"][5:7] == m else 0.0 for m in spec["months"]]
        + [h if r["model"] == m else 0.0 for m in spec["health_by_model"]]
    )


def design(rows, spec, health=None):
    health = health or [None] * len(rows)
    return [row_x(r, spec, h) for r, h in zip(rows, health)]


# ---- selection bias ------------------------------------------------------------------


def propensity_x(r, models):
    return [1.0, r["age_years"], r["miles"] / 10000] + [1.0 if r["model"] == m else 0.0 for m in models]


def ipw_weights(all_rows, clip=0.05):
    """Weights for the measured rows: 1 / P(measured | age, mileage, model), normalised so
    they sum to the number of measured rows. Returns (weights, propensities, beta)."""
    models = levels(all_rows, "model")[1:]
    X = [propensity_x(r, models) for r in all_rows]
    y = [1.0 if r["measured"] else 0.0 for r in all_rows]
    beta = logit(X, y)
    p = predict_logit(beta, X)
    measured = [(i, max(clip, pi)) for i, (r, pi) in enumerate(zip(all_rows, p)) if r["measured"]]
    raw = [1 / pi for _, pi in measured]
    scale = len(raw) / sum(raw) if raw else 1.0
    return [w * scale for w in raw], [pi for _, pi in measured], {"beta": beta, "models": models}


# ---- errors in variables -------------------------------------------------------------


def regression_calibration(rows, spec):
    """Replace each row's observed health W (error variance sd^2) with E[X | W, Z], where
    Z are the other covariates: X_hat = m(Z) + lambda_i (W - m(Z)), with
    lambda_i = s2_x|z / (s2_x|z + sd_i^2) and s2_x|z = var(W - m(Z)) - mean(sd_i^2)."""
    zspec = dict(spec, health_by_model=[])
    Z = [row_x(r, zspec)[:4] + row_x(r, zspec)[5:] for r in rows]  # everything but health
    W = [r["health"] for r in rows]
    fit = wls(Z, W)
    if fit is None:
        return W, {"applied": False, "reason": "Covariates are collinear"}
    m = [w - e for w, e in zip(W, fit["resid"])]
    noise = [r["health_sd"] ** 2 for r in rows]
    s2_w = sum(e * e for e in fit["resid"]) / fit["dof"]
    s2_x = s2_w - sum(noise) / len(noise)
    if s2_x <= 0:
        return W, {"applied": False, "reason": "Health varies no more than its measurement error"}
    lam = [s2_x / (s2_x + v) for v in noise]
    corrected = [mi + li * (wi - mi) for mi, li, wi in zip(m, lam, W)]
    return corrected, {"applied": True, "s2_true_given_z": round(s2_x, 4), "mean_reliability": round(sum(lam) / len(lam), 4)}


# ---- splits and gating ---------------------------------------------------------------


def _month_index(d):
    return int(d[:4]) * 12 + int(d[5:7]) - 1


def time_split(rows, months=3):
    """Train on everything before the latest `months` calendar months; test on those.
    A car traded more than once may appear in only one side: its earlier trades are
    dropped from training (leakage guard)."""
    if not rows:
        return [], []
    last = max(_month_index(r["date"]) for r in rows)
    cut = last - months + 1
    test = [r for r in rows if _month_index(r["date"]) >= cut]
    test_vins = {r["vin"] for r in test}
    train = [r for r in rows if _month_index(r["date"]) < cut and r["vin"] not in test_vins]
    check_no_leakage(train, test)
    return train, test


def check_no_leakage(train, test):
    if train and test and max(r["date"] for r in train) >= min(r["date"] for r in test):
        raise Leakage("A training trade-in is not earlier than every test trade-in")
    shared = {r["vin"] for r in train} & {r["vin"] for r in test}
    if shared:
        raise Leakage(f"{len(shared)} vehicles appear in both training and test")


def rolling_splits(rows, months=3, folds=4):
    """Expanding-window splits ending `months`, 2x`months`, ... before the latest month."""
    if not rows:
        return []
    last = max(_month_index(r["date"]) for r in rows)
    out = []
    for f in range(folds):
        end = last - f * months
        window = [r for r in rows if _month_index(r["date"]) <= end]
        train, test = time_split(window, months)
        if train and test:
            out.append((train, test))
    return list(reversed(out))


def gate(rows):
    """TECH_PLAN Model P data volume on real, measured trade-ins (synthetic rows never count)."""
    real = [r for r in rows if r["measured"] and not r["synthetic"]]
    per_model = {}
    for r in real:
        per_model[r["model"]] = per_model.get(r["model"], 0) + 1
    ready = len(real) >= MIN_POOLED
    return {
        "measured_trade_ins": len(real),
        "min_pooled": MIN_POOLED,
        "min_per_model": MIN_PER_MODEL,
        "per_model": dict(sorted(per_model.items())),
        "models_with_own_effect": sorted(m for m, c in per_model.items() if c >= MIN_PER_MODEL),
        "pooled_ready": ready,
        "label": f"Model P: {len(real)} of {MIN_POOLED} measured trade-ins",
    }
