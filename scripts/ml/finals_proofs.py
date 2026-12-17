"""Proofs for the Tekion Battery Network on real data (docs/finals/PLAN.md).

    .venv/bin/python -m scripts.ml.finals_proofs [--only learning|pooling|shape]

1. learning: Model H's linear model fitted on 50 to 1,645 cars, always scored on the same
   549 held-out cars.
2. pooling: each RWTH fleet car's last capacity test predicted from its earlier tests, with
   its own line only and with its own rate pooled with the other cars' rates.
3. shape: sqrt(age) in place of age, and both together, against the straight line (rule 9).

Nothing is tuned and nothing ships from here. Every choice below was fixed before the first
run. Pure Python and deterministic. Writes docs/ml/reports/finals_*.json and sections 1 to 3
of docs/finals/PROOFS.md, always from the reports on disk. Section 4 onward of that file is
kept as it is. To add a proof, add an entry to PROOFS.

The 549 cars were already used to choose a model, so they are development data (TECH_PLAN
rule 6), not a locked test.
"""

import argparse
import csv
import json
import math
import random
import re
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from apps.api.app.ml import metrics
from scripts import train_health_model as T
from scripts.ml import evaluate as E
from scripts.ml import h_common

DATASETS = ["zenodo-22643868", "bev-commercial-fleets"]
ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "docs/ml/reports"
PROOFS_MD = ROOT / "docs/finals/PROOFS.md"
TRAJECTORIES = ROOT / "docs/ml/trajectories.csv"
SEED = T.SEED
COMMAND = ".venv/bin/python -m scripts.ml.finals_proofs"
DEV_NOTE = (
    "The 549 cars are development data (TECH_PLAN rule 6): they were already used to choose "
    "the linear model, so this is not a locked test."
)


# ---- 1. Network learning curve -------------------------------------------------------

SIZES = (50, 100, 200, 500, 1000)
DRAWS = 20
FLAT = 0.02  # "close to full" = mean error within 2% of the full model's. Only a description.


def _scores(preds):
    n = len(preds)
    return {
        "mae": sum(abs(y - mid) for _, y, _, mid, _, _ in preds) / n,
        "coverage": sum(lo - metrics.EPS <= y <= hi + metrics.EPS for _, y, lo, _, hi, _ in preds) / n,
        "width": sum(hi - lo for _, _, lo, _, hi, _ in preds) / n,
    }


def _over_draws(scores):
    """Mean over draws, 2.5 to 97.5 percentile of the draws, and the worst draw."""
    col = {k: [s[k] for s in scores] for k in ("mae", "coverage", "width")}
    mean = {k: sum(v) / len(v) for k, v in col.items()}
    return {
        "mean_abs_error": round(mean["mae"], 3),
        "draw_interval_95": [round(T.quantile(col["mae"], q), 3) for q in (0.025, 0.975)],
        "worst_draw": round(max(col["mae"]), 3),
        "coverage": round(mean["coverage"], 3),
        "coverage_lowest_draw": round(min(col["coverage"]), 3),
        "mean_width": round(mean["width"], 3),
    }


