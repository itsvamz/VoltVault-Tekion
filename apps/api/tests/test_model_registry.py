"""Model registry and model versions on every offer (Turn 4.5)."""

import json
import uuid

from fastapi.testclient import TestClient

from apps.api.app import registry
from apps.api.app.adapters import tekion
from apps.api.app.main import app, reproduce

client = TestClient(app)


def test_registry_lists_h_l_p_and_the_reading_correction_with_held_out_metrics():
    models = {m["id"]: m for m in registry.registry()["models"]}
    assert {"H", "L", "P", "reading_correction"} <= set(models)
    for m in models.values():
        assert m["status"] in {"in_use", "challenger", "retired", "research"}
        assert m["version"] and m["training"] and m["domain"]
    h = models["H"]["held_out"]
    assert h["label"] == "549 held-out cars from Czechia, Slovakia and Poland"
    assert h["mean_abs_error_ci"][0] < h["mean_abs_error"] < h["mean_abs_error_ci"][1]
    report = json.loads(open(models["H"]["report"]).read())
    assert report["dev_test"]["mean_abs_error"] == h["mean_abs_error"]
    assert models["H"]["domain"]["odometer_km"] == [0, 163600]
    # Not evaluated means not evaluated: no numbers are invented for P or the knee track.
    assert models["P"]["held_out"] is None and models["L-knee"]["held_out"] is None
    assert models["L-knee"]["status"] == "research"
    # Turn 7: L's numbers come from the leave-one-vehicle-out test on labelled fleet cars.
    life = json.loads(open(models["L-kalman"]["report"]).read())
    assert models["L"]["held_out"]["mean_abs_error"] == life["methods"]["bayes_line"]["mean_abs_error"]
    assert models["L-kalman"]["held_out"]["coverage"] == life["methods"]["model_l"]["coverage"]
    expected = "in_use" if life["selection"]["passes"] else "challenger"
    assert models["L-kalman"]["status"] == expected and models["L-kalman"]["selection"] == life["selection"]
    assert "Noise learned from 9 labelled vehicles" == models["L-kalman"]["training"]["note"]
    assert models["H-gbm"]["status"] == "retired" and models["H-gbm"]["selection"]["passes"] is False
    assert registry.versions() == {"H": "health-model-v1", "reading_correction": "reading-model-v1",
                                   "L": "bayes-v1 / remaining-life-v2", "P": "forecast-pricing-v3",
                                   "agent": "appraisal-agent-v2"}


def test_registry_lists_the_agent_as_not_a_model():
    from apps.api.app.agent import VERSION

    agent = {m["id"]: m for m in registry.registry()["models"]}["agent"]
    assert agent["version"] == VERSION and agent["status"] == "in_use"
    assert agent["held_out"] is None and agent["training"]["datasets"] == []
    assert "computes no numbers" in agent["training"]["note"]


def test_public_registry_is_read_only_and_has_no_internal_paths():
    r = client.get("/api/public/model-registry")
    assert r.status_code == 200
    body = r.json()
    assert [m["id"] for m in body["models"]] == [m["id"] for m in registry.registry()["models"]]
    assert "report" not in str(body) and "selection" not in body["models"][0]
    assert client.post("/api/public/model-registry").status_code == 405


def test_an_old_decision_reproduces_from_its_stored_inputs():
    client.post("/api/session", json={"role": "manager"})
    v = client.get("/api/vehicles/9").json()  # a vehicle no other test decides on
    d = client.post("/api/vehicles/9/appraisals", json={
        "revision": v["revision"], "base": v["base"], "included": v["included"],
        "reason": "Reviewed the readings with the technician", "operation_id": uuid.uuid4().hex,
        "decision_revision": v.get("decision_revision", 0), "policy_version": v["policy"]["version"],
    }).json()
    m = d["models"]
    assert m["versions"] == registry.versions()
    assert m["ranges"]["offer"] == d["recommendation"]["interval"]
    assert m["ranges"]["health_80"] == d["assessment"]["interval"]
    assert m["ranges"]["health_at_horizon_90"] == d["recommendation"]["pricing"]["health_at_horizon"]
    again = reproduce(d)
    assert again["interval"] == d["recommendation"]["interval"]
    assert again["adjustment"] == d["recommendation"]["adjustment"]
    assert again["pricing"] == d["recommendation"]["pricing"]

    # Later evidence changes the live vehicle, not the stored decision.
    tampered = json.loads(json.dumps(d))
    tampered["models"]["inputs"]["readings"] = []
    assert reproduce(tampered)["interval"] is None


def test_outbox_payload_carries_versions_as_an_optional_field():
    client.post("/api/session", json={"role": "manager"})
    sent = client.post("/api/vehicles/1/tekion/push").json()
    assert sent["payload"]["schema"] == "voltvault.battery-appraisal.v1"
    assert sent["payload"]["models"] == registry.versions()
    detail = {"recommendation": {"interval": [1, 2]}, "assessment": {}, "policy": {"version": "x"}}
    v = {"vin": "V", "stock": "S", "year": 2023, "make": "M", "model": "N", "miles": 1, "base": 1}
    assert "models" not in tekion.appraisal_payload(v, detail, "d", "t")


def test_every_model_in_the_registry_is_on_the_technology_page():
    """TECH_PLAN rule 12: a model that lost is still listed."""
    page = (registry.REGISTRY_FILE.parents[3] / "web/src/TechPlan.tsx").read_text()
    assert [m["id"] for m in registry.registry()["models"] if f'"{m["id"]}"' not in page] == []
