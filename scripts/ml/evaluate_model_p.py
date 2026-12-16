"""Evaluate Model P on held-out trade-ins (Turn 8; TECH_PLAN Model P "How it's tested").

    .venv-ml/bin/python -m scripts.ml.evaluate_model_p [--data SYNTHETIC.json] [--out PATH]

Steps, all on real measured trade-ins (synthetic files are refused unless --out points
outside docs/, for pipeline checks):
1. Data-volume gate: 300 measured trade-ins pooled, 50 per model for a model's own
   health effect. Below it the report says "not evaluated" and nothing is fitted.
2. Time split: the latest 3 calendar months are held out (leakage guard in hedonic.py).
   Split conformal: the last 3 months of the training window calibrate the 90% range.
3. Fits, side by side (log ACV on age, mileage, model, region, calendar month, a time
   trend and health):
   - measured_ipw (primary): measured trade-ins weighted by 1 / P(measured);
   - measured: the same, unweighted;
   - all_naive: measured and Model H-estimated health together, no correction;
   - all_eiv: the same with regression calibration of the estimated health.
4. The rule baseline: the same regression without health, plus the rule's battery
   adjustment (health minus a typical car's, times pack kWh x cost per kWh / 100).
5. LightGBM challenger on the same features; kept only if it passes rule 9.
6. Health coefficient stability across rolling time splits.
7. Ship rules (TECH_PLAN Model P): coefficient stable with a CI that excludes zero; error
   beats the rule (paired bootstrap CI excludes zero); 90% coverage within 5 points.
statsmodels fits the primary model; its coefficients must match the pure-Python core.
"""

import argparse
import json
import math
import os
import random
from datetime import date
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")

from apps.api.app.domain import POLICY  # noqa: E402
from apps.api.app.measurement import is_label  # noqa: E402
from apps.api.app.ml import hedonic as H  # noqa: E402
from scripts.ml import datasets  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs/ml/reports/model_p.json"
DATASETS = ["tekion-trade-ins", "tekion-service-tests"]
CONSENT_GATED = True  # reads only rows exported through governance.training_rows
VERSION = "model-p-v1"
HOLDOUT_MONTHS = 3
STABLE_CV = 0.5  # coefficient of variation of the health coefficient across rolling splits
COVERAGE_TARGET = 0.9
COVERAGE_TOLERANCE = 0.05
BOOT = 1000
SEED = 20261215
PARAMS_LGBM = {"objective": "regression", "num_leaves": 8, "min_data_in_leaf": 20, "learning_rate": 0.05,
               "n_estimators": 200, "verbose": -1, "seed": SEED, "deterministic": True}


def fit(rows, spec, weights=None, health=None):
    X = H.design(rows, spec, health)
    y = [math.log(r["acv"]) for r in rows]
    return H.wls(X, y, weights)


def coef(f, spec, name="health"):
    i = H.names(spec).index(name)
    se = math.sqrt(max(f["cov_hc1"][i][i], 0.0))
    b = f["beta"][i]
    return {"estimate": b, "se": se, "ci95": [b - 1.96 * se, b + 1.96 * se]}


def predict(beta, rows, spec, health=None):
    return [math.exp(sum(b * x for b, x in zip(beta, xr))) for xr in H.design(rows, spec, health)]


def conformal(train, fit_fn, months=HOLDOUT_MONTHS):
    """90% quantiles of log residuals on the last `months` of the training window."""
    inner_train, cal = H.time_split(train, months)
    if len(inner_train) < 10 or len(cal) < 5:
        return None
    predictor = fit_fn(inner_train)
    if predictor is None:
        return None
    res = sorted(math.log(r["acv"]) - math.log(p) for r, p in zip(cal, predictor(cal)))
    n = len(res)
    lo_k = max(0, math.floor(0.05 * (n + 1)) - 1)
    hi_k = min(n - 1, math.ceil(0.95 * (n + 1)) - 1)
    return [res[lo_k], res[hi_k]]


def ols_predictor(weighted):
    def build(train):
        measured = [r for r in train if r["measured"]]
        if len(measured) < 10:
            return None
        spec = H.spec_for(measured)
        w = H.ipw_weights(train)[0] if weighted else None
        f = fit(measured, spec, w)
        if f is None:
            return None
        return lambda rows: predict(f["beta"], rows, spec)
    return build


def rule_per_point(r):
    kwh = r.get("pack_kwh")
    cost = POLICY.get("pack_cost_per_kwh")
    return kwh * cost / 100 if kwh and cost else POLICY["dollars_per_point"]