def learning_curve(rows=None, sizes=SIZES, draws=DRAWS, n_boot=metrics.BOOTSTRAP):
    train, cal, test = T.split(rows if rows is not None else T.load())
    ids = list(range(len(test)))
    groups = {}
    for i, r in enumerate(test):
        groups.setdefault(T.group(r["x"][0]), []).append(i)
    big = {g: idx for g, idx in sorted(groups.items()) if len(idx) >= metrics.LARGE_GROUP}

    points, by_group = [], {g: [] for g in big}
    for n in (*sizes, len(train)):
        full = n == len(train)
        runs = []
        for d in range(1 if full else draws):
            sample = train if full else random.Random(f"{SEED}:learning:{n}:{d}").sample(train, n)
            runs.append(E.predictions(E.fit_linear(sample, cal), test, ids))
        point = {"cars": n, "draws": len(runs), **_over_draws([_scores(p) for p in runs])}
        if full:
            s = metrics.summarize(runs[0], seed=SEED, n=n_boot)
            point.update(draw_interval_95=None, car_bootstrap_95=s["mean_abs_error_ci"], coverage_ci=s["coverage_ci"])
        points.append(point)
        for g, idx in big.items():
            p = _over_draws([_scores([run[i] for i in idx]) for run in runs])
            if full:
                b = next(x for x in s["by_age_group"] if x["from_years"] == T.GROUPS[g])
                p.update(draw_interval_95=None, car_bootstrap_95=b["mean_abs_error_ci"], coverage_ci=b["coverage_ci"])
            by_group[g].append({"cars": n, "draws": len(runs), **p})

    last = points[-1]["mean_abs_error"]
    for p in points:
        p["above_full_pct"] = round(100 * (p["mean_abs_error"] / last - 1), 1)
    return {
        "proof": "network learning curve",
        "dataset": DATASETS[0],
        "model": "Model H, linear (age, odometer, pack-size band), same fitting code as the shipped model",
        "test": E.TEST_LABEL,
        "test_note": DEV_NOTE,
        "test_cars": len(test),
        "calibration_cars": len(cal),
        "seed": SEED,
        "intervals": {
            "draw_interval_95": "2.5 to 97.5 percentile of the mean absolute error across the random draws of "
            "training cars; the test cars stay fixed. Draws come from one pool of 1,645 cars, so large draws "
            "share many cars and their spread is narrower than it would be with new cars.",
            "car_bootstrap_95": "Full model only: 95% bootstrap interval that resamples the test cars. It answers "
            "a different question, so do not compare its width with the draw interval.",
        },
        "points": points,
        "by_age_group": [
            {"from_years": T.GROUPS[g], "to_years": T.GROUPS[g + 1] if g + 1 < len(T.GROUPS) else None,
             "test_cars": len(big[g]), "points": by_group[g]}
            for g in big
        ],
        "flat_from_cars": next(p["cars"] for p in points if p["mean_abs_error"] <= (1 + FLAT) * last),
        "flat_rule": "First size whose mean error is within 2% of the full model's",
    }


# ---- 2. Pooling on real fleet cars ---------------------------------------------------


def load_fleet(path=TRAJECTORIES):
    """car -> [(years since the car's first test, health)], in date order."""
    cars = {}
    with path.open(newline="") as fh:
        for r in csv.DictReader(fh):
            cars.setdefault(r["vehicle_id"], []).append((date.fromisoformat(r["date"]), float(r["value"])))
    return {c: [((d - min(rs)[0]).days / 365.25, v) for d, v in sorted(rs)] for c, rs in cars.items()}


def _line(rs):
    """Least squares: mean time, mean health, slope (None with one test), Sxx."""
    mt, my = sum(t for t, _ in rs) / len(rs), sum(y for _, y in rs) / len(rs)
    sxx = sum((t - mt) ** 2 for t, _ in rs)
    return mt, my, (sum((t - mt) * (y - my) for t, y in rs) / sxx if sxx else None), sxx


def cohort(cars):
    """Rate, spread and test noise of a set of cars.

    rate, spread: mean and SD of the cars' least-squares slopes (as Model L's rate prior).
    noise: pooled residual SD around each car's own line, n - 2 degrees of freedom a car.
    spread_without_noise: the spread after taking out what test noise alone would cause.
    """
    lines = [(rs, _line(rs)) for rs in cars.values() if len(rs) >= 2]
    slopes = [ln[2] for _, ln in lines]
    rate = sum(slopes) / len(slopes)
    var = sum((s - rate) ** 2 for s in slopes) / (len(slopes) - 1)
    sse = sum((y - my - s * (t - mt)) ** 2 for rs, (mt, my, s, _) in lines for t, y in rs)
    noise2 = sse / sum(len(rs) - 2 for rs, _ in lines)
    from_noise = sum(noise2 / ln[3] for _, ln in lines) / len(lines)
    return {"rate": rate, "spread": math.sqrt(var), "noise": math.sqrt(noise2),
            "spread_without_noise": math.sqrt(max(0.0, var - from_noise)), "cars": len(lines)}


