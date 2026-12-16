"""Appraisal agent (Turn 5): graph paths, durable pause, number-match, roles and the outbox."""

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from sqlalchemy.orm import Session

from apps.api.app.agent import explain, graph
from apps.api.app.main import _sign_session, app
from apps.api.app.store import all_records, engine, get, put

ROOT = Path(__file__).resolve().parents[3]
# Runs use copies of demo vehicles under their own dealer, so fleet-wide demo counts in
# other test files are unaffected.
DEALER = "agent-test"
client = TestClient(app)


def session(role="manager"):
    return _sign_session({"dealer": DEALER, "role": role, "expires_at": time.time() + 3600})


def login(role="manager"):
    client.cookies.set("bt_session", session(role))


def clone(src, **changes):
    """A private copy of a seeded demo vehicle and its readings."""
    vid = "agent-" + uuid.uuid4().hex[:8]
    with Session(engine) as s:
        v = dict(get(s, "vehicle", src), id=vid, **changes)
        put(s, "vehicle", vid, v, DEALER)
        for r in all_records(s, "reading"):
            if r["vehicle"] == src:
                rid = vid + "-" + r["id"]
                put(s, "reading", rid, dict(r, id=rid, vehicle=vid), DEALER)
        s.commit()
    return vid


def outbox(vid):
    with Session(engine) as s:
        return [o for o in all_records(s, "tekion_outbox", DEALER) if o["vehicle"] == vid]


def decisions(vid):
    with Session(engine) as s:
        return [d for d in all_records(s, "decision", DEALER) if d["vehicle"] == vid]


def start(vid):
    r = client.post(f"/api/vehicles/{vid}/agent-appraisals")
    assert r.status_code == 200, r.text
    return r.json()


def decide(run, **body):
    return client.post(f"/api/agent-appraisals/{run}/decision", json=body)


def nodes(run):
    return [(s["node"], s["status"]) for s in run["steps"]]


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "AI_BASE_URL", "AI_CHAT_MODEL", "AI_VISION_MODEL", "LANGSMITH_TRACING"):
        monkeypatch.delenv(k, raising=False)
    login()


def test_happy_path_pauses_for_approval_then_writes_decision_and_outbox():
    vid = clone("sf-01")
    run = start(vid)
    assert run["status"] == "awaiting_approval"
    assert nodes(run) == [
        ("gather", "done"), ("read_screen", "done"), ("health", "done"), ("life", "done"),
        ("price", "done"), ("explain", "done"), ("approve", "waiting"),
    ]
    assert outbox(vid) == [] and decisions(vid) == []  # nothing leaves before approval
    p = run["price"]
    assert run["offer"] == {"amount": p["draft_offer"], "source": "model"}
    assert p["draft_offer"] == round(sum(p["interval"]) / 2)
    assert run["explanation"]["source"] == "template"
    assert explain.unmatched_numbers(run["explanation"]["text"], explain.facts_for(run)) == []
    # Tool calls are traced with their "How?" panel and the model versions.
    health = next(s for s in run["steps"] if s["node"] == "health")
    assert health["tool_calls"][0]["tool"] == "model_h" and health["tool_calls"][0]["how"] == "measured_health"
    assert health["model_versions"]["H"] == "health-model-v1" and health["model_versions"]["agent"] == "appraisal-agent-v2"

    done = decide(run["id"], action="accept", reason="").json()
    assert done["status"] == "sent" and done["steps"][-1]["node"] == "send"
    approve = [s for s in done["steps"] if s["node"] == "approve"]
    assert len(approve) == 1 and approve[0]["status"] == "done" and approve[0]["approver"] == "manager"
    [d] = decisions(vid)
    assert d["accepted"] == p["draft_offer"] and d["agent_run"] == run["id"]
    assert d["models"]["versions"]["agent"] == "appraisal-agent-v2"
    assert d["recommendation"]["interval"] == p["interval"]
    [o] = outbox(vid)
    assert o["channel"] == "outbox" and o["payload"]["decision"]["accepted"] == p["draft_offer"]
    assert o["payload"]["models"]["P"] == "forecast-pricing-v3"
    assert done["result"] == {"decision_id": d["id"], "outbox_id": o["id"], "delivered": False, "channel": "outbox", "state": "held"}


def test_no_confirmed_reading_ends_in_a_capture_task():
    vid = clone("2")  # seeded with no readings
    run = start(vid)
    assert run["status"] == "capture_requested"
    assert nodes(run) == [("gather", "done"), ("capture_requested", "done")]
    assert run["task"]["vehicle"] == vid and run["task"]["state"] == "open"
    assert any(t["vehicle"] == vid for t in client.get("/api/tasks").json()["items"])
    assert outbox(vid) == []
    # A confirmed reading closes the task.
    visit = client.post(f"/api/vehicles/{vid}/intake-visit").json()
    draft = client.post(f"/api/service-visits/{visit['id']}/capture-drafts", json={
        "value": 91, "measurement": "health", "date": "2026-11-10", "odometer": 30000, "unit": "mi",
        "source": "OEM diagnostic tool", "pack": "original",
    }).json()
    assert client.post(f"/api/capture-drafts/{draft['id']}/confirm").status_code == 200
    assert not any(t["vehicle"] == vid for t in client.get("/api/tasks").json()["items"])
    assert start(vid)["status"] == "awaiting_approval"


