"""The price rule with replacement risk (step 5). Made-up cars; no claim about real prices."""

from datetime import date

import pytest

from apps.api.app import pricing as pr
from apps.api.app.domain import POLICY, appraisal
from apps.api.app.forecast import MODEL_NOISE, chance_below

TODAY = date(2026, 11, 16)
EVIDENCE = {"interval": [70, 80], "quality": "strong"}
# A verified US warranty: in term until November 2030, floor 70%.
FORD = {"id": "f", "make": "Ford", "model": "Mustang Mach-E", "year": 2023, "in_service": "2022-11-16", "miles": 40000, "pack": "original",
        "market": "US", "sale_state": "TX", "transfer_verified": True, "warranty_start_verified": True}
LINE = {"start": 100, "slope": -2.0, "start_sd": 1.0, "slope_sd": 0.5}


def fitted(health, loss, sd=1.0, age=4.0):
    """A pack at `health`% today that loses `loss` points a year."""
    return {"mean": (health + loss * age, -loss), "cov": [[sd**2, 0.0], [0.0, 0.3**2]], "now": age, "noise": MODEL_NOISE, "prior": LINE}


def price(fit, v=FORD, policy=POLICY, **kw):
    return pr.battery_pricing(v, fit, policy, TODAY, **kw)


def offer(p, cap=1e9):
    return appraisal(EVIDENCE, 100000, "no", dict(POLICY, cap=cap), p)["adjustment"]


def test_warranty_cover_removes_the_replacement_risk():
    worn = fitted(74, 3)
    covered, not_covered = price(worn), price(worn, dict(FORD, transfer_verified=False))
    assert covered["replacement"]["warranty_months"] == 36 and covered["replacement"]["chance"] == 0
    assert not_covered["replacement"]["warranty_months"] == 0 and not_covered["replacement"]["chance"] > 0.5
    assert offer(covered)[1] > offer(not_covered)[1]


def test_cover_ends_at_the_mileage_limit_or_the_floor():
    near = dict(FORD, miles=90000)  # 22,500 miles a year: 10,000 miles last about 5 months
    assert pr.covered_months(near, 4.0, TODAY) == (5, 70)
    bolt = dict(FORD, make="Chevrolet", model="Bolt EV", miles=20000)
    assert pr.covered_months(bolt, 4.0, TODAY) == (36, 60)
    # Chevrolet pays below 60%, so a pack between 60% and 70% is still the buyer's problem.
    assert price(fitted(74, 3), bolt)["replacement"]["chance"] > 0.5


def test_a_new_pack_is_the_most_a_battery_can_cost():
    """The lost capacity and the replacement never add up to more than one pack."""
    v = dict(FORD, transfer_verified=False)
    dead, perfect = price(fitted(40, 5), v), price(fitted(99.9, 0.0, sd=0.1), v)
    cost = dead["replacement"]["pack_cost"]
    assert dead["replacement"]["chance"] == 1.0
    gap = offer(perfect)[1] - offer(dead)[0]
    assert gap == pytest.approx(cost, rel=0.06)


def test_a_typical_pack_gets_no_risk_adjustment():
    typical = {"mean": (100, -2.0), "cov": [[1.0, 0.0], [0.0, 0.25]], "now": 4.0, "noise": MODEL_NOISE, "prior": LINE}
    assert price(typical)["replacement"]["amount"] == 0


def test_the_offer_falls_as_health_falls():
    v = dict(FORD, transfer_verified=False)
    lows, highs = zip(*(offer(price(fitted(h, 2.5), v)) for h in range(98, 50, -2)))
    assert list(lows) == sorted(lows, reverse=True) and list(highs) == sorted(highs, reverse=True)


def test_a_rate_from_real_sales_gets_no_extra_risk():
    market = {"status": "calibrated", "per_point": 120, "sales": 400, "interval": [90, 150], "method": "m"}
    assert price(fitted(74, 3), calibration=market)["replacement"] is None
    assert price(fitted(74, 3), dict(FORD, make="Unknown"))["replacement"] is None  # pack size unknown


def test_the_policy_cap_still_holds_and_the_default_cost_says_lower_bound():
    p = price(fitted(60, 4), dict(FORD, transfer_verified=False))
    assert appraisal(EVIDENCE, 30000, "no", POLICY, p)["adjustment"] == [-POLICY["cap"]] * 2
    assert max(appraisal(EVIDENCE, 30000, "no", POLICY, p)["uncapped"]) < -POLICY["cap"]
    assert appraisal(EVIDENCE, 30000, "no", dict(POLICY, cap=1e9), p)["uncapped"] is None
    assert "lower bound" in p["per_point_basis"]
    quoted = dict(POLICY, pack_cost_overrides={"Ford Mustang Mach-E": 200}, pack_cost_sources={"Ford Mustang Mach-E": "Dealer quote 14"})
    q = price(fitted(60, 4), policy=quoted)
    assert "lower bound" not in q["per_point_basis"] and "Dealer quote 14" in q["per_point_basis"]


def test_decisions_saved_before_this_rule_still_recompute():
    old = price(fitted(74, 3), method="forecast-pricing-v2")
    assert old["method"] == "forecast-pricing-v2" and old["replacement"] is None
    points = [(x - old["typical_at_horizon"]) * old["per_point"] for x in old["health_at_horizon"]]
    assert offer(old) == [round(x) for x in points]


def test_the_chance_uses_the_life_model():
    f = fitted(74, 3)
    r = price(f, dict(FORD, transfer_verified=False))["replacement"]
    assert r["chance"] == round(chance_below(f, 70, [36])[36], 3)