def own_rate(earlier):
    """Slope of the line through the car's first test. Its precision is sum(t^2) / noise^2."""
    t0, y0 = earlier[0]
    s2 = sum((t - t0) ** 2 for t, _ in earlier)
    return (sum((t - t0) * (y - y0) for t, y in earlier) / s2 if s2 else None), s2


def pooled_rate(own, s2, rate, spread, noise):
    """(w x own + (1 - w) x cohort, w), with w = own precision / (own + cohort precision).

    Own precision is sum(t^2 / noise^2), in rate space. Multiply both precisions by 1/t^2
    and it reads in health points: 1/noise^2 a test against a cohort spread of spread x t.
    """
    if own is None or spread == 0:
        return rate, 0.0
    precision = s2 / noise**2
    w = precision / (precision + 1 / spread**2)
    return w * own + (1 - w) * rate, w


def _vs(base, cand, n_boot):
    better = sum(abs(a[1] - a[3]) > abs(b[1] - b[3]) + metrics.EPS for a, b in zip(base, cand))
    worse = sum(abs(a[1] - a[3]) < abs(b[1] - b[3]) - metrics.EPS for a, b in zip(base, cand))
    return {**metrics.paired_improvement_ci(base, cand, SEED, n_boot), "cars_better": better, "cars_worse": worse}


METHODS = {
    "own_line": "Own line only (no pooling)",
    "pooled": "Partial pooling",
    "no_change": "No change since the last test",
    "cohort_only": "Other cars' rate only",
    "own_line_free": "Own line, free start",
    "pooled_free": "Partial pooling, free start",
    "pooled_noise_removed": "Partial pooling, noise taken out of the spread",
}
PRIMARY = ("own_line", "pooled", "no_change")


def pooling(cars=None, n_boot=metrics.BOOTSTRAP):
    cars = cars if cars is not None else load_fleet()
    preds = {m: [] for m in METHODS}
    table = []
    for car, rs in cars.items():
        if len(rs) < 2:
            continue
        c = cohort({k: v for k, v in cars.items() if k != car})
        earlier, (t, y) = rs[:-1], rs[-1]
        start, last = earlier[0][1], earlier[-1][1]
        own, s2 = own_rate(earlier)
        rate, w = pooled_rate(own, s2, c["rate"], c["spread"], c["noise"])
        rate_nr, _ = pooled_rate(own, s2, c["rate"], c["spread_without_noise"], c["noise"])
        mt, my, free, sxx = _line(earlier)
        rate_free, _ = pooled_rate(free, sxx, c["rate"], c["spread"], c["noise"])
        mids = {
            "own_line": start + (own or 0.0) * t,
            "pooled": start + rate * t,
            "no_change": last,
            "cohort_only": start + c["rate"] * t,
            "own_line_free": my + (free or 0.0) * (t - mt),
            "pooled_free": my + rate_free * (t - mt),
            "pooled_noise_removed": start + rate_nr * t,
        }
        for m, mid in mids.items():
            preds[m].append((car, y, mid, mid, mid, t))  # point predictions, no range
        table.append({
            "car": car, "earlier_tests": len(earlier), "years_at_last_test": round(t, 2), "measured": y,
            "own_rate": None if own is None else round(own, 2), "cohort_rate": round(c["rate"], 2),
            "cohort_spread": round(c["spread"], 2), "noise": round(c["noise"], 2),
            "cohort_spread_without_noise": round(c["spread_without_noise"], 2),
            "weight_on_own": round(w, 3), "pooled_rate": round(rate, 2),
            "predicted": {m: round(v, 2) for m, v in mids.items()},
            "error": {m: round(abs(y - v), 2) for m, v in mids.items()},
        })

    def block(m):
        s = metrics.summarize(preds[m], seed=SEED, n=n_boot)
        return {"label": METHODS[m], "mean_abs_error": s["mean_abs_error"], "mean_abs_error_ci": s["mean_abs_error_ci"]}

    multi = [i for i, r in enumerate(table) if r["earlier_tests"] > 1]
    return {
        "proof": "pooling on real fleet cars",
        "dataset": DATASETS[1],
        "test": f"{len(table)} RWTH fleet cars (Germany, 2014 to 2016): last capacity test hidden, leave one car out",
        "health_unit": "% of the best tested pack of the same model in this dataset, not of the pack when new",
        "seed": SEED,
        "cars": len(table),
        "tests": sum(len(v) for v in cars.values()),
        "method": {
            "own_rate": "Slope of the least-squares line through the car's first test; level held with one earlier test",
            "weight": "own precision / (own precision + cohort precision); own = sum(t^2 / noise^2), t from the "
            "car's first test; cohort = 1 / spread^2. The same as sum(1 / noise^2) against a cohort spread "
            "measured in health points at that age (spread x t)",
            "cohort": "Mean and SD of the other cars' slopes; noise is the scatter of the other cars' tests around "
            "their own lines",
            "limit": "The first test is treated as exact, so the weight on the car's own rate is somewhat too high",
        },
        "methods": {m: block(m) for m in PRIMARY},
        "sensitivity": {m: block(m) for m in METHODS if m not in PRIMARY},
        "pooled_vs_own_line": _vs(preds["own_line"], preds["pooled"], n_boot),
        "pooled_vs_no_change": _vs(preds["no_change"], preds["pooled"], n_boot),
        "own_line_vs_no_change": _vs(preds["no_change"], preds["own_line"], n_boot),
        "pooled_free_vs_own_line_free": _vs(preds["own_line_free"], preds["pooled_free"], n_boot),
        "cars_with_two_or_more_earlier_tests": {
            "cars": len(multi),
            **{m: round(sum(abs(preds[m][i][1] - preds[m][i][3]) for i in multi) / len(multi), 3) for m in PRIMARY},
        },
        "per_car": table,
        "caution": "9 cars is early evidence only, whichever way the result falls",
    }


