"""Evaluate a registered health-model candidate on real data (TECH_PLAN rules 5, 8, 9, 12).

    .venv/bin/python -m scripts.ml.evaluate --model linear

Reports, for the named candidate:
1. The development test split used to train the shipped model (seed 20261204, 549 cars),
   which reproduces the numbers in apps/api/app/data/health_model.json, now with 95%
   bootstrap intervals. These cars were already used to pick linear over gradient boosting,
   so they count as development data, not a locked test (rule 6).
2. Repeated grouped cross-validation, 5 folds x 3 repeats, grouped by car.
3. The baseline table: fleet-average curve, age bins, linear and the model in use.
4. The rule 9 selection check against the model in use.

Writes docs/ml/reports/<model>.json. Pure Python and deterministic.

Each row of the Zenodo file is one car tested once (it carries no vehicle identifier), so
the row index is the car id for grouping.
"""

import argparse
import json
import random
from pathlib import Path

from apps.api.app.ml import metrics
from scripts import train_health_model as T

DATASETS = ["zenodo-22643868"]
ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "docs/ml/reports"
SEED = T.SEED
IN_USE = {"no_reading": "linear", "with_reading": "linear_reading"}
TEST_LABEL = "549 held-out cars from Czechia, Slovakia and Poland (development test)"


# ---- Candidates: fit(train, cal, fine) -> band(row) -> (low, mid, high) ----


def fit_fleet_average(train, cal, fine=True):
    return lambda r: T.prior_band(r["x"][0])


AGE_EDGES = [0, 1, 2, 3, 4, 5, 6, 8, 30]


def fit_age_bins(train, cal, fine=True):
    def age_bin(t):
        return next(i for i in range(len(AGE_EDGES) - 1) if AGE_EDGES[i] <= t < AGE_EDGES[i + 1])

    groups = {}
    for r in train:
        groups.setdefault(age_bin(r["x"][0]), []).append(r["y"])
    everyone = [r["y"] for r in train]
    table = {b: [T.quantile(v, q) for q in T.QUANTILES] for b, v in groups.items()}
    fallback = [T.quantile(everyone, q) for q in T.QUANTILES]

    def raw(r):
        return table.get(age_bin(r["x"][0]), fallback)

    level = T.conformal_level(len(cal))
    widen = T.quantile([max(raw(r)[0] - r["y"], r["y"] - raw(r)[2]) for r in cal], level)

    def band(r):
        lo, mid, hi = raw(r)
        return lo - widen, mid, hi + widen

    return band


def _mondrian(cal, score):
    """Per-age-group conformal half-width; an empty group borrows the pooled value."""
    pooled = T.quantile([score(r) for r in cal], T.conformal_level(len(cal)))
    by = {}
    for r in cal:
        by.setdefault(T.group(r["x"][0]), []).append(score(r))
    return [T.quantile(by[g], T.conformal_level(len(by[g]))) if g in by else pooled for g in range(len(T.GROUPS))]


def _linear(train, cal):
    coef = T.ols_fit([[1.0] + r["x"] for r in train], [r["y"] for r in train])

    def mean(x):
        return sum(b * v for b, v in zip(coef, [1.0] + x))

    half = _mondrian(cal, lambda r: abs(r["y"] - mean(r["x"])))

    def band(r):
        m, h = mean(r["x"]), half[T.group(r["x"][0])]
        return m - h, m, m + h

    return band


def fit_linear(train, cal, fine=True):
    return _linear(train, cal)


def _learn_reading(train, prior_of, fine):
    """The training script's grid (fine) or a coarser one for cross-validation speed."""
    if fine:
        return T.learn_reading_model(train, prior_of)
    cases = [(prior_of(r), r["bms"], r["y"]) for r in train]
    best = None
    for b10 in range(-30, 31, 2):
        for n10 in range(5, 81, 2):
            bias, noise = b10 / 10, n10 / 10
            sse = sum((y - T.fuse(mid, sd, bms, bias, noise)[0]) ** 2 for (mid, sd), bms, y in cases)
            if best is None or sse < best[0]:
                best = (sse, bias, noise)
    return best[1], best[2]


