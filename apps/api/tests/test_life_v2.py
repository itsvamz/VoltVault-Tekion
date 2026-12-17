"""Model L version 2 (step 4): learned spread of wear rates, and the chance of staying above
80% and 70%. Cars here are made up; performance comes only from docs/ml/reports/model_l.json."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from apps.api.app import forecast as fc
from apps.api.app import health_model as hm
from apps.api.app import registry
from apps.api.app.domain import assess
from apps.api.app.ml import metrics, model_l

TODAY = date(2026, 12, 1)
REPORTS = Path(__file__).resolve().parents[3] / "docs/ml/reports"
REPORT = json.loads((REPORTS / "model_l.json").read_text())
V2 = model_l.load(model_l.PARAMS2)


def car(age=4.0, miles=30000, **kw):
    start = TODAY - timedelta(days=round(age * 365.25))
    return {"id": "v", "pack": "original", "make": "Chevrolet", "model": "Bolt EV", "year": start.year, "in_service": start.isoformat(), "miles": miles, **kw}


def reading(value, days_ago, id):
    return {"id": id, "vehicle": "v", "pack": "original", "state": "confirmed", "measurement": "health", "basis": "usable capacity", "source": "Independent test",
            "method": "Measured usable energy", "value": value, "miles": 30000, "date": (TODAY - timedelta(days=days_ago)).isoformat()}


def fit(v, readings=()):
    return fc.fit(v, list(readings), assess(list(readings), "original", TODAY), [], TODAY)


def width(f, months):
    return 2 * fc.Z * fc._band(f["mean"], f["cov"], f["now"] + months / 12, f["noise"])[1]


@pytest.fixture
def v2(monkeypatch):
    monkeypatch.setattr(model_l, "in_use", lambda: V2)


def test_the_shipped_parameters_match_the_reports():
    wear = json.loads((REPORTS / "wear_rate.json").read_text())
    assert V2["status"] == ("in_use" if REPORT["selection_v2"]["passes"] else "challenger")
    assert V2["wear"]["bands"] == wear["params"]["bands"] and wear["params"]["diagnostics"]["divergences"] == 0
    assert REPORT["wear_rate"]["dataset_version"] == wear["dataset"]["version"] in V2["dataset_versions"]
    assert V2["process_noise"] == [[0.0, 0.0], [0.0, 0.0]]


def test_the_life_method_shown_is_the_one_in_use():
    used = "model_l2" if REPORT["selection_v2"]["passes"] else "bayes_line"
    m = REPORT["methods"][used]
    assert registry.life_test()["inside"] == m["inside"] and registry.life_test()["cars"] == m["rows"]
    assert sum(x["id"] in ("L", "L-v2") and x["status"] == "in_use" for x in registry.registry()["models"]) == 1


def test_todays_range_stays_and_the_future_widens_faster(v2, monkeypatch):
    new = fit(car())
    monkeypatch.setattr(model_l, "in_use", lambda: None)
    old = fit(car())
    assert new["mean"] == pytest.approx(old["mean"])  # only the spread changes
    assert width(new, 0) == pytest.approx(2 * hm.estimate(4.0, 30000, car())["half_width"], abs=0.01)
    assert width(new, 36) > width(old, 36) and width(new, 60) - width(old, 60) > width(new, 36) - width(old, 36)


def test_an_unknown_pack_size_takes_the_widest_spread(v2):
    sd = hm.car_prior(car(make="Unknown", model="Car"), 4.0)["slope_sd"]
    assert sd == max(b["wear_sd"] for b in V2["wear"]["bands"])


def test_the_line_is_the_kalman_filter_with_a_constant_rate(v2):
    rs = [reading(95, 800, "a"), reading(93, 400, "b"), reading(90, 10, "c")]
    f = fit(car(), rs)
    x, P, t = [f["prior"]["start"], f["prior"]["slope"]], [[f["prior"]["start_sd"] ** 2, f["prior"]["cov"]], [f["prior"]["cov"], f["prior"]["slope_sd"] ** 2]], 0.0
    for at, y, s2, _ in f["obs"]:
        x, P = model_l.predict(x, P, at - t, V2["process_noise"])
        x, P, _, _ = model_l.update(x, P, y, s2)
        t = at
    x, P = model_l.predict(x, P, f["now"] - t, V2["process_noise"])
    mid, sd = fc._band(f["mean"], f["cov"], f["now"])
    assert (x[0], P[0][0] ** 0.5, x[1]) == pytest.approx((mid, sd, f["mean"][1]), abs=1e-9)


def test_the_chance_of_staying_above_a_level_only_falls():
    f = fit(car(6.0, 70000), [reading(84, 5, "a")])
    rows = fc.chances(f)
    assert [r["months"] for r in rows] == list(range(12, 121, 12))
    for level in ("80", "70"):
        values = [r["above"][level] for r in rows]
        assert all(0 <= v <= 1 for v in values) and values == sorted(values, reverse=True)
    assert all(r["above"]["70"] >= r["above"]["80"] for r in rows)
    # At the month the expected line meets 80%, the chance is even.
    month = fc.crossings(f, [80])[80]["expected"]
    assert fc.chance_below(f, 80, [month])[month] == pytest.approx(0.5, abs=0.05)


def test_a_pack_that_has_fallen_below_stays_below():
    f = dict(fit(car()), mean=(78.0, 1.0), now=0.0)  # a made-up pack that seems to recover
    below = fc.chance_below(f, 80, [0, 24, 60])
    assert below[0] <= below[24] <= below[60]


def test_interval_score_rewards_narrow_ranges_only_if_they_hold():
    assert metrics.interval_score([(1, 90, 88, 90, 92, 3)]) == 4
    assert metrics.interval_score([(1, 95, 88, 90, 92, 3)]) == 4 + 10 * 3
    assert metrics.interval_score([]) is None
    for m, s in REPORT["methods"].items():
        assert s["interval_score"] >= s["mean_width"], m


def test_the_technology_page_sentence_about_version_2_is_true():
    """TechPlan.tsx says why version 2 is not used; this fails if the report stops saying so."""
    m, v2 = REPORT["methods"], REPORT["methods"]["model_l2"]
    if REPORT["selection_v2"]["passes"]:
        return
    assert min(m, key=lambda k: m[k]["mean_abs_error"]) == "model_l2"
    assert v2["mean_width"] > m["bayes_line"]["mean_width"] and v2["improvement_vs_in_use"]["ci"][0] < 0
