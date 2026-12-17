"""Evaluate Model L on held-out vehicles (Turn 7.3; TECH_PLAN rules 5, 8, 9, 12).

    .venv-ml/bin/python -m scripts.ml.evaluate_model_l

Leave one vehicle out: for each labelled car, every parameter (OKF noise, rate prior, weak
first-test prior, usage adjuster, baseline error quantiles) is fitted on the other cars;
the held-out car's last reading is hidden and predicted from its earlier readings. The
predictions come from the serving code (apps/api/app/ml/model_l.py), so what is tested is
what would ship.

Methods, all with 80% ranges for the hidden reading:
- model_l: the Kalman filter.
- model_l2: version 2, with the wear rate and its spread from 1,645 used EVs and only the test
  noise fitted here (train_wear_rate.py; the used EVs are other cars, so nothing leaks).
- model_l_usage: version 1, with the LightGBM usage adjuster setting the prior rate.
- bayes_line (the model in use): today's forecast maths, the fleet prior line from
  apps/api/app/forecast.py (start 100 +/- 3, slope -2.3 +/- 1, Geotab) updated by the
  readings with the app's noise for an independent test, anchored at the first test.
- fleet_slope: the car's own level with the fleet-average slope of the other cars.
- car_line: a straight line through the car's earlier readings (flat with one reading).
Baselines without their own spread use the 80th percentile of absolute errors on the
other cars (leave-one-out within the training cars).

Also: one-step-ahead for every reading after the first (secondary, not used for
selection), years-to-80% coverage where a crossing is observed, and rule 9.
Writes docs/ml/reports/model_l.json.
"""

import json
import os
from datetime import date

os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np  # noqa: E402

from apps.api.app.domain import ALLOWANCE  # noqa: E402
from apps.api.app.forecast import MODEL_NOISE, PRIOR  # noqa: E402
from apps.api.app.ml import metrics, model_l  # noqa: E402
from scripts.ml import datasets, tracking  # noqa: E402
from scripts.ml import train_model_l as T  # noqa: E402

REPORT = T.REPORT
Z80 = 1.2816
BAYES_OBS_VAR = (ALLOWANCE["Independent test"] / 2) ** 2 + MODEL_NOISE**2
# Decision 15 Dec 2026: nine cars cannot support a model change (rule 9, small groups).
WATCH = (
    "The forecast's ranges may be too narrow on real repeat tests. Re-check when the drift "
    "monitor has 200 real diagnostic tests; widening the ranges needs a plan change"
)
LABEL = "9 RWTH fleet vehicles (Germany, 2014 to 2016), leave one vehicle out, last reading hidden"


# ---- methods: each returns (mid, sd or None) for a reading at time t from earlier readings


def kalman(params, earlier, t, rate_mean=None):
    p = dict(params)
    if "wear" in p:
        p["rate_prior"] = T.wear_prior(p["wear"], earlier)
    if rate_mean is not None:
        p["rate_prior"] = dict(p["rate_prior"], mean=rate_mean)
    fp = params["first_prior"]
    prior = {"health": fp["health"], "health_sd": fp["health_sd"], "t": earlier[0]["t"]}
    readings = [{"t": r["t"], "value": r["value"], "kind": r["kind"]} for r in earlier]
    state = model_l.run(readings, prior, p)
    mid, sd_trend = model_l.at(state, t - state["t"], p["process_noise"])
    r_sd = model_l.noise_of(p, "capacity_test")
    return mid, (sd_trend**2 + r_sd**2) ** 0.5


def bayes_line(earlier, t):
    """forecast.fit's closed form with the fleet prior, anchored at the first test."""
    p0a, p0b = 1 / PRIOR["start_sd"] ** 2, 1 / PRIOR["slope_sd"] ** 2
    l11, l12, l22 = p0a, 0.0, p0b
    e1, e2 = p0a * PRIOR["start"], p0b * PRIOR["slope"]
    for r in earlier:
        w = 1 / BAYES_OBS_VAR
        l11 += w
        l12 += w * r["t"]
        l22 += w * r["t"] ** 2
        e1 += w * r["value"]
        e2 += w * r["value"] * r["t"]
    det = l11 * l22 - l12 * l12
    c11, c12, c22 = l22 / det, -l12 / det, l11 / det
    m0, m1 = c11 * e1 + c12 * e2, c12 * e1 + c22 * e2
    var = c11 + 2 * t * c12 + t * t * c22 + BAYES_OBS_VAR
    return m0 + m1 * t, var**0.5


def fleet_slope(rate, earlier, t):
    level = sum(r["value"] - rate * r["t"] for r in earlier) / len(earlier)
    return level + rate * t, None