def fit_linear_reading(train, cal, fine=True):
    """Linear prior fused with the car's BMS reading by a learned bias and noise."""
    prior_band = _linear(train, cal)

    def prior_of(r):
        lo, mid, hi = prior_band(r)
        return mid, (hi - lo) / (2 * T.Z80)

    bias, noise = _learn_reading(train, prior_of, fine)
    half = _mondrian(cal, lambda r: abs(r["y"] - T.fuse(*prior_of(r), r["bms"], bias, noise)[0]))

    def band(r):
        m = T.fuse(*prior_of(r), r["bms"], bias, noise)[0]
        h = half[T.group(r["x"][0])]
        return m - h, m, m + h

    band.params = {"bias": bias, "noise_sd": noise}
    return band


def fit_gradient_boosting(train, cal, fine=True):
    inner = int(0.8 * len(train))
    models = [T.boost(train[:inner], train[inner:], q) for q in T.QUANTILES]
    level = T.conformal_level(len(cal))
    widen = T.quantile(
        [max(T.predict3(models, r["x"])[0] - r["y"], r["y"] - T.predict3(models, r["x"])[2]) for r in cal], level
    )

    def band(r):
        lo, mid, hi = T.predict3(models, r["x"])
        return lo - widen, mid, hi + widen

    return band


CANDIDATES = {
    "fleet_average": {"fit": fit_fleet_average, "uses_reading": False, "label": "Fleet-average curve"},
    "age_bins": {"fit": fit_age_bins, "uses_reading": False, "label": "Age bins"},
    "linear": {"fit": fit_linear, "uses_reading": False, "label": "Linear, no reading"},
    "gradient_boosting": {"fit": fit_gradient_boosting, "uses_reading": False, "label": "Gradient boosting, no reading"},
    "linear_reading": {"fit": fit_linear_reading, "uses_reading": True, "label": "Linear + learned reading correction"},
}
BASELINES = ["fleet_average", "age_bins", "linear"]


# ---- Runs ----


def predictions(band, rows, ids):
    out = []
    for i, r in zip(ids, rows):
        lo, mid, hi = band(r)
        out.append((i, r["y"], lo, mid, hi, r["x"][0]))
    return out


def dev_test(name, rows, n_boot):
    """The training script's split: fit on train, calibrate on cal, score the test rows."""
    order = list(range(len(rows)))
    random.Random(SEED).shuffle(order)
    a, b = int(0.6 * len(rows)), int(0.8 * len(rows))
    train, cal = [rows[i] for i in order[:a]], [rows[i] for i in order[a:b]]
    test_ids = order[b:]
    band = CANDIDATES[name]["fit"](train, cal, True)
    preds = predictions(band, [rows[i] for i in test_ids], test_ids)
    return preds, getattr(band, "params", None)


def cross_validate(name, rows, folds, repeats, n_boot):
    pooled = []
    per_fold = []
    for rep, f, tr, te in metrics.grouped_kfold(list(range(len(rows))), folds, repeats, SEED):
        idx = tr[:]
        random.Random(f"{SEED}:{rep}:{f}").shuffle(idx)
        cut = int(0.75 * len(idx))
        train, cal = [rows[i] for i in idx[:cut]], [rows[i] for i in idx[cut:]]
        band = CANDIDATES[name]["fit"](train, cal, False)
        preds = predictions(band, [rows[i] for i in te], te)
        pooled += preds
        s = _plain(preds)
        per_fold.append({"repeat": rep, "fold": f, **s})
    return pooled, per_fold


def _plain(preds):
    n = len(preds)
    return {
        "cars": n,
        "mean_abs_error": round(sum(abs(y - m) for _, y, _, m, _, _ in preds) / n, 3),
        "coverage": round(sum(lo - metrics.EPS <= y <= hi + metrics.EPS for _, y, lo, _, hi, _ in preds) / n, 3),
        "mean_width": round(sum(hi - lo for _, _, lo, _, hi, _ in preds) / n, 3),
    }


