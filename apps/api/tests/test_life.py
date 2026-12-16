"""Remaining-life projection: deterministic, evidence-gated, never a failure prediction."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from apps.api.app.domain import assess, remaining_life
from apps.api.app.main import app

client = TestClient(app)
TODAY = date(2026, 11, 16)


def login(role):
    client.post("/api/session", json={"role": role})


def crossing(pessimistic, expected, optimistic):
    return {"pessimistic": pessimistic, "expected": expected, "optimistic": optimistic}


FORECAST = {
    "annual_loss": 2.0,
    "annual_loss_interval": [1.2, 2.8],
    "crossings": {90.0: crossing(0, 0, 6), 80.0: crossing(30, 42, 54), 70.0: crossing(90, 102, 114)},
    "readings_used": 3,
    "prior_kind": "health_model",
}


def projection(forecast=FORECAST, **kw):
    a = dict(interval=[85, 89], slope=None, annual_miles=12000, quality="moderate", count=4)
    a.update(kw)
    return remaining_life(a, None, forecast)


def test_life_comes_from_the_forecast_crossings():
    life = projection()
    assert life["status"] == "projected"
    assert life["basis"] == "bayesian_forecast"
    assert life["annual_loss_pp"] == 2.0
    assert life["annual_loss_interval"] == [1.2, 2.8]
    assert [t["percent"] for t in life["thresholds"]] == [80, 70]
    eighty, seventy = life["thresholds"]
    # The pessimistic bound crosses first, the optimistic one last.
    assert eighty["months_range"] == [30, 54]
    assert eighty["miles_range"] == [30000, 54000]
    assert seventy["months_range"] == [90, 114]
    assert seventy["state"] == "projected"
    assert "Forecast loss of 2.0" in life["reason"] and "3 reading dates" in life["reason"]
    assert life["disclaimer"].startswith("Projection from the Bayesian forecast")


def test_observed_slope_is_only_a_trend_line():
    life = projection(slope=-5.0)
    assert life["annual_loss_pp"] == 2.0  # the forecast, not the observed slope
    assert life["observed_trend"] == {"annual_loss_pp": 5.0, "reason": None}
    assert life["thresholds"][0]["months_range"] == [30, 54]
    gated = projection(slope=None)["observed_trend"]
    assert gated["annual_loss_pp"] is None and "2 years" in gated["reason"]


def test_dealer_pricing_reference_is_added_once():
    life = remaining_life(dict(interval=[85, 89], slope=None), reference_health=90, forecast=FORECAST)
    assert [t["percent"] for t in life["thresholds"]] == [90.0, 80, 70]
    assert life["thresholds"][0]["label"] == "Dealer pricing reference"
    assert life["thresholds"][0]["months_range"] == [0, 6]
    duplicate = remaining_life(dict(interval=[85, 89], slope=None), reference_health=80, forecast=FORECAST)
    assert [t["percent"] for t in duplicate["thresholds"]] == [80.0, 70]


def test_no_projection_without_evidence_or_a_forecast():
    no_forecast = projection(forecast=None)
    assert no_forecast["status"] == "insufficient_evidence"
    assert all(t["months_range"] is None for t in no_forecast["thresholds"])
    assert "Pack age is unknown" in no_forecast["reason"]

    no_interval = remaining_life(dict(interval=None, slope=None), None, FORECAST)
    assert no_interval["status"] == "insufficient_evidence"
    assert no_interval["thresholds"][0]["state"] == "not_projectable"


def test_flat_or_rising_forecast_is_not_a_lifetime_estimate():
    for loss in (0.1, -0.4):
        life = projection(forecast=dict(FORECAST, annual_loss=loss))
        assert life["status"] == "stable"
        assert all(t["state"] == "no_measurable_loss" for t in life["thresholds"])


def test_thresholds_already_reached_open_ended_or_beyond_the_horizon():
    f = dict(FORECAST, crossings={80.0: crossing(0, 0, 0), 70.0: crossing(12, None, None)})
    below, open_ended = projection(forecast=f)["thresholds"]
    assert below["state"] == "at_or_below" and below["months_range"] == [0, 0]
    assert open_ended["months_range"] == [12, 240] and open_ended["open_ended"] is True

    f = dict(FORECAST, crossings={80.0: crossing(None, None, None), 70.0: crossing(None, None, None)})
    slow = projection(forecast=f, annual_miles=None)["thresholds"][0]
    assert slow["beyond_horizon"] is True
    assert slow["miles_range"] is None


def reading(i, days_ago, value, miles):
    return {
        "id": f"mileage-{i}",
        "pack": "original",
        "state": "confirmed",
        "measurement": "health",
        "basis": "usable capacity",
        "value": value,
        "date": str(TODAY - timedelta(days=days_ago)),
        "miles": miles,
        "source": "OEM diagnostic tool",
        "method": "BMS capacity estimate",
        "reference_basis": "Original usable capacity",
        "created_at": "2026-01-01T00:00:00+00:00",
    }


def test_trend_gate_needs_two_years_not_three_dates_over_six_months():
    # Three dates over 7 months: the old gate passed this; it is noise, not a trend.
    short = assess([reading(1, 240, 95, 22000), reading(2, 120, 93, 26000), reading(3, 20, 94, 30000)], "original", TODAY)
    assert short["slope"] is None and short["scenarios"] == []
    # Two dates 2 years apart, no conflicts: a trend.
    long = assess([reading(1, 760, 95, 10000), reading(2, 20, 92, 34000)], "original", TODAY)
    assert long["slope"] is not None
    # Just under 2 years: still no trend.
    almost = assess([reading(1, 749, 95, 10000), reading(2, 20, 92, 34000)], "original", TODAY)
    assert almost["slope"] is None


def test_assess_derives_annual_mileage_from_confirmed_history():
    readings = [reading(1, 640, 95, 22000), reading(2, 400, 94, 26000), reading(3, 60, 92, 34000)]
    a = assess(readings, "original", TODAY)
    assert a["slope"] is None  # 580 days is under the 2-year trend span
    assert a["annual_miles"] == round(12000 / (580 / 365.25))
    assert remaining_life(a, None, FORECAST)["annual_miles"] == a["annual_miles"]


def test_workspace_and_report_keep_the_dealer_reference_internal():
    login("manager")
    manager = client.get("/api/vehicles/1").json()
    assert manager["life"]["status"] == "projected"
    assert [t["percent"] for t in manager["life"]["thresholds"]] == [90.0, 80.0, 70.0]
    assert manager["life"]["annual_loss_pp"] is not None
    assert manager["life"]["basis"] == "bayesian_forecast"
    assert manager["life"]["annual_loss_pp"] == manager["forecast"]["annual_loss"]

    login("sales")
    sales = client.get("/api/vehicles/1").json()
    assert [t["percent"] for t in sales["life"]["thresholds"]] == [80.0, 70.0]
    assert "policy" not in sales and "base" not in sales

    login("manager")
    report = client.post("/api/vehicles/1/reports", json={"valid_days": 90}).json()
    payload = report["payload"]["life"]
    assert [t["percent"] for t in payload["thresholds"]] == [80.0, 70.0]
    client.post("/api/reports/" + report["id"] + "/publish")
    public = client.get("/api/public/reports/" + report["token"]).json()
    assert public["life"] == payload
    assert "Dealer pricing reference" not in str(public)


def test_projection_travels_with_an_immutable_snapshot():
    login("manager")
    report = client.post("/api/vehicles/5/reports", json={"valid_days": 30}).json()
    frozen = report["payload"]["life"]
    client.post("/api/reports/" + report["id"] + "/publish")
    visit = client.post("/api/vehicles/5/intake-visit")
    if visit.status_code == 200:
        draft = client.post(
            "/api/service-visits/" + visit.json()["id"] + "/capture-drafts",
            json={
                "value": 80,
                "measurement": "health",
                "date": "2026-11-15",
                "odometer": 47000,
                "unit": "mi",
                "source": "Independent test",
                "basis": "usable capacity",
                "pack": "original",
            },
        ).json()
        client.post("/api/capture-drafts/" + draft["id"] + "/confirm")
    public = client.get("/api/public/reports/" + report["token"]).json()
    assert public["life"] == frozen
