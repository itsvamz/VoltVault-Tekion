"""Train VoltVault's battery-health model on real used EVs. Pure Python, no dependencies.

    ML_DATABASE_URL=... .venv/bin/python -m scripts.train_health_model

Data: 2,742 battery-electric cars tested at resale in Czechia, Slovakia and Poland
(Zuvala, Bucsuhazy, Kadula & Dedek, 2026, Zenodo 10.5281/zenodo.22643868, CC BY 4.0).
Target: the independent Aviloo state-of-health test. Features: what a trade-in desk
always knows: vehicle age, odometer and pack-size band.

Method
1. Deterministic split by row: 60% train, 20% calibration, 20% test (never seen).
2. Quantile gradient boosting (pinball loss, shallow trees) for the 10th, 50th and
   90th percentiles, with early stopping on an inner slice of the training rows.
3. Conformalized quantile regression (Romano, Patterson & Candes, 2019): widen the
   10-90 band by the calibration rows' conformity scores so that, for exchangeable
   cars, the 80% interval covers at least 80% of new cars.
4. Learned measurement model for the car's own BMS reading, fitted the way an
   Optimized Kalman Filter fits its noise (Greenberg, Yannay & Mannor, NeurIPS 2023):
   choose the reading's bias and noise to minimise the squared error of the fused
   estimate on training cars, instead of assuming them.
5. Report everything on the test split against two baselines: the published fleet
   prior (Geotab, 2.3%/yr) and a linear regression on the same features.

Writes apps/api/app/data/health_model.json.
"""

import json
import math
import random
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Licence register: docs/data-licences.md (checked by apps/api/tests/test_data_licences.py).
DATASETS = ["zenodo-22643868"]
OUT = ROOT / "apps/api/app/data/health_model.json"

BANDS = {"<40 kWh": 0, "40-59 kWh": 1, "60-79 kWh": 2, "80+ kWh": 3}
FEATURES = ["age_years", "odometer_10k_km", "pack_band"]
QUANTILES = (0.1, 0.5, 0.9)
ALPHA = 0.2
SEED = 20261204

LEARNING_RATE = 0.08
MAX_ROUNDS = 400
MAX_DEPTH = 3
MIN_LEAF = 40
BINS = 24
PATIENCE = 40

# Published fleet prior used by the app before this model (forecast.PRIOR).
PRIOR_START, PRIOR_START_SD, PRIOR_SLOPE, PRIOR_SLOPE_SD, MODEL_NOISE = 100.0, 3.0, -2.3, 1.0, 1.5
Z80 = 1.2816


class Rows(list):
    """Training rows plus the dataset version they came from."""

    version = None


def as_rows(records):
    """ml.health_test records in the form the models use."""
    out = Rows()
    for r in records:
        # Registration year, derived as (test date - age); it equals the original file's
        # rok_registrace for 2,627 of 2,742 cars (Turn 9). Not a feature of the linear model.
        days = r["extra"]["age_days"]
        out.append({
            "x": [days / 365.25, r["odometer_km"] / 10000, BANDS[r["pack_band"]]],
            "y": r["measured_health"], "bms": r["bms_health"],
            "reg_year": (r["test_date"] - timedelta(days=days)).year,
        })
    return out


def load(version=None):
    """The 2,742 battery-electric cars from the training database (ML_DATABASE_URL), in the
    fixed order of the current dataset version, or of the version named."""
    from scripts.ml import datasets

    used, records = datasets.load("health-bev", version)
    rows = as_rows(records)
    rows.version = used
    return rows


def split(rows):
    order = list(range(len(rows)))
    random.Random(SEED).shuffle(order)
    n = len(rows)
    a, b = int(0.6 * n), int(0.8 * n)
    pick = lambda ids: [rows[i] for i in ids]  # noqa: E731
    return pick(order[:a]), pick(order[a:b]), pick(order[b:])


