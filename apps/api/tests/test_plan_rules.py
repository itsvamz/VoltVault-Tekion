"""Rule changes TECH_PLAN requires (Turn 4.4): 90% pricing ranges, replacement cost,
the training-domain guard and no double counting of mileage."""

import time
from datetime import date, timedelta

from fastapi.testclient import TestClient

from apps.api.app import health_model
from apps.api.app.domain import POLICY, appraisal
from apps.api.app.forecast import Z, _band, fit, forecast
from apps.api.app.main import _sign_session, app
from apps.api.app.pricing import Z90, battery_pricing, pack_cost

TODAY = date(2026, 11, 16)
EVIDENCE = {"interval": [88, 93], "quality": "strong"}


def vehicle(**kw):
    return {"id": "x", "make": "Chevrolet", "model": "Bolt EV", "year": 2023, "pack": "original",
            "in_service": "2022-11-16", "miles": 30000, **kw}


def fitted(v, values=((400, 95), (20, 93))):
    rs = [{"id": f"r{i}", "date": str(TODAY - timedelta(days=d)), "value": h, "source": "OEM diagnostic tool"}
          for i, (d, h) in enumerate(values)]
    return fit(v, rs, {"input_ids": [r["id"] for r in rs]}, [], TODAY)


def test_pricing_uses_a_90_percent_range_and_displays_stay_at_80():
    v = vehicle()
    f = fitted(v)
    p = battery_pricing(v, f, POLICY, TODAY)
    mean, sd = _band(f["mean"], f["cov"], f["now"] + p["horizon_years"])
    assert Z90 == 1.645 and Z == 1.2816
    assert p["coverage"] == 0.9
    assert p["health_at_horizon"] == [round(mean - Z90 * sd, 1), round(mean + Z90 * sd, 1)]
    shown = forecast(v, [], {"input_ids": []}, [], TODAY)
    assert shown["coverage"] == 0.8


def test_per_model_replacement_cost_overrides_the_policy_value():
    policy = dict(POLICY, pack_cost_overrides={"chevrolet bolt ev": 150, "Nissan Leaf": 130},
                  pack_cost_sources={"chevrolet bolt ev": "Dealer service quote, Nov 2026"})
    assert pack_cost(vehicle(), policy) == (150.0, True)
    assert pack_cost(vehicle(model="Bolt EUV"), policy) == (108.0, False)
    v = vehicle()
    p = battery_pricing(v, fitted(v), policy, TODAY)
    assert "dealer override" in p["per_point_basis"] and "source: Dealer service quote, Nov 2026" in p["per_point_basis"]
    base = battery_pricing(v, fitted(v), POLICY, TODAY)
    assert p["per_point"] > base["per_point"]


def test_policy_endpoint_saves_and_validates_overrides():
    c = TestClient(app)  # its own dealer, so the demo dealer's policy is untouched
    c.cookies.set("bt_session", _sign_session({"dealer": "policy-test", "role": "manager", "expires_at": time.time() + 3600}))
    policy = c.get("/api/sources").json()["policy"]
    body = {k: policy[k] for k in ("reference_health", "dollars_per_point", "pack_cost_per_kwh", "cap", "reserve")}
    bad = c.post("/api/settings/appraisal-policy", json=dict(body, previous_version=policy["version"], pack_cost_overrides={"X": 150}))
    assert bad.status_code == 422
    # Turn 8: every override says where its cost comes from.
    unsourced = c.post("/api/settings/appraisal-policy", json=dict(body, previous_version=policy["version"], pack_cost_overrides={"Nissan Leaf": 140}))
    assert unsourced.status_code == 422 and "comes from" in unsourced.text
    ok = c.post("/api/settings/appraisal-policy", json=dict(body, previous_version=policy["version"], pack_cost_overrides={"Nissan Leaf": 140},
                                                            pack_cost_sources={"Nissan Leaf": "Dealer service quote"}))
    assert ok.status_code == 200 and ok.json()["pack_cost_overrides"] == {"Nissan Leaf": 140}
    assert ok.json()["pack_cost_sources"] == {"Nissan Leaf": "Dealer service quote"}


def test_outside_the_training_domain_uses_the_fleet_prior_and_says_so():
    msg = health_model.domain_message()
    assert msg == "Outside the model's training range (ages 0–8.3 yrs, up to 163,600 km): using the fleet prior"
    inside = vehicle()
    old = vehicle(year=2014, in_service="2014-06-01", miles=60000)
    far = vehicle(miles=130000)  # about 209,000 km
    assert health_model.car_prior(inside, 4.0)["kind"] == "health_model"
    assert health_model.car_prior(old, 12.5) is None
    assert health_model.car_prior(far, 4.0) is None
    for v in (old, far):
        f = forecast(v, [], {"input_ids": []}, [], TODAY)
        assert f["prior"]["kind"] == "fleet"
        assert f["domain"] == {"inside": False, "message": msg}
        assert msg in f["reason"]
    assert forecast(inside, [], {"input_ids": []}, [], TODAY)["domain"] == {"inside": True, "message": None}


def test_no_separate_mileage_discount_is_applied():
    """The typical line is already specific to the car's mileage (TECH_PLAN, Model P)."""
    for miles in (10000, 60000):
        v = vehicle(miles=miles)
        p = battery_pricing(v, fitted(v), POLICY, TODAY)
        rec = appraisal(EVIDENCE, 25000, "no", POLICY, p)
        expected = [round(max(-POLICY["cap"], min(POLICY["cap"], (x - p["typical_at_horizon"]) * p["per_point"])))
                    for x in p["health_at_horizon"]]
        assert rec["adjustment"] == expected
        assert rec["interval"] == [25000 + x for x in expected]
        assert not [k for k in p if "mile" in k]
