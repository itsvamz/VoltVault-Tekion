"""While an AI model writes, no database transaction is open and other people can sign in.

Found in the stage rehearsal of 17 Dec 2026: with a local model set, the sample Tekion feed read
each technician's note inside the write lock, and sign-in answered 503."""

import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from apps.api.app import assistant
from apps.api.app.agent import explain
from apps.api.app.main import app
from apps.api.app.platform import ro_extract, sample_feed
from apps.api.app.store import engine

SLOW = 3.0  # seconds the fake model thinks on its first answer


def staff(role="manager"):
    c = TestClient(app)
    assert c.post("/api/session", json={"role": role}).status_code == 200
    return c


@pytest.fixture(autouse=True)
def model_on(monkeypatch):
    monkeypatch.setenv("AI_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("AI_CHAT_MODEL", "fake")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    sample_feed.clear()
    yield
    sample_feed.clear()


@pytest.fixture
def thinking():
    """A stand-in for a model call: notes the transactions open in this process, then is slow once."""
    live, at_call, entered = set(), [], threading.Event()
    began, ended = (lambda c: live.add(id(c))), (lambda c: live.discard(id(c)))
    event.listen(engine, "begin", began)
    for name in ("commit", "rollback"):
        event.listen(engine, name, ended)

    def think():
        at_call.append(len(live))
        if not entered.is_set():
            entered.set()
            time.sleep(SLOW)

    think.entered, think.at_call = entered, at_call
    yield think
    event.remove(engine, "begin", began)
    for name in ("commit", "rollback"):
        event.remove(engine, name, ended)


def sign_in_while(thinking, work):
    """Run `work` in a thread. Once the model is thinking, time a sign-in from someone else."""
    got = {}
    t = threading.Thread(target=lambda: got.update(result=work()))
    t.start()
    assert thinking.entered.wait(30), "the model was never asked"
    other = TestClient(app)
    started = time.monotonic()
    code = other.post("/api/session", json={"role": "sales"}).status_code
    took = time.monotonic() - started
    assert t.is_alive(), "the model finished before the sign-in, so this proves nothing"
    t.join(60)
    assert code == 200 and took < 1.0, f"sign-in took {took:.1f} s"
    return got["result"]


def test_sign_in_is_fast_while_a_model_reads_the_sample_feeds_notes(thinking, monkeypatch):
    def read(note, llm):
        thinking()
        return ro_extract.rules(note)

    monkeypatch.setattr(ro_extract, "llm_extract", read)
    c = staff()
    r = sign_in_while(thinking, lambda: c.post("/api/integrations/apc/sample-feed", json={}))
    assert r.status_code == 200 and r.json()["run"]["rejected"] == 0
    # Every note was read by the model, none inside a transaction.
    assert len(thinking.at_call) == 24 and max(thinking.at_call) == 0


def test_the_chat_holds_nothing_while_the_model_answers(thinking, monkeypatch):
    monkeypatch.setattr(assistant, "reply", lambda *a: thinking() or "An answer.")
    c = staff()
    r = sign_in_while(thinking, lambda: c.post("/api/chat", json={"messages": [{"role": "user", "content": "How healthy is it?"}], "vehicle": "sf-05"}))
    assert r.json()["status"] == "ok" and thinking.at_call == [0]


def test_the_appraisal_agent_holds_nothing_while_the_model_writes(thinking, monkeypatch):
    class Model:
        def invoke(self, prompt):
            thinking()
            raise TimeoutError  # the template takes over

    monkeypatch.setattr(explain, "chat_model", lambda: Model())
    c = staff()
    r = sign_in_while(thinking, lambda: c.post("/api/vehicles/sf-03/agent-appraisals"))
    assert r.status_code == 200 and r.json()["status"] == "awaiting_approval" and thinking.at_call == [0]


def test_a_note_read_inside_a_transaction_never_asks_the_model(monkeypatch):
    monkeypatch.setattr(ro_extract, "llm_extract", lambda *a: pytest.fail("asked the model"))
    assert ro_extract.by_rules("SOH 91% on GM MDI 2")["value"] == 91


def test_a_slow_model_cannot_stretch_the_run_past_its_time(monkeypatch):
    monkeypatch.setattr(sample_feed, "DRAIN_SECONDS", 0.5)
    monkeypatch.setattr(ro_extract, "llm_extract", lambda note, llm: time.sleep(0.2) or ro_extract.rules(note))
    c = staff()
    started = time.monotonic()
    first = c.post("/api/integrations/apc/sample-feed", json={}).json()["run"]
    assert time.monotonic() - started < 4 and first["waiting"] > 0 and first["rejected"] == 0
    # The rest waits as never tried, and sending again finishes it.
    with engine.connect() as db:
        assert {r[0] for r in db.execute(text("SELECT attempts FROM raw_events WHERE dealer_id=:d AND status='pending'"), {"d": sample_feed.DEALER})} == {0}
    monkeypatch.setattr(sample_feed, "DRAIN_SECONDS", 35)
    assert c.post("/api/integrations/apc/sample-feed", json={}).json()["run"]["waiting"] == 0