# ---- 3. Curve shape ------------------------------------------------------------------

SHAPES = {
    "sqrt_age": ("Square root of age", lambda x: [1.0, math.sqrt(max(0.0, x[0])), *x[1:]]),
    "age_and_sqrt_age": ("Age and square root of age", lambda x: [1.0, x[0], math.sqrt(max(0.0, x[0])), *x[1:]]),
}


def fit_shape(design):
    """A harness candidate: the linear model on other age terms, same Mondrian ranges."""

    def fit(train, cal, fine=True):
        coef = T.ols_fit([design(r["x"]) for r in train], [r["y"] for r in train])

        def mean(r):
            return sum(b * v for b, v in zip(coef, design(r["x"])))

        half = E._mondrian(cal, lambda r: abs(r["y"] - mean(r)))

        def band(r):
            m, h = mean(r), half[T.group(r["x"][0])]
            return m - h, m, m + h

        band.params = {"coef": [round(b, 4) for b in coef]}
        return band

    return fit


@contextmanager
def registered():
    """Put the shapes in the harness for one run, then take them out again."""
    extra = {n: {"fit": fit_shape(d), "uses_reading": False, "label": label} for n, (label, d) in SHAPES.items()}
    E.CANDIDATES.update(extra)
    try:
        yield
    finally:
        for n in extra:
            E.CANDIDATES.pop(n)


