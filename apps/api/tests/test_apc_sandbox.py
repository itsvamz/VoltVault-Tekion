"""The APC sandbox (Turn 6.1) and its synthetic generator."""

import json

import pytest
from fastapi.testclient import TestClient

from apps.apc_sandbox import main as sbx
from scripts.sandbox import generate as gen


@pytest.fixture
def sandbox():
    sbx.state.reset(gen.generate(dealers=[("t1", "T1", "America/Chicago")]))
    yield TestClient(sbx.app)
    sbx.state.reset()


def token(c, secret="sandbox-secret"):
    return c.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": "voltvault-sandbox", "client_secret": secret})


def test_generator_output_is_committed_labelled_and_synthetic():
    assert gen.main(["--check"]) == 0
    data = json.loads(gen.SANDBOX_FILE.read_text())
    assert len(data["dealers"]) == 3 and data["synthetic"] is True
    for d in data["dealers"]:
        records = d["inventory"] + d["repair_orders"] + d["deals"] + d["events"]
        assert all(r["synthetic"] is True for r in records)
        fuels = {v["fuelType"] for v in d["inventory"]}
        assert "ELECTRIC" in fuels and fuels - {"ELECTRIC"}
        assert any(r["technicianNotes"] for r in d["repair_orders"])
        assert any(x.get("tradeIn") for x in d["deals"]) and any(x["dealType"] in ("RETAIL", "WHOLESALE") and not x.get("tradeIn") for x in d["deals"])
    notes = [json.loads(line) for line in gen.NOTES_FILE.read_text().splitlines()]
    assert len(notes) == 500 and all(n["synthetic"] for n in notes)


def test_token_and_paged_lists_with_cursor(sandbox):
    assert token(sandbox, "wrong").status_code == 401
    h = {"Authorization": "Bearer " + token(sandbox).json()["access_token"]}
    seen, cursor = [], None
    while True:
        r = sandbox.get("/apc/v1/dealers/t1/inventory", params={"limit": 7, **({"cursor": cursor} if cursor else {})}, headers=h).json()
        seen += r["items"]
        cursor = r["next_cursor"]
        if not cursor:
            break
    assert len(seen) == 20 and len({v["vehicleId"] for v in seen}) == 20
    since = sorted(v["modifiedTime"] for v in seen)[-3]
    assert len(sandbox.get("/apc/v1/dealers/t1/inventory", params={"modified_since": since}, headers=h).json()["items"]) == 3
    assert sandbox.get("/apc/v1/dealers/t1/inventory").status_code == 401


def test_rate_limit_returns_429_with_retry_after(sandbox):
    clock = [50.2]
    sbx.state.clock = lambda: clock[0]
    sbx.state.rate_limit = 2
    try:
        h = {"Authorization": "Bearer " + token(sandbox).json()["access_token"]}
        codes = [sandbox.get("/apc/v1/dealers/t1/deals", headers=h).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        r = sandbox.get("/apc/v1/dealers/t1/deals", headers=h)
        assert r.headers["Retry-After"] == "1"
        clock[0] += 1
        assert sandbox.get("/apc/v1/dealers/t1/deals", headers=h).status_code == 200
    finally:
        sbx.state.clock = __import__("time").monotonic


def test_write_back_is_idempotent_and_the_switch_stops_it(sandbox):
    h = {"Authorization": "Bearer " + token(sandbox).json()["access_token"], "Idempotency-Key": "k1"}
    body = {"schema": "voltvault.battery-appraisal.v1"}
    first = sandbox.post("/apc/v1/dealers/t1/appraisals", json=body, headers=h)
    again = sandbox.post("/apc/v1/dealers/t1/appraisals", json=body, headers=h)
    assert first.status_code == 201 and again.json() == {"appraisalId": first.json()["appraisalId"], "duplicate": True}
    assert len(sandbox.get("/sandbox/dealers/t1/appraisals").json()["items"]) == 1
    assert sandbox.post("/apc/v1/dealers/t1/appraisals", json=body, headers={"Authorization": h["Authorization"]}).status_code == 400
    sandbox.post("/sandbox/dealers/t1/enabled", json={"enabled": False})
    off = sandbox.post("/apc/v1/dealers/t1/appraisals", json=body, headers=dict(h, **{"Idempotency-Key": "k2"}))
    assert off.status_code == 403 and off.json()["detail"]["code"] == "dealer_disabled"


def test_webhooks_are_signed_retried_duplicated_and_reordered(sandbox):
    calls = []

    class Target:
        def post(self, url, content, headers, timeout):
            calls.append((url, json.loads(content)["eventId"], headers))
            return type("R", (), {"status_code": 500 if len(calls) == 1 else 200})()

    sbx.state.http, sbx.state.webhook_secret, sbx.state.sleep = Target(), "k", lambda s: None
    out = sandbox.post("/sandbox/dealers/t1/deliver", json={"limit": 30, "duplicate_rate": 0.5, "reorder": True}).json()
    assert out["log"][0]["attempts"] == [500, 200]  # retried after a failure
    ids = [c[1] for c in calls]
    events = [e["eventId"] for e in sbx.state.data["t1"]["events"][:30]]
    assert len(ids) > 31 and len(set(ids)) == 30  # duplicates sent
    assert [i for i in dict.fromkeys(ids)] != events  # order shuffled
    url, _, headers = calls[1]
    stamp = headers["X-APC-Timestamp"]
    assert url.endswith("/webhooks/t1")
    assert headers["X-APC-Signature"] == sbx.sign(json.dumps(sbx.state.data["t1"]["events"][[e for e in events].index(calls[1][1])], separators=(",", ":")).encode(), stamp)
    assert out["remaining"] == len(sbx.state.data["t1"]["events"]) - 30