def test_out_of_domain_uses_the_prior_and_says_so():
    vid = clone("sf-12", miles=130000)  # about 209,000 km, past the 163,600 km training range
    run = start(vid)
    h = run["health"]
    assert h["inside_training_range"] is False
    assert "fleet prior" in h["domain_message"]
    assert h["domain_message"] in run["explanation"]["text"]


def test_reject_reruns_price_and_waits_again():
    vid = clone("sf-03")
    run = start(vid)
    assert decide(run["id"], action="reject", reason="short").status_code == 422
    again = decide(run["id"], action="reject", reason="Recheck after the policy review").json()
    assert again["status"] == "awaiting_approval"
    assert [n for n, _ in nodes(again)][-4:] == ["approve", "price", "explain", "approve"]
    assert again["offer"]["source"] == "model"
    assert again["history"][0]["action"] == "reject"
    assert outbox(vid) == [] and decisions(vid) == []


def test_edit_goes_back_through_price_and_the_edited_amount_is_sent():
    vid = clone("sf-08")
    run = start(vid)
    assert decide(run["id"], action="edit", reason="Matches the customer's written quote").status_code == 422
    edited = decide(run["id"], action="edit", amount=15500, reason="Matches the customer's written quote").json()
    assert edited["status"] == "awaiting_approval"
    assert edited["offer"] == {"amount": 15500, "source": "manager edit", "reason": "Matches the customer's written quote"}
    assert "$15,500" in edited["explanation"]["text"] and "manager's edit" in edited["explanation"]["text"]
    assert outbox(vid) == []
    sent = decide(run["id"], action="accept").json()
    assert sent["status"] == "sent"
    [d] = decisions(vid)
    assert d["accepted"] == 15500 and d["agent_history"][0]["reason"] == "Matches the customer's written quote"
    assert outbox(vid)[0]["payload"]["decision"]["accepted"] == 15500


def test_double_approval_is_idempotent():
    vid = clone("sf-09")
    run = start(vid)
    first = decide(run["id"], action="accept").json()
    second = decide(run["id"], action="accept")
    assert second.status_code == 200 and second.json()["result"] == first["result"]
    assert len(outbox(vid)) == 1 and len(decisions(vid)) == 1
    assert decide(run["id"], action="reject", reason="Too late to reject this one").status_code == 409


def test_new_evidence_after_the_draft_blocks_approval():
    vid = clone("sf-04")
    run = start(vid)
    with Session(engine) as s:
        v = get(s, "vehicle", vid, DEALER)
        put(s, "vehicle", vid, dict(v, revision=v["revision"] + 1), DEALER)
        s.commit()
    r = decide(run["id"], action="accept")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "stale"
    assert outbox(vid) == []


def test_unknown_battery_inclusion_stops_before_explain():
    vid = clone("sf-02", included="unknown")
    run = start(vid)
    assert run["status"] == "blocked" and nodes(run)[-1] == ("blocked", "done")
    assert run.get("offer") is None


def test_a_paused_run_resumes_after_a_restart():
    """Start a run, drop every connection, then decide from a brand-new process."""
    vid = clone("sf-02")
    run = start(vid)
    assert run["status"] == "awaiting_approval"
    engine.dispose()
    code = f"""
import json
from fastapi.testclient import TestClient
from apps.api.app.main import app
c = TestClient(app)
c.cookies.set("bt_session", "{session()}")
r = c.post("/api/agent-appraisals/{run['id']}/decision", json={{"action": "accept"}})
print(json.dumps({{"code": r.status_code, "status": r.json().get("status"), "steps": [s["node"] for s in r.json().get("steps", [])]}}))
"""
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=dict(os.environ), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["code"] == 200 and result["status"] == "sent"
    assert result["steps"][-2:] == ["approve", "send"] and result["steps"].count("gather") == 1
    assert len(outbox(vid)) == 1


def test_llm_draft_with_a_wrong_number_falls_back_to_the_template(monkeypatch):
    vid = clone("sf-01")
    monkeypatch.setattr(explain, "chat_model", lambda: FakeListChatModel(responses=["Health is 99% and the offer is $1,234,567."]))
    run = start(vid)
    e = run["explanation"]
    assert e["source"] == "template" and "1234567" in e["fallback_reason"].replace(",", "")
    assert e["rejected_draft"].startswith("Health is 99%")
    step = next(s for s in run["steps"] if s["node"] == "explain")
    assert step["outputs"]["explanation"]["fallback_reason"] == e["fallback_reason"]


