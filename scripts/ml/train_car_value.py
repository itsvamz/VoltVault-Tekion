"""Car value: LightGBM against a plain regression on used-EV adverts (data plan step 10).

    OMP_NUM_THREADS=1 .venv-ml/bin/python -m scripts.ml.train_car_value

Both learn the log of the asking price from make, model, age, mileage, power, country and which
of the two snapshots the advert is from. Both give an 80% range by the same conformal step.

- Regression (statsmodels): an effect per model with 10 or more adverts (fewer: one for its make),
  age and age squared, mileage, power, country and snapshot.
- LightGBM: quantiles 10/50/90. Price never rises with age or mileage and never falls with power.
  It reads make, model and country as the regression's effects, learned inside the same fold.

Scores are from 5-fold cross-validation repeated 3 times, always on cars the fold never saw.
LightGBM is shown to managers only if it passes the same conditions as rule 9 against the
regression. Settings were fixed before the first score. Report: docs/ml/reports/car_value.json.
"""

import json
import math
import os
import random
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")

from scripts.ml import car_value as V  # noqa: E402
from apps.api.app.ml import metrics  # noqa: E402
from scripts.ml import datasets, tracking  # noqa: E402

DATASETS = ["autoscout24-2025-11", "germany-used-cars-2023"]
ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs/ml/reports/car_value.json"
LATE = "autoscout24-2025-11"
VERSION = "car-value-v1"
SEED = 20261204
QUANTILES = (0.1, 0.5, 0.9)
PARAMS = {"learning_rate": 0.1, "num_leaves": 15, "min_data_in_leaf": 20, "lambda_l2": 1.0, "verbose": -1, "num_threads": 1,
          "seed": SEED, "deterministic": True, "force_row_wise": True, "monotone_constraints_method": "advanced"}
MONOTONE = [0, -1, -1, 1, 0, 0]
MAX_ROUNDS, PATIENCE = 2000, 40


def cars(rows):
    out = []
    for r in rows:
        year, month = map(int, r["extra"]["registered"].split("-"))
        seen = r["observed_on"]
        age = (seen.year - year) + (seen.month - month) / 12
        if age < 0:
            continue  # registered after the advert was collected: a date typed wrongly
        out.append({"id": r["car_key"], "make": r["make"], "model": r["model"], "age_years": age, "odometer_km": r["odometer_km"],
                    "power_kw": r["power_kw"], "country": r["country"], "late": int(r["source"] == LATE),
                    "pack_kwh": r["pack_kwh"], "y": math.log(float(r["price"])), "price": float(r["price"])})
    return out


# ---- regression --------------------------------------------------------------------


def columns(train):
    models, countries = {}, {}
    for c in train:
        models[V.key(c["make"], c["model"])] = models.get(V.key(c["make"], c["model"]), 0) + 1
        countries[c["country"]] = countries.get(c["country"], 0) + 1
    known = {k for k, n in models.items() if n >= V.MIN_CARS}
    return {"model": sorted(known), "make": sorted({k.split("|")[0] for k in models if k not in known}),
            "country": sorted(k for k in countries if k and k != "DE")}


def design(cols, car, power):
    k = V.key(car["make"], car["model"])
    known = k in cols["model"]
    age, km = car["age_years"], car["odometer_km"] / 10000
    return ([age, age * age, km, math.log(car["power_kw"]) if car["power_kw"] else power, 0.0 if car["power_kw"] else 1.0, float(car["late"])]
            + [float(k == m) for m in cols["model"]] + [float(not known and V.name(car["make"]) == m) for m in cols["make"]]
            + [float(car["country"] == c) for c in cols["country"]])


