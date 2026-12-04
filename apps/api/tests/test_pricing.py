"""Battery-aware pricing: forecast health vs a typical pack, priced by pack size."""

from datetime import date, timedelta

from apps.api.app.domain import POLICY, appraisal
from apps.api.app.forecast import fit
from apps.api.app.pricing import battery_pricing

TODAY = date(2026, 11, 16)
EVIDENCE = {"interval": [88, 93], "quality": "strong"}


def vehicle(**kw):
    return {"id": "x", "make": "Chevrolet", "model": "Bolt EV", "year": 2023, "pack": "original",
            "in_service": "2022-11-16", **kw}


def pricing(values, v=None, policy=POLICY):
    v = v or vehicle()
    rs = [{"id": f"r{i}", "date": str(TODAY - timedelta(days=d)), "value": h, "source": "OEM diagnostic tool"}
          for i, (d, h) in enumerate(values)]
    f = fit(v, rs, {"input_ids": [r["id"] for r in rs]}, [], TODAY)
    return battery_pricing(v, f, policy, TODAY)


def test_faster_than_typical_pack_is_discounted_and_slower_gets_a_premium():
    worn = appraisal(EVIDENCE, 25000, "no", POLICY, pricing([(1200, 98), (600, 92), (20, 86)]))
    kept = appraisal(EVIDENCE, 25000, "no", POLICY, pricing([(1200, 99.5), (600, 99), (20, 98.5)]))
    assert worn["adjustment"][1] < 0 < kept["adjustment"][0]


def test_bigger_pack_is_worth_more_per_point():
    bolt = pricing([(400, 95), (20, 93)])
    mach_e = pricing([(400, 95), (20, 93)], vehicle(make="Ford", model="Mustang Mach-E", year=2024))
    assert bolt["per_point"] == round(65 * 108 / 100)
    assert mach_e["per_point"] > bolt["per_point"]


def test_thin_evidence_gives_a_wider_offer():
    one = pricing([(20, 92)])
    many = pricing([(1200, 98), (900, 96.5), (600, 95), (300, 93.5), (20, 92)])
    width = lambda p: p["health_at_horizon"][1] - p["health_at_horizon"][0]  # noqa: E731
    assert width(one) > width(many)


def test_adjustment_is_capped_and_skipped_when_battery_is_already_priced_in():
    p = pricing([(1200, 99), (600, 85), (20, 72)])
    assert min(appraisal(EVIDENCE, 25000, "no", POLICY, p)["adjustment"]) == -POLICY["cap"]
    included = appraisal(EVIDENCE, 25000, "yes", POLICY, p)
    assert included["adjustment"] == [0, 0] and included["pricing"] is None


def test_falls_back_to_the_flat_rate_without_pack_cost_or_pack_age():
    legacy = {k: v for k, v in POLICY.items() if k != "pack_cost_per_kwh"}
    assert pricing([(20, 92)], policy=legacy) is None
    assert battery_pricing(vehicle(), None, POLICY, TODAY) is None
    flat = appraisal(EVIDENCE, 25000, "no", POLICY, None)
    assert flat["adjustment"] == [(88 - 90) * 125, (93 - 90) * 125]


def test_backtest_holds_out_the_latest_reading():
    from apps.api.app.domain import assess
    from apps.api.app.forecast import backtest

    def reading(i, days, value):
        return {"id": f"r{i}", "vehicle": "x", "pack": "original", "state": "confirmed",
                "measurement": "health", "source": "OEM diagnostic tool", "basis": "usable capacity",
                "date": str(TODAY - timedelta(days=days)), "value": value}

    steady = [reading(i, d, h) for i, (d, h) in enumerate([(1100, 97.5), (730, 96), (365, 94.5), (20, 92.5)])]
    jump = [reading(i, d, h) for i, (d, h) in enumerate([(1100, 97.5), (730, 96), (365, 94.5), (20, 99.5)])]
    out = backtest([(vehicle(), steady, []), (vehicle(id="y"), jump, [])], assess, TODAY)
    assert out["packs"] == 2
    by_id = {r["vehicle"]: r for r in out["rows"]}
    assert by_id["x"]["inside"] and by_id["x"]["readings_used"] == 3
    assert not by_id["y"]["inside"]  # a sudden jump is outside the range


def test_backtest_endpoint_reports_coverage():
    from fastapi.testclient import TestClient

    from apps.api.app.main import app

    c = TestClient(app)
    c.post("/api/session", json={"role": "manager"})
    d = c.get("/api/forecast/backtest").json()
    assert d["packs"] > 0 and 0 <= d["coverage"] <= 1 and d["target_coverage"] == 0.8