def curve_shape(rows=None, folds=5, repeats=3, n_boot=metrics.BOOTSTRAP):
    rows = rows if rows is not None else T.load()
    keep = ("mean_abs_error", "mean_abs_error_ci", "coverage", "coverage_ci", "mean_width", "by_age_group")
    with registered():
        kw = {"rows": rows, "folds": folds, "repeats": repeats, "n_boot": n_boot}
        base = E.evaluate("linear", **kw)
        runs = {n: h_common.run(n, write=False, **kw) for n in SHAPES}
    return {
        "proof": "curve shape",
        "dataset": DATASETS[0],
        "test": E.TEST_LABEL,
        "test_note": DEV_NOTE,
        "cross_validation": f"{folds} folds x {repeats} repeats, grouped by car",
        "seed": SEED,
        "rule": "TECH_PLAN rule 9, on both the 549 cars and cross-validation (scripts/ml/h_common.decide)",
        "in_use": {
            "label": "Straight line in age (in use)",
            "dev_test": {k: base["dev_test"][k] for k in keep},
            "cross_validation": {k: base["cross_validation"][k] for k in keep},
        },
        "candidates": {
            n: {
                "label": r["label"],
                "learned": r["learned"],
                "dev_test": {k: r["dev_test"][k] for k in keep},
                "cross_validation": {k: r["cross_validation"][k] for k in keep},
                "selection_dev_test": r["selection"],
                "selection_cv": r["selection_cv"],
                "passes_rule_9": r["passes_rule_9"],
            }
            for n, r in runs.items()
        },
    }


# ---- PROOFS.md -----------------------------------------------------------------------


def _rng(ci, d=2):
    return f"{ci[0]:.{d}f} to {ci[1]:.{d}f}" if ci else "one fit"


def _pct(x):
    return f"{100 * x:.1f}%"


def _md(head, rows):
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join(["---"] * len(head)) + " |"]
    return out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]


def _clear(ci):
    return ci[0] > 0 or ci[1] < 0


def render_learning(r):
    first, full = r["points"][0], r["points"][-1]
    flat = next(p for p in r["points"] if p["cars"] == r["flat_from_cars"])
    n = f"{full['cars']:,}"
    out = [
        "## 1. Network learning curve (real cars)", "",
        f"The shipped linear model, fitted on more and more cars. Every fit is scored on the same {r['test']}. {r['test_note']}", "",
        *_md(
            ["Training cars", "Draws", "Average error (points)", "95% of draws", "Worst draw", "80% range covers", "Range width"],
            [[f"{p['cars']:,}", p["draws"], f"{p['mean_abs_error']:.2f}", _rng(p["draw_interval_95"]), f"{p['worst_draw']:.2f}",
              _pct(p["coverage"]), f"{p['mean_width']:.2f}"] for p in r["points"]],
        ), "",
        f"\"95% of draws\" is the 2.5 to 97.5 percentile across {first['draws']} random picks of training cars. The full set is one fit. "
        f"Its 95% interval from resampling the {r['test_cars']} test cars is {_rng(full['car_bootstrap_95'])}. "
        "The two intervals measure different things.", "",
        "By age group, average error (worst draw in brackets). Only groups with 100 or more test cars are shown:", "",
        *_md(
            ["Training cars", *[
                f"{g['from_years']}{'+' if g['to_years'] is None else ' to ' + str(g['to_years'])} years ({g['test_cars']} cars)"
                for g in r["by_age_group"]]],
            [[f"{p['cars']:,}", *[f"{g['points'][i]['mean_abs_error']:.2f} ({g['points'][i]['worst_draw']:.2f})" for g in r["by_age_group"]]]
             for i, p in enumerate(r["points"])],
        ), "",
        f"**What it shows.** The curve flattens early. {flat['cars']:,} cars already give an average error of {flat['mean_abs_error']:.2f}, "
        f"within 2% of the {full['mean_abs_error']:.2f} from all {n}. This model has only four numbers to learn, so it learns quickly. "
        f"More cars mostly remove bad luck: the worst draw of {first['cars']} cars gives {first['worst_draw']:.2f}, "
        f"the worst draw of {r['points'][-2]['cars']:,} gives {r['points'][-2]['worst_draw']:.2f}.", "",
        "**What it does not show.** It does not show that a bigger network keeps lowering this model's average error. "
        f"The ranges always use the same {r['calibration_cars']} calibration cars, and a dealer with only {first['cars']} cars would not have those, so its ranges would be less reliable than its row suggests. "
        "The draws come from one pool and the large ones share many cars, so their spread looks smaller than it would with new cars. "
        "The data has no make, model or dealer, so it cannot test what sharing does for one model of car.", "",
        f"Command: `{COMMAND} --only learning`. Report: `docs/ml/reports/finals_learning_curve.json`.",
    ]
    return "\n".join(out)