def test_llm_draft_that_only_quotes_tool_numbers_is_used(monkeypatch):
    vid = clone("sf-01")
    run = start(vid)
    p = run["price"]
    lo, hi = p["interval"]
    text = f"The suggested offer is ${lo:,} to ${hi:,}, a {p['range_level']}% range. A manager approves it."
    monkeypatch.setattr(explain, "chat_model", lambda: FakeListChatModel(responses=[text]))
    rerun = decide(run["id"], action="reject", reason="Rerun with the drafting model").json()
    assert rerun["explanation"] == {"text": text, "source": "llm", "model": "FakeListChatModel", "fallback_reason": None}


def test_llm_failure_falls_back_to_the_template(monkeypatch):
    class Broken:
        def invoke(self, _):
            raise TimeoutError

    monkeypatch.setattr(explain, "chat_model", lambda: Broken())
    run = start(clone("sf-01"))
    assert run["explanation"]["source"] == "template" and "TimeoutError" in run["explanation"]["fallback_reason"]


def test_number_match_check():
    facts = {"price": {"interval": [8802, 9026], "adjustment": [-998, -774]}, "health": {"interval": [69, 75], "x": 1.24}}
    assert explain.unmatched_numbers("Offer $8,802 to $9,026, adjustment -$998, health 69% to 75%.", facts) == []
    assert explain.unmatched_numbers("Health 1.2 and 1 point.", facts) == []  # rounded forms of 1.24
    assert explain.unmatched_numbers("Offer $8,900.", facts) == [8900.0]
    assert explain.unmatched_numbers("Lost 6 points.", facts) == [6.0]  # a difference the LLM computed


def test_model_choice_comes_from_the_environment(monkeypatch):
    assert explain.chat_model() is None and explain.model_label() is None
    monkeypatch.setenv("AI_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("AI_CHAT_MODEL", "qwen3:4b")
    assert type(explain.chat_model()).__name__ == "ChatOpenAI"
    assert explain.model_label() == "openai-compatible:qwen3:4b"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    assert type(explain.chat_model()).__name__ == "ChatAnthropic"
    assert explain.model_label() == "anthropic:claude-haiku-5-5"


def test_roles_match_the_appraisal_desk():
    vid = clone("sf-01")
    run = start(vid)
    for role in ("sales", "technician"):
        login(role)
        assert client.post(f"/api/vehicles/{vid}/agent-appraisals").status_code == 403
        assert client.get(f"/api/agent-appraisals/{run['id']}").status_code == 403
        assert client.get("/api/agent-appraisals").status_code == 403
        assert decide(run["id"], action="accept").status_code == 403
    assert client.get("/api/tasks").status_code == 200  # technicians see capture tasks
    login("sales")
    assert client.get("/api/tasks").status_code == 403
    login()
    assert outbox(vid) == []


def test_drafts_waiting_for_approval_are_listed_and_runs_are_dealer_scoped():
    vid = clone("sf-01")
    run = start(vid)
    waiting = client.get("/api/agent-appraisals?status=awaiting_approval").json()["items"]
    assert any(r["id"] == run["id"] and r["offer"]["amount"] == run["offer"]["amount"] for r in waiting)
    assert graph.view("demo", run["id"]) is None
    client.post("/api/session", json={"role": "manager"})  # the demo dealer's manager
    assert client.get(f"/api/agent-appraisals/{run['id']}").status_code == 404
    client.cookies.clear()  # the server set its own session cookie; drop it so later tests sign in afresh
    login()
    assert client.get("/api/agent-appraisals/not-a-run").status_code == 404


def test_checkpointer_uses_the_app_database():
    from sqlalchemy.engine import make_url

    from apps.api.app.agent import checkpoint

    url = make_url("postgresql+psycopg://u:secret@db.example/app?sslmode=require&options=-csearch_path%3Dt1")
    assert checkpoint.postgres_conninfo(url) == "postgresql://u:secret@db.example/app?options=-csearch_path%3Dt1&sslmode=require"
    from apps.api.app.store import engine

    expected = "PostgresSaver" if engine.dialect.name == "postgresql" else "SqliteSaver"
    with checkpoint.saver() as cp:  # the same database as the app tables
        assert type(cp).__name__ == expected


def test_a_slow_or_missing_local_model_falls_back_within_the_timeout(monkeypatch):
    """A local OpenAI-compatible model (for example Ollama) that is down or never answers:
    the template is used, and the whole wait stays within AI_TIMEOUT_SECONDS."""
    import http.server
    import socket
    import threading

    class Silent(http.server.BaseHTTPRequestHandler):
        hits = 0

        def do_POST(self):
            Silent.hits += 1
            time.sleep(5)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Silent)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    closed_port = closed.getsockname()[1]
    closed.close()
    monkeypatch.setenv("AI_CHAT_MODEL", "qwen3-vl:2b-instruct")
    monkeypatch.setenv("AI_TIMEOUT_SECONDS", "1")
    try:
        for base, error in ((f"http://127.0.0.1:{server.server_address[1]}/v1", "Timeout"), (f"http://127.0.0.1:{closed_port}/v1", "Connection")):
            monkeypatch.setenv("AI_BASE_URL", base)
            t = time.monotonic()
            out = explain.draft({"gathered": {"vehicle": {"year": 2021, "make": "Chevrolet", "model": "Bolt EV", "miles": 47600}}})
            assert time.monotonic() - t < 1.9  # one timeout, no retries
            assert out["source"] == "template" and error in out["fallback_reason"]
            assert out["model"] == "openai-compatible:qwen3-vl:2b-instruct"
        assert Silent.hits == 1
    finally:
        server.shutdown()


