"""The hybrid health model in the app (step 3). The trees here are the small parity fixture;
they test the wiring, never performance."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from apps.api.app import forecast as fc
from apps.api.app import health_model as hm
from apps.api.app.domain import assess
from apps.api.app.ml import h_challengers as C
from apps.api.app.ml import metrics

TODAY = date(2026, 12, 1)
DATA = Path(__file__).resolve().parents[1] / "app/data"
REPORTS = Path(__file__).resolve().parents[3] / "docs/ml/reports"


def vehicle(age=4.0, **kw):
    start = TODAY - timedelta(days=round(age * 365.25))
    return {"id": "v", "pack": "original", "make": "Chevrolet", "model": "Bolt EV", "year": start.year, "in_service": start.isoformat(), "miles": 30000, **kw}


def bms(value=92.0, day=TODAY, id="r", **kw):
    return {"id": id, "vehicle": "v", "pack": "original", "state": "confirmed", "measurement": "health", "basis": "usable capacity", "source": "OEM dashboard",
            "method": "BMS capacity estimate", "value": value, "miles": 30000, "date": day.isoformat(), **kw}


def run(v, readings):
    a = assess(readings, "original", TODAY)
    return fc.fit(v, readings, a, [], TODAY), fc.forecast(v, readings, a, [], TODAY)


@pytest.fixture
def in_use(monkeypatch):
    """A made-up model: flat 90 / 91 / 94.5 for every car."""
    flat = {"tree_info": []}
    params = {"switch_years": 7, "models": [dict(flat, base=b) for b in (90.0, 91.0, 94.5)], "conformal": [0.0] * 5}
    monkeypatch.setattr(hm, "hybrid", lambda: params)
    return params


def test_the_model_is_served_only_if_it_won():
    r = json.loads((REPORTS / "h_hybrid_reading.json").read_text())
    assert r["passes_rule_9"] == bool(r["selection"]["passes"] and r["selection_cv"]["passes"]) and r["rule"] == metrics.RULE
    assert (DATA / "h_hybrid.json").exists() == r["passes_rule_9"]


def test_without_the_model_the_forecast_is_the_line_fused_with_the_reading(monkeypatch):
    monkeypatch.setattr(hm, "hybrid", lambda: None)
    f, shown = run(vehicle(), [bms()])
    assert f["health"] == "line" and shown["observations"][0]["value"] == pytest.approx(92 - hm.reading_correction()[0], abs=1e-9)


def test_the_app_shows_the_models_own_range(in_use):
    f, shown = run(vehicle(), [bms()])
    mid, sd = fc._band(f["mean"], f["cov"], f["now"], f["noise"])
    assert f["health"] == "hybrid"
    assert (mid - fc.Z * sd, mid + fc.Z * sd) == pytest.approx((90.0, 94.5), abs=1e-6)  # the range, not the 91 median
    assert shown["observations"][0]["value"] == 92.0  # the chart still shows what was read


def test_the_range_still_widens_when_readings_conflict(in_use, monkeypatch):
    readings = [bms()]
    a = dict(assess(readings, "original", TODAY), warnings=["Same-day readings disagree materially"])
    f = fc.fit(vehicle(), readings, a, [], TODAY)
    assert 2 * fc.Z * fc._band(f["mean"], f["cov"], f["now"], f["noise"])[1] > 4.5 + 1


def test_only_the_latest_bms_reading_uses_the_model(in_use):
    old, new = bms(95.0, TODAY - timedelta(days=400), "a", miles=20000), bms(92.0, id="b")
    f, _ = run(vehicle(), [old, new])
    bias = hm.reading_correction()[0]
    assert f["obs"][0][1] == pytest.approx(95 - bias) and f["obs"][1][1] != pytest.approx(92 - bias)


@pytest.mark.parametrize("v, r", [
    (vehicle(8.0), bms()),  # too old for the trees
    (vehicle(make="Unknown", model="Car"), bms()),  # pack size unknown
    (vehicle(miles=400000), bms()),  # outside the training range
    (vehicle(), bms(source="Independent test", method="Measured usable energy")),  # a measured test is not a BMS value
    (vehicle(), bms(miles=None)),
])
def test_other_cases_keep_todays_path(in_use, v, r):
    assert run(v, [r])[0]["health"] == "line"


def test_a_range_wider_than_the_prior_is_not_used():
    prior = {"start": 100, "slope": -2, "start_sd": 1.0, "slope_sd": 0.3}
    assert fc._equivalent(prior, 4, (70.0, 85.0, 99.0)) is None


def test_compact_trees_give_the_same_range():
    f = json.loads((Path(__file__).with_name("fixtures") / "h_lgbm_parity.json").read_text())
    full = {"models": f["models"], "conformal": [0.5] * 5}
    small = C.compact(full)
    assert len(json.dumps(small)) < len(json.dumps(full))
    assert [C.lgbm_band(small, x) for x in f["probe"]] == [C.lgbm_band(full, x) for x in f["probe"]]


def test_an_older_pack_asks_for_a_measured_test():
    measured = bms(source="Independent test", method="Measured usable energy")
    assert run(vehicle(8.0), [bms()])[1]["needs_measured_test"] and run(vehicle(8.0), [])[1]["needs_measured_test"]
    assert not run(vehicle(8.0), [measured])[1]["needs_measured_test"]
    assert not run(vehicle(6.0), [bms()])[1]["needs_measured_test"]


# --- the proposed selection rule, on made-up numbers only -------------------------------


def _summary(error, width, coverage, cars=300, **kw):
    return {"mean_abs_error": error, "mean_width": width, "coverage": coverage, "improvement": {"ci": [0.1, 0.3]},
            "by_age_group": [{"from_years": 0, "cars": cars, "coverage": kw.get("group", coverage)}]}


def test_rule_9_is_in_force_until_both_team_members_agree():
    assert metrics.RULE == "rule-9"
    assert not metrics.selection_passes(_summary(1.0, 4, 0.80), _summary(1.5, 5, 0.81))[0]


@pytest.mark.parametrize("coverage, group, cars, passes", [
    (0.80, 0.80, 300, True), (0.83, 0.85, 300, True), (0.84, 0.80, 300, False), (0.76, 0.80, 300, False),
    (0.80, 0.74, 300, False), (0.80, 0.74, 99, True),
])
def test_the_proposed_rule_measures_distance_from_the_target(coverage, group, cars, passes):
    ok, reasons = metrics.selection_passes(_summary(1.0, 4, coverage, cars, group=group), _summary(1.5, 5, 0.81, cars), rule="proposed")
    assert ok == passes, reasons
    assert not metrics.selection_passes(_summary(1.45, 4, 0.8), _summary(1.5, 5, 0.8), rule="proposed")[0]
