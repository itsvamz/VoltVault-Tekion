"""Health model: trained on real used EVs, checked on cars it never saw."""

from datetime import date

from apps.api.app import health_model as hm
from apps.api.app.forecast import forecast

TODAY = date(2026, 11, 16)


def car(**kw):
    return {"make": "Chevrolet", "model": "Bolt EV", "year": 2023, "in_service": "2023-04-18", "pack": "original",
            "miles": 30000, **kw}


def test_held_out_results_beat_the_fleet_prior_and_the_old_reading_update():
    r = hm.model()["test_results"]
    shipped = r["no_reading"][hm.model()["chosen"]]
    assert shipped["mean_abs_error"] < 0.75 * r["no_reading"]["fleet_prior"]["mean_abs_error"]
    assert shipped["mean_width"] < 0.6 * r["no_reading"]["fleet_prior"]["mean_width"]
    assert 0.76 <= shipped["coverage"] <= 0.86
    fused = r["with_reading"]["model_plus_learned_reading"]
    old = r["with_reading"]["app_v1_fleet_prior_plus_reading"]
    assert fused["mean_abs_error"] < old["mean_abs_error"] and fused["mean_width"] < old["mean_width"]


def test_coverage_holds_in_every_age_group_not_just_on_average():
    groups = hm.model()["test_results"]["by_age_group"][hm.model()["chosen"]]
    assert all(g["coverage"] >= 0.7 for g in groups)


def test_selection_was_benchmarked_against_gradient_boosting():
    m = hm.model()
    assert {"gradient_boosting", "linear", "age_bin_percentiles", "fleet_prior"} <= set(m["test_results"]["no_reading"])
    assert m["chosen"] in ("linear", "gradient_boosting") and m["selection_reason"]


def test_older_and_higher_mileage_cars_estimate_lower():
    young = hm.estimate(2, 20000, car())["estimate"]
    assert hm.estimate(5, 20000, car())["estimate"] < young
    assert hm.estimate(2, 60000, car())["estimate"] < young
    e = hm.estimate(3, 30000, car())
    assert e["interval"][0] < e["estimate"] <= e["interval"][1] <= 100


def test_outside_training_range_is_flagged():
    assert hm.estimate(3, 30000, car())["inside_training_range"]
    assert not hm.estimate(12, 30000, car())["inside_training_range"]
    assert not hm.estimate(3, 150000, car())["inside_training_range"]


def test_each_car_gets_its_own_rate_and_replacement_packs_fall_back():
    gentle = hm.car_prior(car(miles=20000), 3.6)
    heavy = hm.car_prior(car(miles=100000), 3.6)
    assert heavy["slope"] < gentle["slope"] < 0
    assert hm.car_prior(car(pack="replacement"), 3.6) is None
    assert hm.car_prior(car(miles=None), 3.6) is None


def test_forecast_without_readings_is_the_model_estimate():
    v = car()
    f = forecast(v, [], {"input_ids": []}, [], TODAY)
    est = hm.estimate(f["now_age"], v["miles"], v)
    assert f["status"] == "prior_only" and f["prior"]["kind"] == "health_model"
    assert abs(f["estimate"] - est["estimate"]) < 0.2
    assert "health model" in f["reason"]


def test_dashboard_readings_are_bias_corrected_and_trusted_less_than_a_diagnostic_tool():
    v = car()
    bias, _ = hm.reading_correction()

    def one(source):
        r = [{"id": "r", "date": "2026-11-01", "value": 88.0, "source": source}]
        return forecast(v, r, {"input_ids": ["r"]}, [], TODAY)

    dash, tool = one("OEM dashboard"), one("OEM diagnostic tool")
    prior = forecast(v, [], {"input_ids": []}, [], TODAY)["estimate"]
    # A low reading pulls the estimate down; the diagnostic tool, trusted more, pulls harder.
    assert tool["estimate"] < dash["estimate"] < prior
    assert bias < 0  # dashboards read low on these cars, so a dashboard value is corrected upward