# A real draft from qwen3-vl:2b-instruct (Ollama, temperature 0) on EV-2508, 15 Dec 2026:
# every number matched the tool outputs, but it said Model P priced the car.
QWEN_EV_2508 = (
    "The vehicle is a 2021 Chevrolet Bolt EV Premier with 47,600 miles and original pack. It is within the model's "
    "training range, so the fleet prior is used. Remaining life comes from the forecast because Model L is not shipped "
    'yet. The price comes from Model P since the "applied" is "model_p". The offer is $16,624, based on the forecast '
    "pricing rule. The manager approves the offer."
)


def test_a_draft_with_matching_numbers_but_false_claims_falls_back(monkeypatch):
    vid = clone("sf-08")
    offer = start(vid)["offer"]["amount"]
    draft = QWEN_EV_2508.replace("16,624", f"{offer:,}")  # the offer under today's price rule
    monkeypatch.setattr(explain, "chat_model", lambda: FakeListChatModel(responses=[draft]))
    run = start(clone("sf-08"))
    e = run["explanation"]
    # The numbers all matched: the claim check runs only after the number check passes.
    assert e["fallback_reason"].startswith("LLM draft contradicted the tool outputs: ")
    assert e["source"] == "template" and e["rejected_draft"] == draft
    assert "Model P set the price, but the pricing rule did" in e["fallback_reason"]
    assert "internal field names" in e["fallback_reason"] and "fleet prior" in e["fallback_reason"]
    assert "dealer pricing rule because Model P is not shipped yet" in e["text"]


def test_claim_check_follows_the_tool_outputs():
    rule = {"price": {"applied": "rule"}, "health": {"inside_training_range": True}}
    learned = {"price": {"applied": "model_p"}, "health": {"inside_training_range": False}}
    assert explain.contradictions("The price comes from the dealer pricing rule because Model P is not shipped yet.", rule) == []
    assert explain.contradictions("The price comes from Model P, learned from measured trade-ins.", learned) == []
    assert explain.contradictions("Outside the training range, so the fleet prior is used.", learned) == []
    assert explain.contradictions("The price comes from Model P.", rule) == ["it says Model P set the price, but the pricing rule did"]
    assert explain.contradictions("The price comes from the dealer pricing rule because Model P is not shipped yet.", learned)
    assert explain.contradictions("Health uses the fleet prior.", rule)
    assert explain.contradictions('Here "applied" is rule.', rule) == ["it quotes internal field names"]


def test_reasoning_is_stripped_before_both_checks(monkeypatch):
    assert explain.strip_reasoning("<think>Offer 999,999?</think>\nA manager approves it.") == "A manager approves it."
    assert explain.strip_reasoning("<THINK>a</THINK>Yes<think>cut off mid-thought") == "Yes"
    assert explain.strip_reasoning("<think>still thinking when the token limit hit") == ""
    vid = clone("sf-01")
    run = start(vid)
    lo, hi = run["price"]["interval"]
    answer = f"The suggested offer is ${lo:,} to ${hi:,}, a {run['price']['range_level']}% range. A manager approves it."
    monkeypatch.setattr(explain, "chat_model", lambda: FakeListChatModel(responses=[f"<think>Maybe $1,234,567 or $5?</think>{answer}"]))
    e = decide(run["id"], action="reject", reason="Rerun with a reasoning model").json()["explanation"]
    assert e["source"] == "llm" and e["text"] == answer  # the numbers inside <think> are never checked or shown
    monkeypatch.setattr(explain, "chat_model", lambda: FakeListChatModel(responses=["<think>ran out of tokens"]))
    e = decide(run["id"], action="reject", reason="Rerun again").json()["explanation"]
    assert e["source"] == "template" and e["fallback_reason"] == "LLM draft was empty"
