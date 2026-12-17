"""Proofs 1 to 3 for the Battery Network (scripts/ml/finals_proofs.py), on real data."""

import json
import math
import os

import pytest

from scripts import train_health_model as T
from scripts.ml import evaluate as E
from scripts.ml import finals_proofs as F

needs_data = pytest.mark.skipif(not os.getenv("ML_DATABASE_URL"), reason="needs the training database (ML_DATABASE_URL)")


def saved(name):
    return json.loads((F.REPORTS / F.PROOFS[name]["file"]).read_text())


@pytest.fixture(scope="module")
def curve():
    return F.learning_curve(sizes=(50, 500), draws=3, n_boot=50)


@needs_data
def test_full_training_point_reproduces_the_shipped_model(curve):
    shipped = json.loads(T.OUT.read_text())["test_results"]["no_reading"]["linear"]
    for report in (curve, saved("learning")):
        full = report["points"][-1]
        assert (full["cars"], full["draws"]) == (1645, 1)
        assert report["test_cars"] == 549 and report["calibration_cars"] == 548
        assert round(full["mean_abs_error"], 2) == shipped["mean_abs_error"] == 2.22
        assert full["coverage"] == shipped["coverage"] == 0.809
        assert round(full["mean_width"], 2) == shipped["mean_width"]
        assert "development" in report["test_note"]


@needs_data
def test_learning_curve_is_deterministic_and_keeps_large_age_groups_only(curve):
    assert F.learning_curve(sizes=(50, 500), draws=3, n_boot=50) == curve
    assert [g["from_years"] for g in curve["by_age_group"]] == [3, 4, 5]
    assert all(g["test_cars"] >= 100 for g in curve["by_age_group"])
    small = curve["points"][0]
    assert small["draw_interval_95"][0] <= small["mean_abs_error"] <= small["worst_draw"]


def test_saved_learning_curve_has_every_size_and_20_draws():
    points = saved("learning")["points"]
    assert [p["cars"] for p in points] == [50, 100, 200, 500, 1000, 1645]
    assert {p["draws"] for p in points[:-1]} == {20}


def test_pooling_weight_is_the_same_in_rate_space_and_in_health_points():
    t, noise, spread = 2.0, 3.0, 1.5
    rate, w = F.pooled_rate(-4.0, t**2, -1.0, spread, noise)
    assert w == pytest.approx((1 / noise**2) / (1 / noise**2 + 1 / (spread * t) ** 2))
    assert rate == pytest.approx(w * -4 + (1 - w) * -1)
    assert F.pooled_rate(None, 0.0, -1.0, spread, noise) == (-1.0, 0.0)


def test_own_rate_and_cohort_on_known_lines():
    assert F.own_rate([(0.0, 100.0), (1.0, 98.0), (2.0, 96.0)]) == (pytest.approx(-2), 5.0)
    assert F.own_rate([(0.0, 100.0)]) == (None, 0.0)
    c = F.cohort({"a": [(0, 100), (1, 99), (2, 98)], "b": [(0, 100), (1, 97), (2, 94)]})
    assert c["rate"] == pytest.approx(-2) and c["spread"] == pytest.approx(math.sqrt(2))
    assert c["noise"] == pytest.approx(0, abs=1e-9)


@needs_data
def test_pooling_never_uses_the_hidden_test_or_the_car_itself():
    cars = F.load_fleet()
    before = F.pooling(cars, n_boot=20)
    changed = dict(cars)
    changed["rwth-Smart-1"] = [*cars["rwth-Smart-1"][:-1], (cars["rwth-Smart-1"][-1][0], 50.0)]
    after = F.pooling(changed, n_boot=20)
    assert before["per_car"][0]["car"] == "rwth-Smart-1"
    assert before["per_car"][0]["predicted"] == after["per_car"][0]["predicted"]
    assert before["per_car"][0]["error"] != after["per_car"][0]["error"]


@needs_data
def test_saved_pooling_report_matches_a_fresh_run():
    fresh = F.pooling()
    assert json.loads(json.dumps(fresh)) == saved("pooling")
    assert (fresh["cars"], fresh["tests"]) == (9, 27)
    one_test = [c for c in fresh["per_car"] if c["earlier_tests"] == 1]
    assert one_test and all(c["weight_on_own"] == 0 for c in one_test)
    assert all(c["predicted"]["own_line"] == c["predicted"]["no_change"] for c in one_test)
    # Same definition as the per-car line already reported for Model L.
    model_l = json.loads((F.REPORTS / "model_l.json").read_text())["methods"]["car_line"]
    assert fresh["sensitivity"]["own_line_free"]["mean_abs_error"] == model_l["mean_abs_error"]


@needs_data
def test_curve_shape_uses_rule_9_on_both_and_leaves_the_harness_as_it_was():
    names = set(E.CANDIDATES)
    quick = F.curve_shape(folds=2, repeats=1, n_boot=20)
    assert set(E.CANDIDATES) == names
    full = saved("shape")
    for n, c in full["candidates"].items():
        assert c["passes_rule_9"] == (c["selection_dev_test"]["passes"] and c["selection_cv"]["passes"])
        assert c["selection_dev_test"]["reasons"] and c["selection_cv"]["reasons"]
        assert quick["candidates"][n]["dev_test"]["mean_abs_error"] == c["dev_test"]["mean_abs_error"]
    assert full["in_use"]["dev_test"]["mean_abs_error"] == 2.22


def test_proofs_page_comes_from_the_reports_and_keeps_later_sections():
    page = F.PROOFS_MD.read_text()
    reports = {n: saved(n) for n in F.PROOFS}
    for n, p in F.PROOFS.items():
        assert p["render"](reports[n]) in page
    assert "—" not in page and "## 4. Synthetic harness" in page
    assert "Not yet evaluated" in F.document({}, "")
    kept = "## 4. Synthetic harness\n\nResults.\n"
    assert F.document(reports, "old\n\n" + kept).endswith(kept)
