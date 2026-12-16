"""Model L (Turn 7): the pure-Python Kalman filter, its trained parameters and the guards."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from apps.api.app.ml import model_l

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = Path(__file__).with_name("fixtures") / "lgbm_parity.json"
PARAMS = model_l.load()
REPORT = json.loads((ROOT / "docs/ml/reports/model_l.json").read_text())


def test_predict_and_update_match_a_hand_computed_case():
    # x = [90, -2], P = diag(4, 1), 0.5 years, Q = diag(0.1, 0.2) a year.
    x, P = model_l.predict([90.0, -2.0], [[4.0, 0.0], [0.0, 1.0]], 0.5, [[0.1, 0.0], [0.0, 0.2]])
    assert x == [89.0, -2.0]
    assert P[0][0] == pytest.approx(4.3) and P[0][1] == pytest.approx(0.5) and P[1][1] == pytest.approx(1.1)
    # Reading 88 with noise variance 2.7: S = 7, K = [4.3/7, 0.5/7], innovation -1.
    x, P, v, s = model_l.update(x, P, 88.0, 2.7)
    assert v == -1.0 and s == pytest.approx(7.0)
    assert x[0] == pytest.approx(89 - 4.3 / 7) and x[1] == pytest.approx(-2 - 0.5 / 7)
    assert P[0][0] == pytest.approx((1 - 4.3 / 7) * 4.3)
    assert P[0][1] == pytest.approx((1 - 4.3 / 7) * 0.5) and P[1][0] == P[0][1]
    assert P[1][1] == pytest.approx(1.1 - (0.5 / 7) * 0.5)


def _params(**noise):
    return {
        "version": "test", "note": "test", "rate_prior": {"mean": -2.0, "sd": 1.0},
        "process_noise": [[0.01, 0.0], [0.0, 0.01]],
        "noise_sd": {"capacity_test": 1.0, "fallback": 3.0, **noise},
    }


def test_a_noisy_reading_moves_the_estimate_less_than_a_clean_one():
    prior = {"health": 95.0, "health_sd": 3.0, "t": 0.0}
    clean = model_l.run([{"t": 1.0, "value": 85.0, "kind": "capacity_test"}], prior, _params())
    noisy = model_l.run([{"t": 1.0, "value": 85.0, "kind": "OEM dashboard"}], prior, _params(**{"OEM dashboard": 4.0}))
    before = 95.0 - 2.0  # the prediction at t = 1 before the reading
    assert abs(clean["x"][0] - before) > abs(noisy["x"][0] - before) > 0
    assert clean["P"][0][0] < noisy["P"][0][0]


def test_a_replacement_pack_restarts_the_state():
    prior = {"health": 95.0, "health_sd": 3.0, "t": 0.0, "reset_health": 100.0, "reset_sd": 1.0}
    old = [{"t": 1.0, "value": 80.0}, {"t": 2.0, "value": 72.0}]
    worn = model_l.run(old, prior, _params())
    swapped = model_l.run(old + [{"t": 2.5, "value": 99.0, "pack_reset": True}], prior, _params())
    assert worn["x"][0] < 80
    assert swapped["x"][0] > 98 and swapped["span_years"] == 0.0
    # The old pack's fast ageing does not carry over: the rate is back near the prior.
    assert abs(swapped["x"][1] - (-2.0)) < abs(worn["x"][1] - (-2.0))


def test_remaining_life_gives_ordered_ranges_routes_and_the_labelled_note():
    prior = {"health": 92.0, "health_sd": 2.0, "t": 0.0}
    out = model_l.remaining_life([{"t": 1.0, "value": 90.0}, {"t": 2.0, "value": 88.5}], prior, _params(), km_per_year=15000)
    assert out["note"] == "test"
    to80, to70 = out["thresholds"]
    assert to80["percent"] == 80 and to70["percent"] == 70
    assert to80["years_range"][0] <= to80["years"] <= to80["years_range"][1]
    assert to80["years"] < to70["years"] and to80["km"] == round(to80["years"] * 15000)
    assert sum(out["routes"].values()) == pytest.approx(1.0, abs=1e-3)
    assert out["readings_span_years"] == 1.0 and 0 < out["evidence_weight"] <= 1


def test_a_range_end_beyond_the_horizon_is_none_not_a_number():
    """With the learned rate spread, a car may never reach 80% with 90% probability inside
    20 years; that end of the range is None (shown as "beyond 20 years")."""
    prior = {"health": 92.0, "health_sd": 2.0, "t": 0.0}
    out = model_l.remaining_life([{"t": 1.0, "value": 90.0}], prior, PARAMS)
    assert out["note"] == f"Noise learned from {PARAMS['labelled_vehicles']} labelled vehicles"
    early, late = out["thresholds"][0]["years_range"]
    assert early is not None and late is None
    state = model_l.run([{"t": 1.0, "value": 90.0}], prior, PARAMS)
    m, s = model_l.at(state, model_l.HORIZON_YEARS, PARAMS["process_noise"])
    assert model_l._cdf((80 - m) / s) < 0.9


def test_trained_parameters_come_from_the_real_run_and_match_the_held_out_verdict():
    assert PARAMS["labelled_vehicles"] == REPORT["held_out"]["vehicles"] == 9
    assert PARAMS["datasets"] == ["bev-commercial-fleets"]
    assert PARAMS["status"] == ("in_use" if REPORT["selection"]["passes"] else "challenger")
    assert PARAMS["adjuster"] is None or REPORT["adjuster"]["passes"]
    assert PARAMS["noise_sd"]["capacity_test"] > 0 and PARAMS["process_noise"][0][1] == 0.0


def test_tree_walker_matches_lightgbm_on_the_fixture():
    f = json.loads(FIXTURE.read_text())
    assert f["synthetic"] is True
    for x, expected in zip(f["inputs"], f["lightgbm_predictions"]):
        assert model_l.predict_trees(f["model"], x) == pytest.approx(expected, abs=1e-9)


def test_licence_guard_blocks_datasets_not_cleared_to_train():
    from scripts.ml.fetch_field_data import NotCleared, register, require_train

    table = register()
    assert require_train("bev-commercial-fleets", table)
    for dataset in ("tumftm-uds", "evbattery", "osti-1876633", "batterylife", "not-a-dataset"):
        with pytest.raises(NotCleared):
            require_train(dataset, table)


def test_serving_needs_no_numpy():
    """Load model_l.py in a bare interpreter (no site-packages, numpy blocked) and run it."""
    code = f"""