def evaluate(name, rows=None, folds=5, repeats=3, n_boot=metrics.BOOTSTRAP, cv=True):
    if name not in CANDIDATES:
        raise SystemExit(f"Unknown model {name}. Registered: {', '.join(CANDIDATES)}")
    rows = rows if rows is not None else T.load()
    kind = "with_reading" if CANDIDATES[name]["uses_reading"] else "no_reading"
    incumbent = IN_USE[kind]

    test_preds, params = dev_test(name, rows, n_boot)
    test = metrics.summarize(test_preds, seed=SEED, n=n_boot)
    report = {
        "model": name,
        "label": CANDIDATES[name]["label"],
        "kind": kind,
        "in_use": incumbent,
        "dataset": {"id": DATASETS[0], "version": getattr(rows, "version", None), "rows": len(rows), "grouping": "one row per car"},
        "seed": SEED,
        "bootstrap": n_boot,
        "learned": params,
        "dev_test": {"label": TEST_LABEL, **test},
    }

    names = list(dict.fromkeys(BASELINES + [incumbent, name]))
    preds_by = {name: test_preds}
    table = []
    for other in names:
        if other not in preds_by:
            preds_by[other] = dev_test(other, rows, n_boot)[0]
        s = test if other == name else metrics.summarize(preds_by[other], seed=SEED, n=n_boot)
        table.append({"model": other, "label": CANDIDATES[other]["label"], "in_use": other in IN_USE.values(),
                      **{k: s[k] for k in ("mean_abs_error", "mean_abs_error_ci", "coverage", "coverage_ci", "mean_width", "mean_width_ci")}})
    report["baselines"] = table

    if name == incumbent:
        report["selection"] = {"passes": None, "reasons": ["This is the model in use."]}
    else:
        inc = metrics.summarize(preds_by[incumbent], seed=SEED, n=n_boot)
        cand = dict(test, improvement=metrics.paired_improvement_ci(preds_by[incumbent], test_preds, SEED, n_boot))
        ok, reasons = metrics.selection_passes(cand, inc)
        report["selection"] = {"against": incumbent, "on": "dev_test", "improvement": cand["improvement"], "passes": ok, "reasons": reasons}

    if cv:
        pooled, per_fold = cross_validate(name, rows, folds, repeats, n_boot)
        summary = metrics.summarize(pooled, seed=SEED, n=n_boot)
        report["cross_validation"] = {"folds": folds, "repeats": repeats, **summary, "per_fold": per_fold}
        if name != incumbent:
            inc_pooled, _ = cross_validate(incumbent, rows, folds, repeats, n_boot)
            inc = metrics.summarize(inc_pooled, seed=SEED, n=n_boot)
            cand = dict(summary, improvement=metrics.paired_improvement_ci(inc_pooled, pooled, SEED, n_boot))
            ok, reasons = metrics.selection_passes(cand, inc)
            report["selection_cv"] = {"against": incumbent, "improvement": cand["improvement"], "passes": ok, "reasons": reasons}
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", required=True, choices=sorted(CANDIDATES))
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--no-cv", action="store_true", help="Skip cross-validation (development test only)")
    args = ap.parse_args()
    report = evaluate(args.model, folds=args.folds, repeats=args.repeats, cv=not args.no_cv)
    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / f"{args.model}.json"
    out.write_text(json.dumps(report, indent=1) + "\n")
    t = report["dev_test"]
    print(f"{report['label']} on {TEST_LABEL}:")
    print(f"  error {t['mean_abs_error']} {t['mean_abs_error_ci']}, coverage {t['coverage']} {t['coverage_ci']}, width {t['mean_width']} {t['mean_width_ci']}")
    if "cross_validation" in report:
        c = report["cross_validation"]
        print(f"  {args.folds}x{args.repeats} grouped CV: error {c['mean_abs_error']} {c['mean_abs_error_ci']}, coverage {c['coverage']} {c['coverage_ci']}, width {c['mean_width']}")
    print("  selection:", report["selection"].get("passes"), "|", "; ".join(report["selection"]["reasons"]))
    print("wrote", out.relative_to(ROOT))
    from scripts.ml import tracking  # noqa: PLC0415 - logs only when MLFLOW_TRACKING_URI is set

    tracking.log_run(args.model, params=vars(args), report=report, artifacts=[out])


if __name__ == "__main__":
    main()