def regression(train):
    import numpy as np
    import statsmodels.api as sm

    cols = columns(train)
    known = [math.log(c["power_kw"]) for c in train if c["power_kw"]]
    power = sum(known) / len(known)
    fit = sm.OLS(np.array([c["y"] for c in train]), np.array([design(cols, c, power) for c in train])).fit()
    b = [float(v) for v in fit.params]
    at, effects = 6, {}
    for group in ("model", "make", "country"):
        effects[group] = {name: round(v, 5) for name, v in zip(cols[group], b[at:at + len(cols[group])])}
        at += len(cols[group])
    # A make with no effect of its own takes the middle of its models; a new make, of all models.
    for k in cols["model"]:
        effects["make"].setdefault(k.split("|")[0], _middle([v for m, v in effects["model"].items() if m.split("|")[0] == k.split("|")[0]]))
    effects["other"] = _middle(list(effects["model"].values()))

    def predict(car):
        known = V.key(car["make"], car["model"]) in effects["model"] or V.name(car["make"]) in cols["make"]
        return sum(x * v for x, v in zip(b, design(cols, car, power))) + (0.0 if known else V.effect(effects, car))

    return predict, effects


def _same(boosters, models, X):
    """The pure-Python trees must give LightGBM's own numbers, also where the power is missing."""
    import numpy as np

    for b, m in zip(boosters, models):
        for x, want in zip(X, b.predict(np.array(X), raw_score=True, num_iteration=b.best_iteration or None)):
            if abs(V.predict_trees(m, x) - want) > 1e-9:
                raise SystemExit("The served trees do not match LightGBM")