def _compare(d, what, against):
    side = "lower" if d["improvement"] > 0 else "higher"
    verdict = "does not include zero" if _clear(d["ci"]) else "includes zero, so this is not a proven difference"
    return (
        f"{what} has an average error {abs(d['improvement']):.2f} points {side} than {against} "
        f"(better on {d['cars_better']} cars, worse on {d['cars_worse']}). "
        f"The 95% interval of the improvement, {_rng(d['ci'])}, {verdict}."
    )


def render_pooling(r):
    few = r["cars_with_two_or_more_earlier_tests"]
    sens = r["sensitivity"]
    weights = [c["weight_on_own"] for c in r["per_car"] if c["earlier_tests"] > 1]
    zero = sum(c["cohort_spread_without_noise"] == 0 for c in r["per_car"])
    out = [
        "## 2. Pooling on real fleet cars", "",
        f"{r['test']}. {r['tests']} tests in total. Health here is relative to the best tested pack of the same model, "
        "not to the pack when new. These are not the 549 cars.", "",
        *_md(["Method", "Average error (points)", "95% interval"],
             [[m["label"], f"{m['mean_abs_error']:.2f}", _rng(m["mean_abs_error_ci"])] for m in r["methods"].values()]), "",
        *_md(["Car", "Earlier tests", "Last test", "Own line", "Pooled", "No change", "Weight on own rate"],
             [[c["car"].replace("rwth-", ""), c["earlier_tests"], f"{c['measured']:.1f}",
               *[f"{c['predicted'][m]:.1f} (off {c['error'][m]:.1f})" for m in PRIMARY], f"{c['weight_on_own']:.2f}"] for c in r["per_car"]]), "",
        "**How pooling works.** Car rate = w x own rate + (1 - w) x rate of the other cars. "
        "w = own precision / (own precision + cohort precision). Own precision is the sum of t² / noise² over the car's earlier tests, "
        "with t in years from its first test. That is the same as adding 1 / noise² for each test and comparing it with the cohort's "
        "spread in health points at that age. The rate, spread and noise come from the other cars only. "
        "With one earlier test there is no own rate, so w is 0.", "",
        f"**What it shows.** {_compare(r['pooled_vs_own_line'], 'Pooling', 'the own line')} "
        f"{_compare(r['pooled_vs_no_change'], 'Pooling', 'assuming no change')} "
        f"On the {few['cars']} cars with two or more earlier tests the errors are {few['own_line']:.2f} (own line), "
        f"{few['pooled']:.2f} (pooled) and {few['no_change']:.2f} (no change).", "",
        f"**What it does not show.** {r['cars']} cars is early evidence only, whichever way it comes out. One car can move every average here. "
        f"The tests are noisy: some cars appear to gain health. The first test is treated as exact, so the weights on the own rate "
        f"({min(weights):.2f} to {max(weights):.2f}) are somewhat too high. With test noise taken out of the cars' spread, "
        f"the spread left is zero in {zero} of {r['cars']} runs, so this data cannot show that these cars really fade at different rates.", "",
        "Other versions, for comparison only: "
        + "; ".join(f"{s['label'][0].lower()}{s['label'][1:]} {s['mean_abs_error']:.2f}" for s in sens.values())
        + ". \"Free start\" does not force the line through the first test.", "",
        f"Command: `{COMMAND} --only pooling`. Report: `docs/ml/reports/finals_pooling.json`.",
    ]
    return "\n".join(out)


