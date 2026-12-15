"""Repair-order battery extraction (Turn 6.3): rules, LLM path, charge-level rule,
candidates never used as labels, and the synthetic evaluation report."""

import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.app.main import _sign_session, app
from apps.api.app.platform import dealers, ro_extract
from apps.api.app.store import all_records, engine, get
from apps.api.tests.test_platform import clean, inventory, send
from scripts.platform import ro_eval


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.setenv("APC_WEBHOOK_SECRET", "test-webhook-secret")
    for k in ("ANTHROPIC_API_KEY", "AI_BASE_URL", "AI_CHAT_MODEL", "AI_VISION_MODEL"):
        monkeypatch.delenv(k, raising=False)


@pytest.mark.parametrize("note, expected", [
    ("Ran Midtronics battery test on 2026-10-02. SOH 87.5%. No faults stored.",
     {"value": 87.5, "unit": "%", "tool": "Midtronics", "date": "2026-10-02", "measurement_type": "health", "decision": "candidate"}),
    ("HV battery health check 3/14/2026: 91% capacity retention per GM MDI 2 report.",
     {"value": 91.0, "unit": "%", "tool": "GM MDI", "date": "2026-03-14", "measurement_type": "health", "decision": "candidate"}),
    ("Vehicle arrived with battery at 64% charge. Charged overnight.",
     {"value": 64.0, "measurement_type": "charge_level", "decision": "rejected"}),
    ("Battery at 40% charge on arrival. LeafSpy test Nov 2, 2026: SOH 78%.",
     {"value": 78.0, "measurement_type": "health", "tool": "LeafSpy", "date": "2026-11-02", "decision": "candidate"}),
    ("Measured usable capacity 52.1 kWh with Autel MaxiSys on 2026-09-01.",
     {"value": 52.1, "unit": "kWh", "measurement_type": "capacity", "decision": "rejected"}),
    ("Replaced cabin air filter. Rotated tires.",
     {"value": None, "measurement_type": None, "decision": "none"}),
])
def test_rule_parser(note, expected):
    got = ro_extract.extract(note)
    assert got["extractor"] == "rules"
    assert {k: got[k] for k in expected} == expected


def test_charge_level_is_never_health_even_from_an_llm():
    assert ro_extract.decide({"value": 80, "unit": "%", "measurement_type": "charge_level"})["decision"] == "rejected"
    assert ro_extract.decide({"value": 180, "unit": "%", "measurement_type": "health"})["decision"] == "rejected"


class FakeLLM:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.prompts = result, error, []

    def with_structured_output(self, schema):
        assert schema is ro_extract.ROReading
        return self

    def invoke(self, prompt):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return ro_extract.ROReading(**self.result)


def test_llm_structured_extraction_and_fallback():
    llm = FakeLLM({"value": 88.0, "unit": "%", "tool": "Hyundai GDS", "date": "2026-10-01", "measurement_type": "health"})
    got = ro_extract.extract("pack test came back at eighty-eight percent on GDS", llm=llm)
    assert got["extractor"] == "llm" and got["value"] == 88.0 and got["decision"] == "candidate"
    assert "eighty-eight" in llm.prompts[0] and "never health" in llm.prompts[0]
    charge = ro_extract.extract("charged to 90", llm=FakeLLM({"value": 90.0, "unit": "%", "measurement_type": "charge_level"}))
    assert charge["decision"] == "rejected"
    down = ro_extract.extract("SOH 91%", llm=FakeLLM(error=TimeoutError()))
    assert down["extractor"] == "rules (LLM failed: TimeoutError)" and down["value"] == 91.0


def test_model_choice_follows_the_agent_settings(monkeypatch):
    assert ro_extract.label() == "rules"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert ro_extract.label().startswith("llm:anthropic:")


def _ro(dealer, eid, ro, note, reports=(), vin="SBX9EV00000000051", when="2026-10-01"):
    return {"eventId": eid, "eventType": "repairOrder.closed", "dealerId": dealer, "data": {
        "repairOrderId": ro, "vin": vin, "vehicle": {"vin": vin, "fuelType": "ELECTRIC"}, "closedDate": when,
        "odometer": {"value": 41000, "unit": "MI"}, "technicianNotes": note, "diagnosticReports": list(reports),
        "operations": [{"opCode": "EVBAT01"}], "modifiedTime": when + "T12:00:00Z", "synthetic": True}}


