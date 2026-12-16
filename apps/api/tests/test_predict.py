"""POST /api/predict and the appraisal agent on the step 3 to 5 models."""

import uuid

import pytest
from fastapi.testclient import TestClient

from apps.api.app import predict, registry
from apps.api.app.agent import explain
from apps.api.app.main import app, reproduce
from apps.api.app.ml import model_l

client = TestClient(app)
SHAPE = {"model", "model_version", "dataset_version", "inputs", "estimate", "low", "high", "coverage", "extra"}


def as_role(role):
    assert client.post("/api/session", json={"role": role}).status_code == 200


def ask(vid, **kw):
    return client.post("/api/predict", json={"vehicle_id": vid, **kw})


def test_a_manager_gets_health_life_and_price_in_the_agreed_shape():
    as_role("manager")
    out = ask("sf-01").json()
    h, life, p = out["predictions"]
    assert [r["model"] for r in out["predictions"]] == ["H", "L", "P"] and out["hidden"] == []
    assert all(set(r) == SHAPE and r["model_version"] == registry.versions()[r["model"]] for r in (h, life, p))
    assert h["low"] < h["estimate"] < h["high"] and (h["coverage"], p["coverage"]) == (0.8, 0.9)
    assert h["dataset_version"].startswith("health-bev-")
    assert life["inputs"]["health_today"] == h["estimate"]  # life starts from health
    assert p["extra"]["pricing"]["replacement"]["chance"] > 0.9  # this Leaf is forecast near 63%


def test_the_numbers_are_the_ones_on_the_car_page():
    as_role("manager")
    page = client.get("/api/vehicles/sf-08").json()
    h, life, p = ask("sf-08").json()["predictions"]
    assert h["estimate"] == page["forecast"]["estimate"]
    assert [p["low"], p["high"]] == page["recommendation"]["interval"] and p["extra"]["adjustment"] == page["recommendation"]["adjustment"]
    assert life["extra"]["chances"] == page["forecast"]["chances"]


@pytest.mark.parametrize("role", ["sales", "technician"])
def test_other_roles_see_no_price_anywhere(role):
    as_role(role)
    r = ask("sf-01")
    assert r.status_code == 200 and [x["model"] for x in r.json()["predictions"]] == ["H", "L"] and r.json()["hidden"] == ["P"]
    for word in ("starting_value", "pack_cost", "per_point", "adjustment", "policy", "offer", "USD"):
        assert word not in r.text
    page = client.get("/api/vehicles/sf-01")
    assert "recommendation" not in page.json() and "uncapped" not in page.text


def test_it_needs_a_session_and_a_car_of_this_dealer():
    assert TestClient(app).post("/api/predict", json={"vehicle_id": "sf-01"}).status_code == 401
    as_role("manager")
    assert ask("no-such-car").status_code == 404 and ask("").status_code == 422


def test_unknown_pack_age_gives_a_reason_not_a_number(monkeypatch):
    as_role("manager")
    monkeypatch.setattr(predict.fc, "fit", lambda *a: None)
    out = ask("sf-01").json()
    assert out["predictions"] == [] and "Pack age is unknown" in out["reason"]


def test_a_saved_decision_recomputes_with_its_trim_and_warranty_inputs():
    as_role("manager")
    v = client.get("/api/vehicles/sf-03").json()  # a Leaf: the trim decides 40 or 62 kWh
    d = client.post("/api/vehicles/sf-03/appraisals", json={
        "revision": v["revision"], "base": v["base"], "included": v["included"], "reason": "Reviewed with the technician",
        "operation_id": uuid.uuid4().hex, "decision_revision": v.get("decision_revision", 0), "policy_version": v["policy"]["version"]}).json()
    assert d["recommendation"]["pricing"]["capacity_kwh"] == [62.0, 62.0]
    assert reproduce(d)["pricing"] == d["recommendation"]["pricing"]


# --- agent text -------------------------------------------------------------------------


def _facts(**price):
    return {"vehicle": {"year": 2019, "make": "Nissan", "model": "Leaf", "miles": 60000}, "offer": {"amount": 9000},
            "health": {"interval": [69, 75], "range_level": 80, "reading_dates": 2, "quality": "strong", "needs_measured_test": True},
            "life": {"applied": "bayesian_line", "thresholds": [], "status": "projected", "reason": "x"},
            "price": {"interval": [8000, 10000], "adjustment": [-1500, -1500], "starting_value": 10500, "range_level": 90, "applied": "rule", "horizon_years": 3,
                      "uncapped": [-3000, -2800],
                      "replacement": {"below_percent_health": 70, "chance_percent": 99, "typical_chance_percent": 8, "amount": -2700, "pack_cost": 4320, "warranty_months": 0}, **price}}


def test_the_explanation_states_the_risk_the_cap_and_the_missing_test():
    f = _facts()
    text = explain.template(f)
    assert "below 70% health within 3 years without warranty cover: 99%, against 8% for a typical car" in text
    assert "dealer cap limits" in text and "measured capacity test is needed" in text
    assert explain.unmatched_numbers(text, f) == [] and explain.contradictions(text, f) == []
    assert "warranty cover" not in explain.template(_facts(replacement=None, uncapped=None))


def test_claims_about_model_l_must_match_the_method_that_answered():
    line, learned = _facts(), _facts()
    learned["life"]["applied"] = "model_l"
    assert "Life comes from Model L." in explain.template(learned) and explain.contradictions(explain.template(learned), learned) == []
    assert explain.contradictions("Remaining life comes from Model L.", line) == ["it says Model L set the remaining life, but the forecast did"]
    assert explain.contradictions("Life uses the forecast because Model L is not shipped yet.", learned)


def test_the_agent_reports_the_life_method_in_use(monkeypatch):
    from apps.api.app.agent import tools

    out = tools.model_l.invoke({"dealer": "demo", "vehicle_id": "sf-01"})
    assert out["applied"] == ("model_l" if model_l.in_use() else "bayesian_line") and [c["years"] for c in out["chance_above_percent"]] == [3, 5]