import sys, importlib.util, json
sys.modules["numpy"] = None
spec = importlib.util.spec_from_file_location("model_l", {str(ROOT / "apps/api/app/ml/model_l.py")!r})
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
p = m.load({str(ROOT / "apps/api/app/data/model_l.json")!r})
out = m.remaining_life([{{"t": 1.0, "value": 90.0}}], {{"health": 92.0, "health_sd": 2.0, "t": 0.0}}, p)
f = json.load(open({str(FIXTURE)!r}))
print(out["thresholds"][0]["percent"], round(m.predict_trees(f["model"], f["inputs"][0]), 6))
"""
    r = subprocess.run([sys.executable, "-S", "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    expected = round(json.loads(FIXTURE.read_text())["lightgbm_predictions"][0], 6)
    assert r.stdout.split() == ["80", str(expected)]


def test_wilson_interval_matches_the_closed_form():
    from apps.api.app.ml.metrics import wilson

    # 4 of 9 and 7 of 9 at z = 1.96, from the Wilson score formula.
    assert wilson(4, 9) == [0.189, 0.733]
    assert wilson(7, 9) == [0.453, 0.937]
    assert wilson(0, 5)[0] == 0.0 and wilson(5, 5)[1] == 1.0 and wilson(0, 0) is None


def test_fleet_results_carry_counts_wilson_intervals_and_the_watch_item():
    """Decision 15 Dec 2026: no model change on 9 cars; show counts and a watch item."""
    from apps.api.app import registry
    from apps.api.app.ml.metrics import wilson

    for method, entry in (("bayes_line", "L"), ("model_l", "L-kalman")):
        m = REPORT["methods"][method]
        assert m["coverage_wilson"] == wilson(m["inside"], m["rows"])
        assert round(m["inside"] / m["rows"], 3) == m["coverage"]
        model = next(x for x in registry.public()["models"] if x["id"] == entry)
        assert model["held_out"]["inside"] == m["inside"] and model["held_out"]["rows"] == 9
        assert model["held_out"]["sample"] == "9 cars, 2014 to 2016 European fleet"
        assert "200 real diagnostic tests" in model["watch"] and "plan change" in model["watch"]
    plan = (ROOT / "docs/TECH_PLAN.md").read_text()
    assert "**Watch item (decided 15 Dec 2026):**" in plan and "18.9% to 73.3%" in plan and "45.3% to 93.7%" in plan