def car_line(earlier, t):
    s = T.slope(earlier)
    if s is None:
        return earlier[-1]["value"], None
    mt = sum(r["t"] for r in earlier) / len(earlier)
    my = sum(r["value"] for r in earlier) / len(earlier)
    return my + s * (t - mt), None


def _q80(errors):
    e = sorted(abs(x) for x in errors)
    return float(np.quantile(e, 0.8)) if e else None


def inner_q80(train, fn):
    """80th percentile absolute error of fn on the training cars' own last readings."""
    errs = []
    for car, rs in train.items():
        if len(rs) < 2:
            continue
        others = {k: v for k, v in train.items() if k != car}
        mid, _ = fn(others, rs[:-1], rs[-1]["t"])
        errs.append(rs[-1]["value"] - mid)
    return _q80(errs)


# ---- evaluation ----------------------------------------------------------------------


def fold(cars, usage, held, wear):
    """All method predictions for the held-out car's hidden readings."""
    train = {k: v for k, v in cars.items() if k != held}
    params = T.params_for(train)
    rate = params["rate_prior"]["mean"]
    params2 = T.params_v2(train, wear)
    booster, _ = T.fit_adjuster(train, usage)
    adj_rate = float(booster.predict(np.array([usage[held]]))[0]) if held in usage else rate
    q_fleet = inner_q80(train, lambda o, e, t: fleet_slope(T.rate_prior(o)["mean"], e, t))
    q_line = inner_q80(train, lambda o, e, t: car_line(e, t))
    rs = cars[held]
    out = {"params": params, "params2": params2, "adjusted_rate": adj_rate, "rows": []}
    for k in range(1, len(rs)):
        earlier, target = rs[:k], rs[k]
        t = target["t"]
        preds = {
            "model_l": kalman(params, earlier, t),
            "model_l2": kalman(params2, earlier, t),
            "model_l_usage": kalman(params, earlier, t, rate_mean=adj_rate),
            "bayes_line": bayes_line(earlier, t),
        }
        mid, _ = fleet_slope(rate, earlier, t)
        preds["fleet_slope"] = (mid, q_fleet / Z80)
        mid, _ = car_line(earlier, t)
        preds["car_line"] = (mid, q_line / Z80)
        out["rows"].append({"k": k, "last": k == len(rs) - 1, "t": t, "y": target["value"], "preds": preds, "span": earlier[-1]["t"] - earlier[0]["t"]})
    return out


def as_metric_rows(results, method, last_only=True):
    rows = []
    for car, res in results.items():
        for r in res["rows"]:
            if last_only and not r["last"]:
                continue
            mid, sd = r["preds"][method]
            rows.append((car, r["y"], mid - Z80 * sd, mid, mid + Z80 * sd, r["t"]))
    return rows


def crossing_coverage(cars, results):
    """Years-to-80% coverage needs cars whose tests cross 80%; count them."""
    crossed = [c for c, rs in cars.items() if rs[0]["value"] >= 80 and min(r["value"] for r in rs) < 80]
    return {
        "cars_with_observed_crossing": len(crossed),
        "coverage": None,
        "note": "Not evaluable: no labelled car's tests fall below 80%" if not crossed else "See rows",
    }


METHODS = ["model_l2", "model_l", "model_l_usage", "bayes_line", "fleet_slope", "car_line"]
NAMES = {
    "model_l2": "Model L version 2 (wear rate from used EVs)",
    "model_l": "Model L (Kalman filter)",
    "model_l_usage": "Model L with the usage adjuster",
    "bayes_line": "Today's Bayesian line (in use)",
    "fleet_slope": "Fleet-average slope",
    "car_line": "Per-car straight line",
}