def render_shape(r):
    def row(label, s, where, imp, ok):
        return [label, where, f"{s['mean_abs_error']:.3f}", _rng(imp["ci"], 3) if imp else "in use", _pct(s["coverage"]),
                f"{s['mean_width']:.2f}", {None: "in use", True: "passed", False: "not passed"}[ok]]

    table = []
    for key, sel, where in (("dev_test", "selection_dev_test", "549 cars"), ("cross_validation", "selection_cv", "5 x 3 cross-validation")):
        table.append(row(r["in_use"]["label"], r["in_use"][key], where, None, None))
        table += [row(c["label"], c[key], where, c[sel]["improvement"], c[sel]["passes"]) for c in r["candidates"].values()]
    passed = [c["label"] for c in r["candidates"].values() if c["passes_rule_9"]]
    reasons = []
    for c in r["candidates"].values():
        reasons += [f"- {c['label']}, {where}: " + "; ".join(x[0].lower() + x[1:] for x in c[sel]["reasons"]) + "."
                    for sel, where in (("selection_dev_test", "549 cars"), ("selection_cv", "cross-validation"))]
    verdict = (
        "**What it shows.** Neither curve passed rule 9, so the straight line stays in use."
        if not passed
        else f"**What it shows.** Passed rule 9 on both: {', '.join(passed)}. Nothing ships from this script."
    )
    out = [
        "## 3. Curve shape (real cars)", "",
        "If batteries fade faster at first, a curve should fit better than a line. We tried the square root of age in place of age, and both together. "
        f"Ranges are calibrated the same way. Scored on the {r['test']} and in cross-validation. {r['test_note']}", "",
        *_md(["Model", "Scored on", "Average error", "95% interval of the improvement", "80% range covers", "Range width", "Rule 9"], table), "",
        verdict + " Rule 9 needs an average error at least 5% lower, an improvement interval above zero, no wider range and no loss of coverage, on both.", "",
        "Every reason:", "", *reasons, "",
        "**What it does not show.** Each car was tested once, so this compares cars of different ages. It does not follow one battery over time. "
        "It does not prove that batteries fade in a straight line, only that a curve in age does not help enough on these cars."
        if not passed else
        "**What it does not show.** Each car was tested once, so this compares cars of different ages. It does not follow one battery over time.",
        "",
        f"Command: `{COMMAND} --only shape`. Report: `docs/ml/reports/finals_curve_shape.json`.",
    ]
    return "\n".join(out)


PROOFS = {
    "learning": {"run": learning_curve, "render": render_learning, "file": "finals_learning_curve.json"},
    "pooling": {"run": pooling, "render": render_pooling, "file": "finals_pooling.json"},
    "shape": {"run": curve_shape, "render": render_shape, "file": "finals_curve_shape.json"},
}
INTRO = f"""# Proofs for the Tekion Battery Network

Sections 1 to 3 use real cars only and are written by `{COMMAND}`. Do not edit them by hand. Errors are in points of battery health. A model that loses is still reported."""
PLACEHOLDER = """## 4. Synthetic harness

**Placeholder.** Not yet evaluated.
"""


def document(reports, existing=""):
    """PROOFS.md from the reports. Whatever is already in section 4 onward is kept."""
    later = re.search(r"^## 4\..*", existing, re.M | re.S)
    parts = [INTRO]
    for i, (name, p) in enumerate(PROOFS.items(), 1):
        parts.append(p["render"](reports[name]) if name in reports else f"## {i}. {name}\n\nNot yet evaluated.")
    return "\n\n".join([*parts, later.group(0) if later else PLACEHOLDER])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", choices=list(PROOFS))
    args = ap.parse_args()
    for name, p in PROOFS.items():
        if args.only in (None, name):
            (REPORTS / p["file"]).write_text(json.dumps(p["run"](), indent=1) + "\n")
            print("wrote", (REPORTS / p["file"]).relative_to(ROOT))
    reports = {n: json.loads((REPORTS / p["file"]).read_text()) for n, p in PROOFS.items() if (REPORTS / p["file"]).exists()}
    PROOFS_MD.write_text(document(reports, PROOFS_MD.read_text() if PROOFS_MD.exists() else ""))
    print("wrote", PROOFS_MD.relative_to(ROOT))


if __name__ == "__main__":
    main()