def _middle(values):
    return sorted(values)[len(values) // 2]


# ---- LightGBM ----------------------------------------------------------------------


def trees(train, effects, rounds=None):
    import lightgbm as lgb
    import numpy as np

    cut = int(0.8 * len(train))
    rows, stop = train[:cut], train[cut:]
    X, y = np.array([V.features(effects, c) for c in rows]), np.array([c["y"] for c in rows])
    Xs, ys = np.array([V.features(effects, c) for c in stop]), np.array([c["y"] for c in stop])
    out = []
    for q in QUANTILES:
        base = float(np.quantile(y, q))

        def pinball(preds, data, q=q):
            return np.where(data.get_label() < preds, 1.0 - q, -q), np.ones_like(preds)

        p = dict(PARAMS, objective=pinball, metric="quantile", alpha=q, monotone_constraints=MONOTONE)
        data = lgb.Dataset(X, y, init_score=np.full(len(y), base))
        valid = lgb.Dataset(Xs, ys, init_score=np.full(len(ys), base), reference=data)
        b = lgb.train(p, data, num_boost_round=rounds or MAX_ROUNDS, valid_sets=[valid], callbacks=[lgb.early_stopping(PATIENCE, verbose=False)])
        b.base = base
        out.append(b)
    return out


def margin(scores, level=0.8):
    """The conformal step: how far a range must move so that `level` of unseen cars fall inside."""
    s = sorted(scores)
    return s[min(len(s) - 1, math.ceil((len(s) + 1) * level) - 1)]


def fit(train, seed):
    """Both methods on the same cars. A fifth is kept back to set the ranges of both."""
    order = train[:]
    random.Random(f"{SEED}:{seed}").shuffle(order)
    cut = int(0.8 * len(order))
    learn, cal = order[:cut], order[cut:]
    line, effects = regression(learn)
    w = margin(abs(c["y"] - line(c)) for c in cal)
    boosters = trees(learn, effects)
    params = {"models": [{"base": b.base, "tree_info": b.dump_model(num_iteration=b.best_iteration or None)["tree_info"]} for b in boosters],
              "effects": effects, "margin": 0.0}

    def miss(c):
        lo, _, hi = V.band(params, V.features(effects, c))
        return max(lo - c["y"], c["y"] - hi)

    params["margin"] = margin([miss(c) for c in cal])
    _same(boosters, params["models"], [V.features(effects, c) for c in cal[:50]])
    return {"regression": lambda c: (line(c) - w, line(c), line(c) + w),
            "lightgbm": lambda c: V.band(params, V.features(effects, c))}


# ---- scores ------------------------------------------------------------------------


def score(table, key):
    """Error, coverage and width in points of log price times 100, close to percent of the price."""
    return metrics.summarize([(c["id"], 100 * c["y"], *(100 * v for v in r[key]), c["age_years"]) for c, r in table])


def plain(table, key):
    off = sorted(abs(math.exp(r[key][1]) / c["price"] - 1) for c, r in table)
    return {"cars": len({c["id"] for c, _ in table}), "median_error_percent": round(100 * off[len(off) // 2], 1),
            "within_10_percent": round(sum(o <= 0.1 for o in off) / len(off), 3)}


def crossval(data):
    table = []
    for rep, fold, train, test in metrics.grouped_kfold([c["id"] for c in data], seed=SEED):
        f = fit([data[i] for i in train], f"{rep}:{fold}")
        table += [(data[i], {m: f[m](data[i]) for m in ("regression", "lightgbm")}) for i in test]
        print(f"repeat {rep + 1}, fold {fold + 1} of 5")
    return table


def older_to_newer(data):
    """Learn from June 2023 only, then price the German adverts of November 2025."""
    past = [c for c in data if not c["late"]]
    known = {k for k, n in _count(past).items() if n >= V.MIN_CARS}
    now = [c for c in data if c["late"] and c["country"] == "DE" and V.key(c["make"], c["model"]) in known]
    f = fit(past, "older")
    off = sorted(f["lightgbm"](c)[1] - c["y"] for c in now)
    return {"cars": len(now), "coverage": round(sum(lo <= c["y"] <= hi for c in now for lo, _, hi in [f["lightgbm"](c)]) / len(now), 3),
            "median_gap_percent": round(100 * (math.exp(off[len(off) // 2]) - 1), 1)}


def _count(data):
    out = {}
    for c in data:
        out[V.key(c["make"], c["model"])] = out.get(V.key(c["make"], c["model"]), 0) + 1
    return out


def main():
    version, rows = datasets.load("adverts-ev")
    data = cars(rows)
    table = crossval(data)
    out = {m: score(table, m) for m in ("regression", "lightgbm")}
    as_rows = {m: [(c["id"], 100 * c["y"], *(100 * v for v in r[m]), c["age_years"]) for c, r in table] for m in out}
    out["lightgbm"]["improvement"] = metrics.paired_improvement_ci(as_rows["regression"], as_rows["lightgbm"])
    passes, reasons = metrics.selection_passes(out["lightgbm"], out["regression"])
    parts = {"2023 Germany": lambda c: not c["late"], "2025 Europe": lambda c: c["late"]}
    report = {
        "model": "Car value", "version": VERSION, "dataset": {"version": version, "rows": len(rows), "used": len(data), "registered_after_the_advert": len(rows) - len(data)},
        "target": "asking price in euros, learned as its logarithm", "unit": "points of log price times 100, close to percent",
        "method": "5-fold cross-validation repeated 3 times; every score is on cars the fold never saw",
        "cross_validation": out, "plain": {m: {"all": plain(table, m), **{k: plain([t for t in table if f(t[0])], m) for k, f in parts.items()}} for m in out},
        "learned_2023_tested_2025": older_to_newer(data), "rule": metrics.RULE, "passes": passes, "reasons": reasons,
        "limits": ["Asking prices, not sale or trade-in prices", "Two moments only: June 2023 (Germany) and November 2025 (seven countries)",
                   "The 2025 file is mostly Porsche, Audi, BMW and Mercedes-Benz", "No US cars"],
    }
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    for m in out:
        print(m, {k: out[m][k] for k in ("mean_abs_error", "coverage", "mean_width")}, report["plain"][m]["all"])
    print("passes:", passes, *reasons, sep="\n  ")
    tracking.log_run("car_value", params={**{k: v for k, v in PARAMS.items()}}, report=report, artifacts=[REPORT])


if __name__ == "__main__":
    main()