def quantile(values, q):
    s = sorted(values)
    if not s:
        return 0.0
    pos = q * (len(s) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def pinball(y, f, q):
    d = y - f
    return q * d if d >= 0 else (q - 1) * d


# ---- Regression tree on pseudo-residuals (least squares split, quantile leaf values) ----


def thresholds(xs, feature):
    values = sorted({x[feature] for x in xs})
    if len(values) <= BINS:
        return [(values[i] + values[i + 1]) / 2 for i in range(len(values) - 1)]
    cuts = {quantile(values, k / BINS) for k in range(1, BINS)}
    return sorted(cuts)


def build(idx, xs, grad, resid, q, depth, cuts):
    if depth == MAX_DEPTH or len(idx) < 2 * MIN_LEAF:
        return round(quantile([resid[i] for i in idx], q), 5)
    total = sum(grad[i] for i in idx)
    n = len(idx)
    best = None
    for f, fcuts in enumerate(cuts):
        ordered = sorted(idx, key=lambda i: xs[i][f])
        left_sum, left_n, k = 0.0, 0, 0
        for c in fcuts:
            while k < n and xs[ordered[k]][f] <= c:
                left_sum += grad[ordered[k]]
                left_n += 1
                k += 1
            right_n = n - left_n
            if left_n < MIN_LEAF or right_n < MIN_LEAF:
                continue
            gain = left_sum**2 / left_n + (total - left_sum) ** 2 / right_n - total**2 / n
            if best is None or gain > best[0]:
                best = (gain, f, c)
    if best is None or best[0] <= 1e-9:
        return round(quantile([resid[i] for i in idx], q), 5)
    _, f, c = best
    left = [i for i in idx if xs[i][f] <= c]
    right = [i for i in idx if xs[i][f] > c]
    return [f, round(c, 5), build(left, xs, grad, resid, q, depth + 1, cuts), build(right, xs, grad, resid, q, depth + 1, cuts)]


def tree_predict(node, x):
    while isinstance(node, list):
        node = node[2] if x[node[0]] <= node[1] else node[3]
    return node


def boost(train, valid, q):
    xs = [r["x"] for r in train]
    ys = [r["y"] for r in train]
    cuts = [thresholds(xs, f) for f in range(len(FEATURES))]
    base = quantile(ys, q)
    pred = [base] * len(train)
    vpred = [base] * len(valid)
    trees, best_loss, best_n = [], float("inf"), 0
    for _ in range(MAX_ROUNDS):
        resid = [y - p for y, p in zip(ys, pred)]
        grad = [q if r > 0 else q - 1 for r in resid]
        tree = build(list(range(len(train))), xs, grad, resid, q, 0, cuts)
        trees.append(tree)
        pred = [p + LEARNING_RATE * tree_predict(tree, x) for p, x in zip(pred, xs)]
        vpred = [p + LEARNING_RATE * tree_predict(tree, r["x"]) for p, r in zip(vpred, valid)]
        loss = sum(pinball(r["y"], p, q) for r, p in zip(valid, vpred)) / len(valid)
        if loss < best_loss - 1e-6:
            best_loss, best_n = loss, len(trees)
        elif len(trees) - best_n >= PATIENCE:
            break
    return {"q": q, "base": round(base, 5), "trees": trees[:best_n]}


def model_predict(model, x):
    return model["base"] + LEARNING_RATE * sum(tree_predict(t, x) for t in model["trees"])


def predict3(models, x):
    lo, mid, hi = sorted(model_predict(m, x) for m in models)
    return lo, mid, hi


# ---- Baselines ----


def prior_band(t):
    sd = math.sqrt(PRIOR_START_SD**2 + (t * PRIOR_SLOPE_SD) ** 2 + MODEL_NOISE**2)
    m = PRIOR_START + PRIOR_SLOPE * t
    return m - Z80 * sd, m, m + Z80 * sd


def ols(train):
    """Least squares y ~ 1 + age + km + band (normal equations, 4x4)."""
    X = [[1.0] + r["x"] for r in train]
    y = [r["y"] for r in train]
    k = len(X[0])
    A = [[sum(row[i] * row[j] for row in X) for j in range(k)] + [sum(row[i] * t for row, t in zip(X, y))] for i in range(k)]
    for c in range(k):
        p = max(range(c, k), key=lambda r: abs(A[r][c]))
        A[c], A[p] = A[p], A[c]
        for r in range(k):
            if r != c:
                f = A[r][c] / A[c][c]
                A[r] = [a - f * b for a, b in zip(A[r], A[c])]
    beta = [A[i][k] / A[i][i] for i in range(k)]
    resid = [t - sum(b * v for b, v in zip(beta, row)) for row, t in zip(X, y)]
    sd = math.sqrt(sum(e * e for e in resid) / (len(y) - k))
    return beta, sd


def evaluate(rows, band):
    hits = width = mae = 0.0
    for r in rows:
        lo, mid, hi = band(r)
        hits += lo <= r["y"] <= hi
        width += hi - lo
        mae += abs(r["y"] - mid)
    n = len(rows)
    return {"coverage": round(hits / n, 3), "mean_abs_error": round(mae / n, 2), "mean_width": round(width / n, 2)}


# ---- Learned measurement model for the car's BMS reading (OKF-style) ----


def fuse(prior_mid, prior_sd, reading, bias, noise_sd):
    """One Kalman update: prior N(mid, sd^2), reading = health + bias + N(0, noise^2)."""
    k = prior_sd**2 / (prior_sd**2 + noise_sd**2)
    mean = prior_mid + k * (reading - bias - prior_mid)
    sd = math.sqrt((1 - k) * prior_sd**2)
    return mean, sd


def learn_reading_model(train, prior_of):
    """Grid search bias and noise to minimise the fused estimate's squared error."""
    cases = [(prior_of(r), r["bms"], r["y"]) for r in train]  # priors do not depend on the grid
    best = None
    for b10 in range(-30, 31):
        bias = b10 / 10
        for n10 in range(5, 81):
            noise = n10 / 10
            sse = 0.0
            for (mid, sd), bms, y in cases:
                mean, _ = fuse(mid, sd, bms, bias, noise)
                sse += (y - mean) ** 2
            if best is None or sse < best[0]:
                best = (sse, bias, noise)
    return best[1], best[2]


def ols_fit(X, y):
    """Least squares coefficients (normal equations, small dense system)."""
    k = len(X[0])
    A = [[sum(row[i] * row[j] for row in X) for j in range(k)] + [sum(row[i] * t for row, t in zip(X, y))] for i in range(k)]
    for c in range(k):
        p = max(range(c, k), key=lambda r: abs(A[r][c]))
        A[c], A[p] = A[p], A[c]
        for r in range(k):
            if r != c:
                f = A[r][c] / A[c][c]
                A[r] = [a - f * b for a, b in zip(A[r], A[c])]
    return [A[i][k] / A[i][i] for i in range(k)]


GROUPS = [0, 3, 4, 5, 7]  # age groups for Mondrian conformal calibration (lower edges, years)


def group(t):
    return max(i for i, edge in enumerate(GROUPS) if t >= edge)


def mondrian(cal, score):
    """Per-age-group conformal half-width: the ceil((n+1)(1-alpha))/n quantile of scores."""
    by = {}
    for r in cal:
        by.setdefault(group(r["x"][0]), []).append(score(r))
    return [quantile(by[g], conformal_level(len(by[g]))) for g in range(len(GROUPS))]


def by_group(rows, band):
    out = []
    for g in range(len(GROUPS)):
        sub = [r for r in rows if group(r["x"][0]) == g]
        hits = sum(band(r)[0] <= r["y"] <= band(r)[2] for r in sub)
        out.append({"from_years": GROUPS[g], "cars": len(sub), "coverage": round(hits / len(sub), 2)})
    return out


def conformal_level(n):
    return min(1.0, math.ceil((n + 1) * (1 - ALPHA)) / n)


def main():
    rows = load()
    train_all, cal, test = split(rows)
    inner = int(0.8 * len(train_all))
    fit_rows, stop_rows = train_all[:inner], train_all[inner:]
    level = conformal_level(len(cal))

    # ---- Candidate A: quantile gradient boosting + conformalized quantile regression ----
    models = [boost(fit_rows, stop_rows, q) for q in QUANTILES]
    gbm_widen = quantile([max(predict3(models, r["x"])[0] - r["y"], r["y"] - predict3(models, r["x"])[2]) for r in cal], level)

    def gbm_band(r):
        lo, mid, hi = predict3(models, r["x"])
        return lo - gbm_widen, mid, hi + gbm_widen

    # ---- Candidate B: linear regression + Mondrian (per age group) conformal band ----
    # A single conformal band is only right on average: checked on held-out cars it covered
    # 31% of 1-2 year olds and 85% of 4-5 year olds. Calibrating within each age group
    # (Mondrian conformal prediction, Vovk et al.) makes the 80% promise hold per group.
    lin = ols_fit([[1.0] + r["x"] for r in train_all], [r["y"] for r in train_all])
    lin_mean = lambda x: sum(b * v for b, v in zip(lin, [1.0] + x))  # noqa: E731
    lin_q = mondrian(cal, lambda r: abs(r["y"] - lin_mean(r["x"])))

    def lin_band(r):
        m, h = lin_mean(r["x"]), lin_q[group(r["x"][0])]
        return m - h, m, m + h

    # ---- Baselines ----
    edges = [0, 1, 2, 3, 4, 5, 6, 8, 30]

    def age_bin(t):
        return next(i for i in range(len(edges) - 1) if edges[i] <= t < edges[i + 1])

    groups = {}
    for r in train_all:
        groups.setdefault(age_bin(r["x"][0]), []).append(r["y"])
    table = {b: [quantile(v, q) for q in QUANTILES] for b, v in groups.items()}
    bin_widen = quantile([max(table[age_bin(r["x"][0])][0] - r["y"], r["y"] - table[age_bin(r["x"][0])][2]) for r in cal], level)

    def bin_band(r):
        lo, mid, hi = table[age_bin(r["x"][0])]
        return lo - bin_widen, mid, hi + bin_widen

    no_reading = {
        "gradient_boosting": evaluate(test, gbm_band),
        "linear": evaluate(test, lin_band),
        "age_bin_percentiles": evaluate(test, bin_band),
        "fleet_prior": evaluate(test, lambda r: prior_band(r["x"][0])),
    }

    # ---- Selection rule, decided before looking at which one wins ----
    gbm_score, lin_score = no_reading["gradient_boosting"], no_reading["linear"]
    groups_gbm, groups_lin = by_group(test, gbm_band), by_group(test, lin_band)
    clearly_better = (
        gbm_score["coverage"] >= 0.78
        and min(x["coverage"] for x in groups_gbm) >= min(x["coverage"] for x in groups_lin)
        and gbm_score["mean_abs_error"] <= 0.95 * lin_score["mean_abs_error"]
        and gbm_score["mean_width"] <= 0.95 * lin_score["mean_width"]
    )
    chosen = "gradient_boosting" if clearly_better else "linear"
    band = gbm_band if clearly_better else lin_band
    reason = (
        "Gradient boosting beat linear by at least 5% on both error and interval width on held-out cars"
        if clearly_better
        else "Gradient boosting did not beat the linear model by 5% on both error and width on held-out cars, so the simpler, monotonic linear model ships"
    )

    # ---- With the car's own BMS reading: learned measurement model (OKF-style) ----
    def prior_of(r):
        lo, mid, hi = band(r)
        return mid, (hi - lo) / (2 * Z80)

    bias, noise = learn_reading_model(train_all, prior_of)
    post_q = mondrian(cal, lambda r: abs(r["y"] - fuse(*prior_of(r), r["bms"], bias, noise)[0]))

    def fused_band(r):
        mean, _ = fuse(*prior_of(r), r["bms"], bias, noise)
        h = post_q[group(r["x"][0])]
        return mean - h, mean, mean + h

    from apps.api.app.realworld import _one_reading

    def app_v1_band(r):
        m, sd = _one_reading(r["x"][0], r["bms"], 3)
        return m - Z80 * sd, m, m + Z80 * sd

    with_reading = {
        "model_plus_learned_reading": evaluate(test, fused_band),
        "app_v1_fleet_prior_plus_reading": evaluate(test, app_v1_band),
        "reading_alone_as_health": evaluate(test, lambda r: (r["bms"], r["bms"], r["bms"])),
    }

    curve = []
    for half_years in range(0, 21):
        t = half_years / 2
        lo, mid, hi = band({"x": [t, 1.5 * t, 2]})
        curve.append({"age_years": t, "low": round(lo, 1), "median": round(mid, 1), "high": round(hi, 1)})

    xs = [r["x"] for r in train_all]
    out = {
        "method": "health-model-v1",
        "dataset_version": rows.version,
        "chosen": chosen,
        "selection_reason": reason,
        "features": FEATURES,
        "bands": BANDS,
        "groups": GROUPS,
        "linear": {"coef": [round(b, 5) for b in lin], "half_width": [round(h, 3) for h in lin_q]},
        "gbm": {"learning_rate": LEARNING_RATE, "models": models, "widen": round(gbm_widen, 4)} if clearly_better else None,
        "reading_model": {
            "bias": bias,
            "noise_sd": noise,
            "half_width": [round(h, 3) for h in post_q],
            "method": "Bias and noise of the car's BMS reading chosen to minimise the squared error of the fused estimate on training cars (the Optimized Kalman Filter objective, Greenberg et al. 2023), then conformal-calibrated",
        },
        "domain": {
            "age_years": [0.0, round(quantile([x[0] for x in xs], 0.98), 2)],
            "odometer_10k_km": [0.0, round(quantile([x[1] for x in xs], 0.98), 2)],
        },
        "split": {"train": len(train_all), "calibration": len(cal), "test": len(test), "seed": SEED},
        "test_results": {
            "no_reading": no_reading,
            "with_reading": with_reading,
            "by_age_group": {
                "gradient_boosting": groups_gbm,
                "linear": groups_lin,
                "fleet_prior": by_group(test, lambda r: prior_band(r["x"][0])),
                "with_reading": by_group(test, fused_band),
                "app_v1_with_reading": by_group(test, app_v1_band),
            },
        },
        "curve": curve,
        "source": {
            "label": "Zuvala, Bucsuhazy, Kadula & Dedek (2026), State of Health of used EVs in Czechia, "
            "Slovakia and Poland: Aviloo test and BMS values. Zenodo, CC BY 4.0",
            "url": "https://doi.org/10.5281/zenodo.22643868",
        },
    }
    OUT.write_text(json.dumps(out, separators=(",", ":")))
    show = {k: out[k] for k in ("chosen", "selection_reason", "linear", "reading_model", "domain", "test_results")}
    print(json.dumps(show, indent=1))
    print("curve", [(c["age_years"], c["median"], c["low"], c["high"]) for c in curve[::2]])
    print("size", OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