def evaluate(cars=None, usage=None, n_boot=metrics.BOOTSTRAP):
    version = None if cars else datasets.current_id("life-rwth")
    cars = cars or T.load()
    usage = usage if usage is not None else T.load_usage()
    wear = T.wear()
    results = {car: fold(cars, usage, car, wear) for car in cars if len(cars[car]) >= 2}
    primary = {m: as_metric_rows(results, m) for m in METHODS}
    secondary = {m: as_metric_rows(results, m, last_only=False) for m in METHODS}
    summary = {m: metrics.summarize(primary[m], seed=7, n=n_boot) for m in METHODS}
    for m in METHODS:
        inside = sum(1 for _, y, lo, _, hi, _ in primary[m] if lo <= y <= hi)
        summary[m].update(inside=inside, interval_score=metrics.interval_score(primary[m]), coverage_wilson=metrics.wilson(inside, len(primary[m])))
    one_step = {m: metrics.summarize(secondary[m], seed=11, n=n_boot) for m in METHODS}
    incumbent = "bayes_line"
    for m in METHODS:
        if m != incumbent:
            summary[m]["improvement_vs_in_use"] = metrics.paired_improvement_ci(primary[incumbent], primary[m], seed=13, n=n_boot)
    cand = dict(summary["model_l"], improvement=summary["model_l"]["improvement_vs_in_use"])
    passes, reasons = metrics.selection_passes(cand, summary[incumbent])
    cand2 = dict(summary["model_l2"], improvement=summary["model_l2"]["improvement_vs_in_use"])
    passes2, reasons2 = metrics.selection_passes(cand2, summary[incumbent])

    def beaten_by(m):
        return {b: summary[m]["mean_abs_error"] < summary[b]["mean_abs_error"] for b in ("bayes_line", "fleet_slope", "car_line")}

    beats = beaten_by("model_l")
    adj = dict(summary["model_l_usage"], improvement=metrics.paired_improvement_ci(primary["model_l"], primary["model_l_usage"], seed=17, n=n_boot))
    adj_passes, adj_reasons = metrics.selection_passes(adj, summary["model_l"])
    noise = [(car, r["params"]["noise_sd"]["capacity_test"], r["params"]["process_noise"][1][1]) for car, r in results.items()]
    return {
        "model": "model_l",
        "version": T.VERSION,
        "as_of": date.today().isoformat(),
        "datasets": T.DATASETS,
        "dataset_version": version,
        "held_out": {"label": LABEL, "vehicles": len(results), "rows": len(primary["model_l"]), "kind": "leave one vehicle out"},
        "range": "80%",
        "methods": {m: dict(summary[m], name=NAMES[m]) for m in METHODS},
        "one_step_ahead": {
            "note": "Every reading after a car's first, predicted from the readings before it. Secondary; not used for selection.",
            "methods": {m: dict(one_step[m], name=NAMES[m]) for m in METHODS},
        },
        "years_to_80": crossing_coverage(cars, results),
        "beats_baselines": beats,
        "selection": {"incumbent": incumbent, "passes": passes, "reasons": reasons},
        "selection_v2": {"incumbent": incumbent, "passes": passes2, "reasons": reasons2, "beats_baselines": beaten_by("model_l2")},
        "wear_rate": {"version": wear["version"], "dataset_version": wear["dataset_version"]},
        "adjuster": {"incumbent": "model_l", "passes": adj_passes, "reasons": adj_reasons,
                     "params": {k: v for k, v in T.PARAMS_LGBM.items() if k not in ("verbose",)}},
        "ship_when": {
            "beats_all_three_baselines": all(beats.values()),
            "years_to_80_coverage_within_5_points": None,
            "validated_on_tekion_repeat_readings": False,
        },
        "fold_noise": [{"held_out": c, "capacity_test_sd": round(sd, 3), "rate_process_var": round(q, 5), "v2_capacity_test_sd": round(results[c]["params2"]["noise_sd"]["capacity_test"], 3)} for c, sd, q in noise],
        "per_car": [
            {"car": car, "y": r["y"], "t": round(r["t"], 2), **{m: round(r["preds"][m][0], 2) for m in METHODS}}
            for car, res in results.items() for r in res["rows"] if r["last"]
        ],
        "watch": WATCH,
        "notes": [
            "Health is % of the best tested pack of the same model in the dataset (docs/ml/trajectories.md).",
            "9 vehicles: every interval is wide, and one car changes the averages a lot.",
            "No car's tests reach 80%, so years-to-80% coverage cannot be checked on this data.",
        ],
    }


def main():
    report = evaluate()
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    tracking.log_run("model_l", params={"vehicles": report["held_out"]["vehicles"]}, report=report, artifacts=[REPORT])
    print(f"{'method':32} {'MAE':>6} {'95% CI':>16} {'cover':>6} {'width':>6}")
    for m, s in report["methods"].items():
        print(f"{s['name']:32} {s['mean_abs_error']:6} {str(s['mean_abs_error_ci']):>16} {s['coverage']:6} {s['mean_width']:6}")
    print("one step ahead:")
    for m, s in report["one_step_ahead"]["methods"].items():
        print(f"  {s['name']:30} {s['mean_abs_error']:6} {str(s['mean_abs_error_ci']):>16} {s['coverage']:6} {s['mean_width']:6}")
    print("rule 9:", report["selection"]["passes"])
    for k in ("selection", "selection_v2"):
        print(k, report[k]["passes"], *report[k]["reasons"], sep="\n  - ")
    print("interval score:", {m: s["interval_score"] for m, s in report["methods"].items()})
    print("usage adjuster rule 9:", report["adjuster"]["passes"])
    print("beats baselines:", report["beats_baselines"])


if __name__ == "__main__":
    main()