def test_candidates_are_not_labels_until_a_person_confirms():
    dealers.connect("p-ro")
    api = TestClient(app)
    send(api, "p-ro", inventory("p-ro", "inv", vin="SBX9EV00000000051"))
    send(api, "p-ro", _ro("p-ro", "ro1", "RO-1", "Ran LeafSpy test on 2026-10-01. SOH 84%."))
    send(api, "p-ro", _ro("p-ro", "ro2", "RO-2", "Battery at 55% charge on arrival.", when="2026-10-05"))
    [cand] = [r for r in clean("p-ro", "battery_readings") if r["state"] == "candidate"]
    assert cand["value"] == 84.0 and cand["kind"] == "ro_note" and cand["extractor"] == "rules"
    assert [r["measurement"] for r in clean("p-ro", "battery_readings") if r["state"] == "rejected"] == ["charge_level"]
    with Session(engine) as s:
        assert [r for r in all_records(s, "reading", "p-ro")] == []  # not a reading, not a label
        drafts = [d for d in all_records(s, "draft", "p-ro") if d["origin"] == "ro_extraction"]
    assert len(drafts) == 1 and drafts[0]["state"] == "draft" and drafts[0]["value"] == 84.0
    tech = TestClient(app)
    tech.cookies.set("bt_session", _sign_session({"dealer": "p-ro", "role": "technician", "expires_at": time.time() + 3600}))
    assert tech.post(f"/api/capture-drafts/{drafts[0]['id']}/confirm").json()["status"] == "completed"
    with Session(engine) as s:
        assert get(s, "reading", drafts[0]["id"], "p-ro")["state"] == "confirmed"


def test_a_candidate_that_matches_the_tool_report_uses_the_tool_report():
    dealers.connect("p-ro-match")
    api = TestClient(app)
    send(api, "p-ro-match", inventory("p-ro-match", "inv", vin="SBX9EV00000000052"))
    report = {"tool": "LeafSpy", "measurementType": "SOH", "value": 84.0, "unit": "%", "testedAt": "2026-10-01"}
    send(api, "p-ro-match", _ro("p-ro-match", "ro1", "RO-9", "LeafSpy SOH 84% on 2026-10-01", [report], vin="SBX9EV00000000052"))
    states = sorted(r["state"] for r in clean("p-ro-match", "battery_readings"))
    assert states == ["confirmed", "matched_tool_report"]
    with Session(engine) as s:
        assert len(all_records(s, "reading", "p-ro-match")) == 1
        assert [d for d in all_records(s, "draft", "p-ro-match")] == []


def test_evaluation_counts_precision_and_recall_per_field():
    notes = [
        {"note": "SOH 90%", "labels": {"value": 90.0, "unit": "%", "tool": None, "date": None, "measurement_type": "health"}},
        {"note": "Battery at 50% charge", "labels": {"value": 50.0, "unit": "%", "tool": None, "date": None, "measurement_type": "charge_level"}},
        {"note": "State-of-health test with MDI 2: 74.7 pct.", "labels": {"value": 74.7, "unit": "%", "tool": "GM MDI", "date": None, "measurement_type": "health"}},
    ]
    r = ro_eval.evaluate(notes)
    assert r["per_field"]["value"] == {"precision": 1.0, "recall": 0.667, "extracted": 2, "labelled": 3, "correct": 2}
    assert r["per_field"]["tool"]["recall"] == 1.0 and r["charge_level_accepted_as_health"] == 0
    assert r["synthetic"] is True and r["label"] == ro_eval.LABEL


def test_committed_report_matches_a_fresh_run():
    committed = json.loads(ro_eval.REPORT.read_text())
    assert committed == json.loads(json.dumps(ro_eval.evaluate()))
    assert committed["notes"] == 500 and committed["synthetic"] is True


def test_every_place_the_scores_appear_carries_the_synthetic_label():
    """CLAUDE.md rule 10: extraction scores come from synthetic notes. Every surface that
    cites them says so, in the same words."""
    from pathlib import Path

    root = ro_eval.ROOT
    phrase = "synthetic notes, upper bound, not real-world performance"
    assert ro_eval.LABEL.lower() == phrase
    assert json.loads(ro_eval.REPORT.read_text())["label"] == ro_eval.LABEL
    registry = json.loads((root / "apps/api/app/data/model_registry.json").read_text())
    agent = next(m for m in registry["models"] if m["id"] == "agent")
    assert phrase in agent["planned"]
    surfaces = ["apps/web/src/TechPlan.tsx", "apps/web/src/TekionSync.tsx", "README.md", "docs/data-platform.md", "docs/TECH_PLAN.md"]
    for name in surfaces:
        text = Path(root / name).read_text()
        cites = "ro_extraction" in text or "synthetic notes" in text.lower()
        if cites:
            assert phrase in " ".join(text.lower().split()), name
