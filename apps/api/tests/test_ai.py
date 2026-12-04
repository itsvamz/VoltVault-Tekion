"""Bayesian forecast and stateless AI/OCR readers."""

from datetime import date, timedelta
from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image

from apps.api.app.adapters import vision_ai
from apps.api.app.forecast import forecast
from apps.api.app.main import app

TODAY = date(2026, 11, 16)
VEHICLE = {"id": "x", "pack": "original", "in_service": "2022-11-16", "year": 2023}


def reading(i, days_ago, value, source="OEM diagnostic tool"):
    return {"id": f"r{i}", "date": str(TODAY - timedelta(days=days_ago)), "value": value, "source": source}


def run(rs, vehicle=VEHICLE, events=()):
    return forecast(vehicle, rs, {"input_ids": [r["id"] for r in rs]}, list(events), TODAY)


def test_no_readings_falls_back_to_the_fleet_prior():
    f = run([])
    assert f["status"] == "prior_only"
    assert f["evidence_weight"] == 0
    assert f["age_years"] == 4.0
    # 100 - 2.3 %/yr * 4 years
    assert f["estimate"] == 90.8
    lo, hi = f["interval"]
    assert lo < 90.8 < hi


def test_readings_pull_the_estimate_toward_the_vehicle():
    healthy = run([reading(i, d, v) for i, (d, v) in enumerate([(900, 98.5), (500, 97.8), (60, 97.0)])])
    worn = run([reading(i, d, v) for i, (d, v) in enumerate([(900, 93.0), (500, 89.0), (60, 85.0)])])
    assert healthy["status"] == worn["status"] == "updated"
    assert healthy["estimate"] > 95 > 87 > worn["estimate"]
    assert healthy["annual_loss"] < 2.3 < worn["annual_loss"]
    assert healthy["evidence_weight"] > 0.3


def test_more_evidence_narrows_the_interval():
    one = run([reading(0, 30, 92)])
    many = run([reading(i, d, 92 + i * 0.4) for i, d in enumerate([30, 200, 400, 600, 800, 1000])])

    def width(f):
        return f["interval"][1] - f["interval"][0]

    prior = run([])
    assert width(prior) > width(one) > width(many)
    assert many["evidence_weight"] > one["evidence_weight"]


def test_conflicting_evidence_widens_the_range_and_says_why():
    rs = [reading(i, d, v) for i, (d, v) in enumerate([(650, 93.0), (430, 91.8), (210, 90.6), (25, 99.0)])]
    ids = [r["id"] for r in rs]
    calm = forecast(VEHICLE, rs, {"input_ids": ids, "warnings": []}, [], TODAY)
    flagged = forecast(
        VEHICLE, rs, {"input_ids": ids, "warnings": ["Unexplained change needs review"]}, [], TODAY
    )

    def width(f):
        return f["interval"][1] - f["interval"][0]

    assert width(flagged) > width(calm)
    assert flagged["warnings"] == ["Unexplained change needs review"]
    assert "conflict" in flagged["reason"]


def test_stale_evidence_is_not_treated_as_a_conflict():
    rs = [reading(0, 800, 92)]
    stale = forecast(
        VEHICLE, rs, {"input_ids": ["r0"], "warnings": ["Evidence is stale; obtain a current reading"]}, [], TODAY
    )
    assert stale["warnings"] == []


def test_same_day_readings_count_once():
    f = run([reading(0, 30, 91), reading(1, 30, 93)])
    assert f["readings_used"] == 1
    assert f["observations"][0]["value"] == 92


def test_replacement_pack_restarts_the_clock():
    v = dict(VEHICLE, pack="replacement")
    swap = {"type": "Pack replacement", "date": str(TODAY - timedelta(days=365))}
    f = run([], v, [swap])
    assert f["age_basis"] == "pack replacement date"
    assert f["age_years"] == 1.0


def test_unknown_in_service_uses_model_year_and_says_so():
    f = run([], dict(VEHICLE, in_service=None))
    assert f["age_basis"] == "model year (approximate)"


def test_thresholds_are_ordered_and_bounded():
    f = run([reading(i, d, v) for i, (d, v) in enumerate([(900, 93.0), (500, 89.0), (60, 85.0)])])
    eighty = f["thresholds"][0]
    assert eighty["percent"] == 80
    m = eighty["months"]
    assert m["pessimistic"] <= m["expected"] <= m["optimistic"]


def test_vehicle_detail_includes_forecast_for_every_role():
    for role in ("manager", "technician", "sales"):
        c = TestClient(app)
        c.post("/api/session", json={"role": role})
        f = c.get("/api/vehicles/1").json()["forecast"]
        assert f["method"] == "bayes-v1"
        assert f["status"] == "updated"


def test_vehicle_with_no_readings_still_gets_an_estimate():
    c = TestClient(app)
    c.post("/api/session", json={"role": "manager"})
    v = c.get("/api/vehicles/2").json()
    assert v["assessment"]["interval"] is None
    assert v["forecast"]["status"] == "prior_only"
    assert v["forecast"]["interval"]


def tech():
    c = TestClient(app)
    c.post("/api/session", json={"role": "technician"})
    return c


def test_browser_ocr_text_goes_through_the_safety_parser():
    c = tech()
    health = c.post("/api/extract/text", json={"text": "Battery health: 92%\nOdometer: 28500 mi"}).json()
    assert health["measurement"] == "health" and health["value"] == 92
    assert health["engine"].startswith("Tesseract.js")
    charge = c.post("/api/extract/text", json={"text": "Battery: 80%\nCharge level only"}).json()
    assert charge["measurement"] == "ambiguous" and charge["value"] is None