def rule_predictor(train):
    """Hedonic value without health + the rule's battery adjustment against a typical car."""
    from apps.api.app import health_model

    measured = [r for r in train if r["measured"]]
    if len(measured) < 10:
        return None
    spec = H.spec_for(measured)
    i = H.names(spec).index("health")
    X = [x[:i] + x[i + 1:] for x in H.design(measured, dict(spec, health_by_model=[]))]
    f = H.wls(X, [math.log(r["acv"]) for r in measured])
    if f is None:
        return None

    def run(rows):
        out = []
        for r in rows:
            x = H.row_x(r, dict(spec, health_by_model=[]))
            x = x[:i] + x[i + 1:]
            base = math.exp(sum(b * v for b, v in zip(f["beta"], x)))
            typical = health_model.estimate(r["age_years"], r["miles"])["estimate"]
            out.append(base + (r["health"] - typical) * rule_per_point(r))
        return out
    return run


def scores(test, preds, q):
    errs = [abs(r["acv"] - p) for r, p in zip(test, preds)]
    inside = None
    if q:
        inside = sum(1 for r, p in zip(test, preds) if p * math.exp(q[0]) <= r["acv"] <= p * math.exp(q[1]))
    return {
        "rows": len(test), "mean_abs_error": round(sum(errs) / len(errs), 1),
        "coverage_90": round(inside / len(test), 3) if inside is not None else None,
        "inside": inside, "coverage_wilson": _wilson(inside, len(test)) if inside is not None else None,
    }


def _wilson(k, n):
    from apps.api.app.ml.metrics import wilson

    return wilson(k, n)


def paired_ci(test, a, b, n=BOOT, seed=SEED):
    """Mean of |err_a| - |err_b| (positive: b better) with a bootstrap 95% interval."""
    d = [abs(r["acv"] - x) - abs(r["acv"] - y) for r, x, y in zip(test, a, b)]
    rng = random.Random(seed)
    stats = sorted(sum(d[rng.randrange(len(d))] for _ in d) / len(d) for _ in range(n))
    return {"improvement": round(sum(d) / len(d), 1), "ci95": [round(stats[int(0.025 * n)], 1), round(stats[int(0.975 * n) - 1], 1)]}


def variants(rows):
    """The four health-coefficient fits on all rows, with and without IPW and EIV."""
    measured = [r for r in rows if r["measured"]]
    spec = H.spec_for(measured)
    out = {}
    w, _, prop = H.ipw_weights(rows)
    out["measured_ipw"] = coef(fit(measured, spec, w), spec)
    out["measured"] = coef(fit(measured, spec), spec)
    spec_all = dict(H.spec_for(rows, measured), health_by_model=[])
    out["all_naive"] = coef(fit(rows, spec_all), spec_all)
    corrected, info = H.regression_calibration(rows, spec_all)
    out["all_eiv"] = dict(coef(fit(rows, spec_all, health=corrected), spec_all), correction=info)
    for k in out:
        out[k] = {kk: ([round(x, 6) for x in v] if isinstance(v, list) else round(v, 6) if isinstance(v, float) else v) for kk, v in out[k].items()}
    return out, spec, w, prop


def statsmodels_check(rows, spec, w):
    import numpy as np
    import statsmodels.api as sm

    measured = [r for r in rows if r["measured"]]
    X = np.array(H.design(measured, spec))
    y = np.array([math.log(r["acv"]) for r in measured])
    res = sm.WLS(y, X, weights=np.array(w)).fit(cov_type="HC1")
    core = fit(measured, spec, w)
    gap = float(max(abs(a - b) for a, b in zip(res.params, core["beta"])))
    i = H.names(spec).index("health")
    return {"max_coefficient_gap": gap, "agrees": gap < 1e-6,
            "health": {"estimate": float(res.params[i]), "ci95": [float(x) for x in res.conf_int(0.05)[i]]}}


def lightgbm_challenger(train, test, ols_preds, q_ols):
    import lightgbm as lgb
    import numpy as np

    measured = [r for r in train if r["measured"]]
    spec = H.spec_for(measured)
    X = np.array(H.design(measured, spec))
    y = np.array([math.log(r["acv"]) for r in measured])
    params = dict(PARAMS_LGBM)
    n = params.pop("n_estimators")
    booster = lgb.train(params, lgb.Dataset(X, y), num_boost_round=n)
    preds = [float(math.exp(v)) for v in booster.predict(np.array(H.design(test, spec)))]
    s = scores(test, preds, q_ols)
    imp = paired_ci(test, ols_preds, preds)
    return dict(s, improvement_vs_ols=imp, kept=imp["ci95"][0] > 0 and s["mean_abs_error"] <= 0.95 * scores(test, ols_preds, q_ols)["mean_abs_error"])


