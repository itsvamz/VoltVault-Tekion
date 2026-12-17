"""Evaluation harness (TECH_PLAN rules 5, 8 and 9)."""

import json
import os

import pytest

from apps.api.app.health_model import MODEL_FILE
from apps.api.app.ml import metrics
from scripts.ml import evaluate as E
from scripts.ml.evaluate import ROOT


def summary(mae, cov, width, groups, improvement_ci=(0.1, 0.3)):
    return {
        "mean_abs_error": mae,
        "coverage": cov,
        "mean_width": width,
        "by_age_group": [{"from_years": a, "cars": n, "coverage": c, "coverage_ci": [c - 0.1, c + 0.1]} for a, n, c in groups],
        "improvement": {"ci": list(improvement_ci)},
    }


INCUMBENT = summary(2.0, 0.80, 7.0, [(0, 150, 0.80), (7, 24, 0.85)])


def test_grouped_kfold_never_splits_a_car():
    groups = [i // 2 for i in range(40)]  # two rows per car
    splits = metrics.grouped_kfold(groups, k=5, repeats=3, seed=1)
    assert len(splits) == 15
    for _, _, train, test in splits:
        assert not {groups[i] for i in train} & {groups[i] for i in test}
        assert sorted(train + test) == list(range(40))
    assert metrics.grouped_kfold(groups, 5, 3, 1) == splits


def test_bootstrap_is_deterministic_and_brackets_the_estimate():
    rows = [(i, 90 + (i % 7), 85, 90, 95, i % 9) for i in range(200)]
    a, b = metrics.summarize(rows, seed=3, n=200), metrics.summarize(rows, seed=3, n=200)
    assert a == b
    lo, hi = a["mean_abs_error_ci"]
    assert lo <= a["mean_abs_error"] <= hi
    assert [g["from_years"] for g in a["by_age_group"]] == metrics.AGE_GROUPS


def test_selection_rule_accepts_a_clear_win():
    ok, reasons = metrics.selection_passes(summary(1.8, 0.81, 6.9, [(0, 150, 0.80), (7, 24, 0.82)]), INCUMBENT)
    assert ok, reasons


def test_selection_rule_needs_five_percent_and_an_interval_above_zero():
    assert not metrics.selection_passes(summary(1.95, 0.81, 6.9, [(0, 150, 0.8)]), INCUMBENT)[0]
    assert metrics.selection_passes(summary(1.9, 0.81, 6.9, [(0, 150, 0.8)]), INCUMBENT)[0]  # exactly 5%
    ok, reasons = metrics.selection_passes(summary(1.8, 0.81, 6.9, [(0, 150, 0.8)], (-0.01, 0.3)), INCUMBENT)
    assert not ok and any("does not exclude zero" in r for r in reasons)


def test_selection_rule_range_and_coverage():
    assert not metrics.selection_passes(summary(1.8, 0.81, 7.01, [(0, 150, 0.8)]), INCUMBENT)[0]
    assert not metrics.selection_passes(summary(1.8, 0.79, 6.9, [(0, 150, 0.8)]), INCUMBENT)[0]


def test_selection_rule_large_groups_may_not_drop_small_groups_five_points():
    # 100+ cars: any drop fails.
    ok, reasons = metrics.selection_passes(summary(1.8, 0.81, 6.9, [(0, 150, 0.79), (7, 24, 0.85)]), INCUMBENT)
    assert not ok and any("age 0+ (150 cars)" in r for r in reasons)
    # Under 100 cars: a drop of exactly 5 points passes, more fails.
    assert metrics.selection_passes(summary(1.8, 0.81, 6.9, [(0, 150, 0.8), (7, 24, 0.80)]), INCUMBENT)[0]
    ok, reasons = metrics.selection_passes(summary(1.8, 0.81, 6.9, [(0, 150, 0.8), (7, 24, 0.79)]), INCUMBENT)
    assert not ok and any("more than 5 points" in r for r in reasons)
    # A group of exactly 100 cars counts as large.
    inc = summary(2.0, 0.80, 7.0, [(5, 100, 0.80)])
    assert not metrics.selection_passes(summary(1.8, 0.81, 6.9, [(5, 100, 0.79)]), inc)[0]


@pytest.mark.skipif(not os.getenv("ML_DATABASE_URL"), reason="needs the training database (ML_DATABASE_URL)")
def test_evaluate_reproduces_the_shipped_model():
    shipped = json.loads(MODEL_FILE.read_text())["test_results"]
    report = E.evaluate("linear", n_boot=50, cv=False)
    t = report["dev_test"]
    want = shipped["no_reading"]["linear"]
    assert round(t["mean_abs_error"], 2) == want["mean_abs_error"]
    assert round(t["coverage"], 3) == want["coverage"]
    assert round(t["mean_width"], 2) == want["mean_width"]
    assert [round(g["coverage"], 2) for g in t["by_age_group"]] == [g["coverage"] for g in shipped["by_age_group"]["linear"]]
    labels = [b["model"] for b in report["baselines"]]
    assert labels == ["fleet_average", "age_bins", "linear"]
    assert report["selection"]["passes"] is None


def test_evaluate_is_deterministic_with_cross_validation():
    rows = json.loads((ROOT / "apps/api/tests/fixtures/zenodo_first_300.json").read_text())["rows"]
    a = E.evaluate("age_bins", rows=rows, folds=3, repeats=2, n_boot=50)
    b = E.evaluate("age_bins", rows=rows, folds=3, repeats=2, n_boot=50)
    assert a == b
    assert len(a["cross_validation"]["per_fold"]) == 6
    assert a["selection_cv"]["against"] == "linear"