def test_sales_cannot_extract():
    c = TestClient(app)
    c.post("/api/session", json={"role": "sales"})
    assert c.post("/api/extract/text", json={"text": "SOH 90%"}).status_code == 403


def png():
    b = BytesIO()
    Image.new("RGB", (40, 20), "white").save(b, format="PNG")
    return b.getvalue()


def test_ai_reader_reports_unavailable_without_config(monkeypatch):
    monkeypatch.delenv("AI_BASE_URL", raising=False)
    c = tech()
    assert c.get("/api/ai/status").json() == {"vision": False, "model": None, "chat": False, "chat_model": None}
    r = c.post("/api/extract/ai", files={"file": ("s.png", png(), "image/png")}).json()
    assert r["status"] == "unavailable"


def test_ai_transcript_is_classified_by_rules_not_the_model(monkeypatch):
    monkeypatch.setenv("AI_BASE_URL", "http://ai.invalid/v1")
    monkeypatch.setenv("AI_VISION_MODEL", "qwen3-vl:2b-instruct")
    monkeypatch.setattr(vision_ai, "transcribe", lambda _: "Battery: 80%\nCharge level only")
    c = tech()
    assert c.get("/api/ai/status").json()["vision"] is True
    r = c.post("/api/extract/ai", files={"file": ("s.png", png(), "image/png")}).json()
    assert r["measurement"] == "ambiguous"
    assert r["engine"] == "qwen3-vl:2b-instruct"


def test_ai_outage_degrades_gracefully(monkeypatch):
    import httpx

    monkeypatch.setenv("AI_BASE_URL", "http://ai.invalid/v1")
    monkeypatch.setenv("AI_VISION_MODEL", "m")

    def down(_):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(vision_ai, "transcribe", down)
    r = tech().post("/api/extract/ai", files={"file": ("s.png", png(), "image/png")}).json()
    assert r["status"] == "failed"


def _chat(role, monkeypatch, captured):
    from apps.api.app import assistant

    monkeypatch.setenv("AI_BASE_URL", "http://ai.invalid/v1")
    monkeypatch.setenv("AI_VISION_MODEL", "qwen3-vl:2b-instruct")

    def fake(messages, facts, help_snippets):
        captured.update(messages=messages, facts=facts, help=help_snippets)
        return "It is about 91%."

    monkeypatch.setattr(assistant, "reply", fake)
    c = TestClient(app)
    c.post("/api/session", json={"role": role})
    return c


def test_chat_is_grounded_in_the_vehicle_screen(monkeypatch):
    seen = {}
    c = _chat("manager", monkeypatch, seen)
    r = c.post(
        "/api/chat",
        json={"messages": [{"role": "user", "content": "How healthy is it?"}], "vehicle": "1", "help": ["Tip"]},
    ).json()
    assert r["status"] == "ok" and r["grounded"] and r["reply"] == "It is about 91%."
    assert "Bolt EV" in seen["facts"] and "Bayesian forecast" in seen["facts"]
    assert "appraisal range" in seen["facts"]
    assert "Transfer:" in seen["facts"]
    assert seen["help"] == ["Tip"]


def test_chat_never_shows_sales_the_internal_offer(monkeypatch):
    seen = {}
    c = _chat("sales", monkeypatch, seen)
    r = c.post("/api/chat", json={"messages": [{"role": "user", "content": "Price?"}], "vehicle": "1"}).json()
    assert r["status"] == "ok"
    assert "appraisal" not in seen["facts"] and "DEMO0000000000001" not in seen["facts"]


def test_chat_needs_a_session_and_reports_unconfigured(monkeypatch):
    monkeypatch.delenv("AI_BASE_URL", raising=False)
    c = TestClient(app)
    assert c.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code == 401
    c.post("/api/session", json={"role": "technician"})
    assert c.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]}).json() == {
        "status": "unavailable"
    }


def test_chat_outside_a_vehicle_uses_fleet_facts(monkeypatch):
    seen = {}
    c = _chat("technician", monkeypatch, seen)
    r = c.post("/api/chat", json={"messages": [{"role": "user", "content": "What should I test next?"}]}).json()
    assert r["status"] == "ok"
    assert "Batteries to measure next" in seen["facts"] and "t CO2e" in seen["facts"]


def test_chat_is_rate_limited_per_client(monkeypatch):
    from apps.api.app import main

    counts = {}

    def counter(key, window):  # a fresh counter, so other tests' calls don't count
        counts[key, window] = counts.get((key, window), 0) + 1
        return counts[key, window]

    monkeypatch.setattr(main, "CHAT_PER_MINUTE", 2)
    monkeypatch.setattr(main, "consume_public_request", counter)
    c = _chat("technician", monkeypatch, {})
    ask = lambda: c.post("/api/chat", json={"messages": [{"role": "user", "content": "Hi"}]})  # noqa: E731
    assert [ask().status_code for _ in range(3)] == [200, 200, 429]


def test_sessions_fail_closed_without_a_secret(monkeypatch):
    from apps.api.app import main

    c = TestClient(main.app)
    c.post("/api/session", json={"role": "manager"})
    assert c.get("/api/vehicles").status_code == 200
    monkeypatch.setattr(main, "_SESSION_SECRET", b"")
    assert c.get("/api/vehicles").status_code == 401


def test_record_cache_is_cleared_by_writes():
    from sqlalchemy.orm import Session

    from apps.api.app.store import all_records, engine, put

    with Session(engine) as s:
        before = len(all_records(s, "cache_probe"))
        put(s, "cache_probe", "p1", {"id": "p1"})
        assert len(all_records(s, "cache_probe")) == before + 1
        s.rollback()