def stability(rows):
    out = []
    for train, test in H.rolling_splits(rows, HOLDOUT_MONTHS):
        measured = [r for r in train if r["measured"]]
        if len(measured) < 20:
            continue
        spec = H.spec_for(measured)
        w = H.ipw_weights(train)[0]
        f = fit(measured, spec, w)
        if f is None:
            continue
        c = coef(f, spec)
        out.append({"train_until": max(r["date"] for r in train), "estimate": round(c["estimate"], 6), "ci95": [round(x, 6) for x in c["ci95"]]})
    est = [s["estimate"] for s in out]
    if len(est) < 2:
        return {"splits": out, "stable": False, "reason": "Fewer than 2 rolling splits with enough measured trade-ins"}
    mean = sum(est) / len(est)
    sd = (sum((e - mean) ** 2 for e in est) / (len(est) - 1)) ** 0.5
    same_sign = all(e > 0 for e in est) or all(e < 0 for e in est)
    cv = sd / abs(mean) if mean else float("inf")
    return {"splits": out, "same_sign": same_sign, "coefficient_of_variation": round(cv, 3),
            "stable": same_sign and cv < STABLE_CV}


def evaluate(data):
    rows = data["rows"]
    gate = H.gate(rows) if not data.get("synthetic") else dict(H.gate([dict(r, synthetic=False) for r in rows]), synthetic=True)
    base = {"model": "P", "version": VERSION, "as_of": date.today().isoformat(), "synthetic": bool(data.get("synthetic")),
            "target": "log ACV at trade-in", "gate": gate, "datasets": DATASETS, "dataset_version": data.get("dataset_version")}
    if not gate["pooled_ready"]:
        return dict(base, status="not_evaluated",
                    reason=f"{gate['label']}; the plan needs {H.MIN_POOLED} before Model P is fitted",
                    ship=None)
    train, test = H.time_split(rows, HOLDOUT_MONTHS)
    test = [r for r in test if r["measured"]]
    ols = ols_predictor(True)(train)
    rule = rule_predictor(train)
    q_ols = conformal(train, ols_predictor(True))
    q_rule = conformal(train, rule_predictor)
    p_ols, p_rule = ols(test), rule(test)
    s_ols, s_rule = scores(test, p_ols, q_ols), scores(test, p_rule, q_rule)
    vs_rule = paired_ci(test, p_rule, p_ols)
    fits, spec, w, prop = variants(train)
    check = statsmodels_check(train, spec, w)
    stab = stability(rows)
    health = fits["measured_ipw"]
    ci_excludes_zero = health["ci95"][0] > 0 or health["ci95"][1] < 0
    ship = {
        "coefficient_stable_and_ci_excludes_zero": bool(stab["stable"] and ci_excludes_zero),
        "beats_rule": bool(vs_rule["ci95"][0] > 0),
        "coverage_within_5_points": bool(s_ols["coverage_90"] is not None and abs(s_ols["coverage_90"] - COVERAGE_TARGET) <= COVERAGE_TOLERANCE),
        "statsmodels_agrees": check["agrees"],
    }
    ship["passes"] = all(ship.values())
    return dict(
        base,
        status="evaluated",
        split={"holdout_months": HOLDOUT_MONTHS, "train": len(train), "test_measured": len(test),
               "train_until": max(r["date"] for r in train), "test_from": min(r["date"] for r in test)},
        health_coefficient=fits,
        value_of_one_point_at_median=round(sorted(r["acv"] for r in train)[len(train) // 2] * health["estimate"], 1),
        propensity={"models": prop["models"], "beta": [round(b, 4) for b in prop["beta"]],
                    "weights_sum": round(sum(w), 6), "measured": len(w)},
        statsmodels=check,
        held_out={"model_p": s_ols, "rule": s_rule, "improvement_vs_rule": vs_rule, "conformal_log_quantiles": q_ols},
        challenger_lightgbm=lightgbm_challenger(train, test, p_ols, q_ols),
        stability=stab,
        ship=ship,
        reason="Passed the ship rules" if ship["passes"] else "Did not pass the ship rules: " + ", ".join(k for k, v in ship.items() if k != "passes" and not v),
    )


def load(path=None):
    """Trade-ins from the training database, or a synthetic file for a pipeline check."""
    if path:
        return json.loads(Path(path).read_text())
    if not datasets.exists("trade-ins"):
        return {"rows": [], "synthetic": False, "dataset_version": None}
    version, records = datasets.load("trade-ins")
    rows = [{**r["extra"], "trade_id": r["source_ref"], "vin": r["car_key"], "date": r["observed_on"].isoformat(), "year": r["year"],
             "model": f"{r['make']} {r['model']}", "pack_kwh": r["pack_kwh"], "acv": float(r["price"]), "health": r["health"],
             "measured": is_label(r["health_method"]), "synthetic": False} for r in records]
    return {"rows": rows, "synthetic": False, "dataset_version": version}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, help="a synthetic file (export_trade_ins --include-synthetic)")
    parser.add_argument("--out", type=Path, default=REPORT)
    args = parser.parse_args()
    data = load(args.data)
    if data.get("synthetic") and (ROOT / "docs") in args.out.resolve().parents:
        raise SystemExit("Refusing to write a report from synthetic rows into docs/ (CLAUDE.md rule 10)")
    report = evaluate(data)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1) + "\n")
    print(report["status"], "-", report["reason"])


if __name__ == "__main__":
    main()
