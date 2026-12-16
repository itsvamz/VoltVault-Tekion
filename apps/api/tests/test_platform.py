"""Tekion data platform (Turn 6): receiver, worker, clean tables, outbox, reconcile,
consent, isolation, kill switch, deletion, shadow mode, status and the end-to-end path.

Every dealer here is a test dealer with its own id, so tests never share platform rows.
Sandbox data is synthetic (scripts/sandbox/generate.py)."""

import json
import logging
import threading
import time
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from apps.api.app.main import _sign_session, app
from apps.api.app.platform import apc, archive, dealers, governance, outbox, pull, receiver, schema, status, worker
from apps.api.app.store import all_records, engine, get, now, serialize_write
from apps.apc_sandbox import main as sbx
from scripts.sandbox import generate as gen

SECRET = "test-webhook-secret"
CLIENT_ID, CLIENT_SECRET = "voltvault-sandbox", "sandbox-secret"


@pytest.fixture(autouse=True)
def webhook_secret(monkeypatch):
    monkeypatch.setenv("APC_WEBHOOK_SECRET", SECRET)
    for k in ("TEKION_APC_BASE_URL", "TEKION_APC_CLIENT_ID", "TEKION_APC_CLIENT_SECRET", "TEKION_APC_DEALER_ID", "ALERT_EMAIL", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(outbox, "CLIENT", None)


def staff(dealer, role="manager"):
    c = TestClient(app)
    c.cookies.set("bt_session", _sign_session({"dealer": dealer, "role": role, "expires_at": time.time() + 3600}))
    return c


def signed(event, key=SECRET, stamp=None):
    body = json.dumps(event).encode()
    stamp = stamp or int(time.time())
    return body, {apc.SIGNATURE_HEADER: receiver.sign(key, stamp, body), apc.TIMESTAMP_HEADER: str(stamp), "Content-Type": "application/json"}


def send(client, dealer, event, **kw):
    body, headers = signed(event, **kw)
    return client.post(f"/api/integrations/apc/webhooks/{dealer}", content=body, headers=headers)


def inventory(dealer, eid, vin="SBX9EV00000000001", modified="2026-11-01T10:00:00Z", fuel="ELECTRIC", **data):
    record = {
        "vehicleId": "veh-" + vin[-4:], "vin": vin, "stockNumber": "T" + vin[-4:], "year": 2021, "make": "Chevrolet",
        "model": "Bolt EV", "trim": "LT", "fuelType": fuel, "odometer": {"value": 40000, "unit": "MI"},
        "inServiceDate": "2021-03-01", "acv": 15000, "modifiedTime": modified, "synthetic": True,
    }
    record.update(data)
    return {"eventId": eid, "eventType": "inventory.updated", "dealerId": dealer, "occurredAt": modified, "data": record, "synthetic": True}


def clean(dealer, table, columns="*"):
    with schema.scoped(dealer, write=False) as c:
        return [dict(r._mapping) for r in c.execute(text(f"SELECT {columns} FROM {table} WHERE dealer_id=:d"), {"d": dealer})]


def raw(dealer):
    return clean(dealer, "raw_events")


@pytest.fixture
def sandbox(monkeypatch):
    """The APC sandbox app on synthetic data for two test dealers, wired to the API."""
    data = gen.generate(dealers=[("sbx-a", "Sandbox A", "America/Chicago"), ("sbx-b", "Sandbox B", "America/New_York")])
    sbx.state.reset(data)
    sbx.state.webhook_secret = SECRET
    sbx.state.webhook_url = "http://testserver/api/integrations/apc/webhooks/{dealer}"
    sbx.state.http = TestClient(app)
    sbx.state.sleep = lambda s: None
    sbx.state.rate_limit = 1000
    client = TestClient(sbx.app, base_url="http://sandbox")
    monkeypatch.setenv("TEKION_APC_BASE_URL", "http://sandbox")
    monkeypatch.setenv("TEKION_APC_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("TEKION_APC_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setattr(outbox, "CLIENT", client)
    yield client
    sbx.state.reset()


def forget(dealer):
    governance.delete_dealer(dealer, "test") if dealers.get(dealer) else None


# --- receiver --------------------------------------------------------------------------------


def test_signature_is_verified_and_failures_are_rejected_and_logged(caplog):
    dealers.connect("p-sig")
    api = TestClient(app)
    with caplog.at_level(logging.WARNING, logger="voltvault.platform.webhooks"):
        bad = send(api, "p-sig", inventory("p-sig", "e1"), key="wrong-secret")
    assert bad.status_code == 401 and bad.json()["detail"]["code"] == "signature"
    assert "bad signature" in caplog.text
    old = send(api, "p-sig", inventory("p-sig", "e2"), stamp=int(time.time()) - 3600)
    assert old.status_code == 401  # a replayed request outside the 5-minute window
    assert raw("p-sig") == [] and dealers.get("p-sig")["rejected_signatures"] == 2
    good = send(api, "p-sig", inventory("p-sig", "e3"))
    assert good.status_code == 200 and good.json()["status"] == "stored"
    assert len(raw("p-sig")) == 1


def test_receiver_needs_a_secret_and_a_connected_dealer(monkeypatch):
    api = TestClient(app)
    assert send(api, "p-nobody", inventory("p-nobody", "e1")).status_code == 404
    monkeypatch.delenv("APC_WEBHOOK_SECRET")
    assert send(api, "p-nobody", inventory("p-nobody", "e1")).status_code == 503


def test_receiver_acknowledges_in_under_a_second():
    dealers.connect("p-fast")
    api = TestClient(app)
    body, headers = signed(inventory("p-fast", "e1"))
    started = time.perf_counter()
    status_code, result = receiver.receive("p-fast", {k.lower(): v for k, v in headers.items()}, body)
    assert status_code == 200 and result["status"] == "stored"
    assert time.perf_counter() - started < 1.0
    assert send(api, "p-fast", inventory("p-fast", "e2", vin="SBX9EV00000000002")).status_code == 200


def test_event_id_is_stored_once():
    dealers.connect("p-idem")
    api = TestClient(app)
    first = send(api, "p-idem", inventory("p-idem", "dup-1"))
    again = send(api, "p-idem", inventory("p-idem", "dup-1"))
    assert first.json()["status"] == "stored" and again.json()["status"] == "duplicate"
    assert len(raw("p-idem")) == 1 and len(clean("p-idem", "vehicles")) == 1


def test_out_of_order_updates_apply_only_when_newer():
    dealers.connect("p-order")
    api = TestClient(app)
    send(api, "p-order", inventory("p-order", "new", modified="2026-11-03T10:00:00Z", odometer={"value": 41000, "unit": "MI"}, acv=14800))
    send(api, "p-order", inventory("p-order", "old", modified="2026-11-01T10:00:00Z", odometer={"value": 40000, "unit": "MI"}, acv=15000))
    [v] = clean("p-order", "vehicles")
    assert v["acv"] == 14800 and v["modified_at"].startswith("2026-11-03")
    outcomes = {r["event_id"]: json.loads(r["outcome"])["status"] for r in raw("p-order")}
    assert outcomes == {"new": "done", "old": "stale"}
    with Session(engine) as s:
        app_vehicle = [x for x in all_records(s, "vehicle", "p-order")][0]
    assert app_vehicle["base"] == 14800 and app_vehicle["provenance"] == "Tekion APC" and app_vehicle["synthetic"] is True


def test_non_ev_records_are_dropped_and_unmappable_ones_listed_with_a_reason():
    dealers.connect("p-map")
    api = TestClient(app)
    dropped = send(api, "p-map", inventory("p-map", "gas", vin="SBX9GS00000000001", fuel="GASOLINE"))
    assert dropped.json() == {"status": "dropped", "reason": "not an EV"}
    assert raw("p-map") == []  # never stored
    send(api, "p-map", inventory("p-map", "novin", vin=""))
    send(api, "p-map", inventory("p-map", "nofuel", vin="SBX9EV00000000009", fuel=None))
    send(api, "p-map", {"eventId": "weird", "eventType": "unknown.thing", "dealerId": "p-map", "data": {}})
    reasons = sorted(e["reason"] for e in status.dealer_status("p-map")["unmapped"])
    assert reasons == ["Fuel type is not given, so the record cannot be kept as EV-only data", "Missing VIN", "Unknown event type unknown.thing"]
    assert clean("p-map", "vehicles") == []


def test_skip_locked_claims_never_overlap():
    dealers.connect("p-claim")
    with schema.scoped("p-claim", write=False) as c:
        for i in range(40):
            receiver.ingest(c, "p-claim", "apc", f"c{i}", "inventory.updated", None, {"data": inventory("p-claim", "x", vin=f"SBX9EV{i:011d}")["data"]})
    results = {}

    def run(name):
        results[name] = worker.drain("p-claim", worker_id=name, batch=3)

    threads = [threading.Thread(target=run, args=(n,)) for n in ("w1", "w2", "w3")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(r["processed"] for r in results.values()) == 40
    rows = raw("p-claim")
    assert all(r["status"] == "done" and r["attempts"] == 1 for r in rows)
    assert len(clean("p-claim", "vehicles")) == 40


def test_a_dead_workers_claim_is_released():
    dealers.connect("p-stale-claim")
    with schema.scoped("p-stale-claim", write=False) as c:
        receiver.ingest(c, "p-stale-claim", "apc", "s1", "inventory.updated", None, {"data": inventory("p-stale-claim", "x")["data"]})
        c.execute(text("UPDATE raw_events SET status='processing', claimed_by='dead', claimed_at='2026-01-01T00:00:00+00:00' WHERE dealer_id='p-stale-claim'"))
    assert worker.drain("p-stale-claim")["processed"] == 1


# --- clean layer -----------------------------------------------------------------------------


def test_customer_data_never_reaches_the_clean_layer(sandbox):
    dealers.connect("sbx-a")
    try:
        sandbox.post("/sandbox/dealers/sbx-a/deliver", json={"duplicate_rate": 0, "reorder": False})
        customers = [x["customer"] for d in sbx.state.data.values() if d["id"] == "sbx-a" for k in ("repair_orders", "deals") for x in d[k]]
        assert customers
        stored = json.dumps([clean("sbx-a", t) for t in schema.CLEAN] + [raw("sbx-a")])
        with Session(engine) as s:
            stored += json.dumps([r for k in ("vehicle", "reading", "draft", "visit", "source") for r in all_records(s, k, "sbx-a")])
        for person in customers:
            for value in person.values():
                assert value not in stored
        assert apc.strip_pii({"Customer Name": "A", "Phone": "1", "vin": "X", "customer": {"email": "e"}}) == {"vin": "X"}
    finally:
        forget("sbx-a")


def test_csv_imports_take_the_platform_path_without_customer_columns():
    c = staff("p-csv")
    r = c.post("/api/integrations/tekion/inventory", json={"rows": [
        {"Stock": "C1", "VIN": "1G1FY6S05P4100777", "Year": "2023", "Make": "Chevrolet", "Model": "Bolt EV", "Odometer": "28000", "ACV": "22000",
         "Customer Name": "Pat Example", "Phone": "555-0100"},
        {"Stock": "C2", "VIN": "", "Year": "2023", "Make": "Chevrolet", "Model": "Bolt EV", "Odometer": "1", "ACV": "1"}]}).json()
    assert r["created"] == 1 and r["skipped"] == 1 and r["problems"][0]["reason"].startswith("Missing VIN")
    events = raw("p-csv")
    assert {e["source"] for e in events} == {"csv_export"} and len(events) == 2
    assert "Pat Example" not in json.dumps(events) and "555-0100" not in json.dumps(events)
    [v] = clean("p-csv", "vehicles")
    assert v["vin"] == "1G1FY6S05P4100777" and v["acv"] == 22000 and v["raw_event_id"] in {e["id"] for e in events}


def test_every_clean_row_carries_its_lineage(sandbox):
    dealers.connect("sbx-b")
    try:
        sandbox.post("/sandbox/dealers/sbx-b/deliver", json={"limit": 60, "duplicate_rate": 0})
        for table in ("vehicles", "service_visits", "deals", "odometer_events"):
            rows = clean("sbx-b", table)
            assert rows, table
            assert all(r["dealer_id"] == "sbx-b" and r["source"] == "apc" and r["received_at"] and r["raw_event_id"] and r["synthetic"] == 1 for r in rows)
    finally:
        forget("sbx-b")


# --- consent, isolation, deletion ------------------------------------------------------------


def test_consent_scopes_filter_training_reads():
    for d in ("p-cons-a", "p-cons-b"):
        dealers.connect(d)
        send(TestClient(app), d, inventory(d, "e1", vin="SBX9EV0000000000" + d[-1].upper().replace("A", "1").replace("B", "2")))
    pooled = lambda: {r["dealer_id"] for r in governance.training_rows("vehicles") if r["dealer_id"].startswith("p-cons")}  # noqa: E731
    assert pooled() == set()
    governance.grant("p-cons-a", "pooled_training", "2026-12-01")
    assert pooled() == {"p-cons-a"}
    assert governance.training_rows("vehicles", "own_use", dealer="p-cons-b") == []
    governance.grant("p-cons-b", "own_use", "2026-12-01")
    assert {r["dealer_id"] for r in governance.training_rows("vehicles", "own_use", dealer="p-cons-b")} == {"p-cons-b"}
    assert pooled() == {"p-cons-a"}  # own use never makes a dealer pooled
    governance.revoke("p-cons-a", "pooled_training")
    assert pooled() == set()
    with pytest.raises(ValueError):
        governance.training_rows("raw_events")


def test_dealer_isolation_on_every_read():
    for d, vin in (("p-iso-a", "SBX9EV00000000011"), ("p-iso-b", "SBX9EV00000000012")):
        dealers.connect(d)
        send(TestClient(app), d, inventory(d, "e1", vin=vin))
        send(TestClient(app), d, inventory(d, "bad", vin=""))
    a = staff("p-iso-a").get("/api/integrations/apc/status").json()
    assert a["dealer"] == "p-iso-a" and a["clean_rows"]["vehicles"] == 1 and a["unmapped_count"] == 1
    assert {r["dealer_id"] for r in clean("p-iso-a", "vehicles")} == {"p-iso-a"}
    # A dealer's manager cannot reach another dealer's platform data by any route.
    assert staff("p-iso-b").get("/api/integrations/apc/status").json()["dealer"] == "p-iso-b"
    assert staff("p-iso-a").post("/api/integrations/apc/delete-dealer-data", json={"confirm": "p-iso-b"}).status_code == 422


@pytest.mark.skipif(not schema.rls_enforced(), reason="Row-level security needs PostgreSQL (TEST_DATABASE_URL)")
def test_row_level_security_blocks_cross_dealer_reads_and_writes():
    for d, vin in (("p-rls-a", "SBX9EV00000000021"), ("p-rls-b", "SBX9EV00000000022")):
        dealers.connect(d)
        send(TestClient(app), d, inventory(d, "e1", vin=vin))
    with schema.scoped("p-rls-a", write=False) as c:
        # No dealer filter in the SQL: the policy alone hides dealer B.
        assert {r[0] for r in c.execute(text("SELECT dealer_id FROM vehicles"))} == {"p-rls-a"}
        assert {r[0] for r in c.execute(text("SELECT dealer_id FROM raw_events"))} == {"p-rls-a"}
    with pytest.raises(Exception):
        with schema.scoped("p-rls-a") as c:
            c.execute(text("INSERT INTO platform_errors (id, dealer_id, reason, created_at) VALUES ('x', 'p-rls-b', 'r', 't')"))


def test_deletion_removes_the_dealers_rows_and_marks_models_for_retraining():
    dealers.connect("p-del")
    dealers.connect("p-keep")
    api = TestClient(app)
    send(api, "p-del", inventory("p-del", "e1", vin="SBX9EV00000000031"))
    send(api, "p-keep", inventory("p-keep", "e1", vin="SBX9EV00000000032"))
    governance.grant("p-del", "pooled_training", "2026-12-01")
    with Session(engine) as s:
        assert any(v["vin"] == "SBX9EV00000000031" for v in all_records(s, "vehicle", "p-del"))
    receipt = staff("p-del").post("/api/integrations/apc/delete-dealer-data", json={"confirm": "p-del"}).json()
    assert receipt["counts"]["vehicles"] == 1 and receipt["counts"]["raw_events"] == 1 and receipt["counts"]["app_records_from_tekion"] >= 2
    for table in list(schema.TABLES):
        assert clean("p-del", table) == [], table
    assert dealers.get("p-del") is None
    with Session(engine) as s:
        assert not any(v.get("provenance", "").startswith("Tekion") for v in all_records(s, "vehicle", "p-del"))
    marks = {m["model"] for m in governance.retrain_marks() if m["dealer_id"] == "p-del"}
    assert marks == {"H", "L", "P", "calibration"}
    assert len(clean("p-keep", "vehicles")) == 1  # nobody else's data is touched


# --- write-back --------------------------------------------------------------------------------


def _outbox_record(dealer, vehicle_id="1"):
    with Session(engine) as s:
        serialize_write(s)
        v = get(s, "vehicle", vehicle_id, "demo")
        payload = {"schema": "voltvault.battery-appraisal.v1", "dealer": dealer, "created_at": now(), "appraisal": {"suggested_range": [1, 2]}}
        oid = "ob-" + dealer
        outbox.enqueue(s, dealer, oid, v, payload)
        s.commit()
    return oid


class FakeAPC:
    """An httpx transport standing in for APC: fails `failures` times, then accepts."""

    def __init__(self, failures=0, disabled=False):
        self.failures, self.disabled, self.keys, self.posts = failures, disabled, [], 0

    def __call__(self, request):
        if request.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "t"})
        self.posts += 1
        self.keys.append(request.headers.get("Idempotency-Key"))
        if self.disabled:
            return httpx.Response(403, json={"detail": {"code": "dealer_disabled"}})
        if self.failures:
            self.failures -= 1
            return httpx.Response(503)
        return httpx.Response(201, json={"appraisalId": "a1"})

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self), base_url="http://apc")


def _apc_env(monkeypatch):
    monkeypatch.setenv("TEKION_APC_BASE_URL", "http://apc")
    monkeypatch.setenv("TEKION_APC_CLIENT_ID", "id")
    monkeypatch.setenv("TEKION_APC_CLIENT_SECRET", "secret")


def test_outbox_retries_with_exponential_backoff_and_one_idempotency_key(monkeypatch):
    _apc_env(monkeypatch)
    dealers.connect("p-backoff")
    oid = _outbox_record("p-backoff")
    fake = FakeAPC(failures=2)
    first = outbox.deliver("p-backoff", oid, client=fake.client())
    assert first["state"] == "waiting" and first["attempts"] == 1 and first["reason"].startswith("APC request failed")
    wait = datetime.fromisoformat(first["next_attempt_at"]) - datetime.now(timezone.utc)
    assert 25 <= wait.total_seconds() <= 30
    assert outbox.deliver("p-backoff", oid, client=fake.client())["attempts"] == 1  # not due yet
    second = outbox.deliver("p-backoff", oid, client=fake.client(), force=True)
    wait = datetime.fromisoformat(second["next_attempt_at"]) - datetime.now(timezone.utc)
    assert second["attempts"] == 2 and 55 <= wait.total_seconds() <= 60
    third = outbox.deliver("p-backoff", oid, client=fake.client(), force=True)
    assert third["state"] == "sent" and third["delivered"] is True
    assert len(set(fake.keys)) == 1 and fake.keys[0] == f"voltvault:p-backoff:{oid}:v1"
    assert [outbox.backoff(n) for n in (1, 2, 3, 8, 20)] == [30, 60, 120, 3600, 3600]
    view = staff("p-backoff").get("/api/integrations/apc/status").json()
    assert view["outbox"]["sent"] == 1 and view["last_successful_sync"]


def test_waiting_to_sync_shows_and_failed_raises_an_alert(monkeypatch):
    _apc_env(monkeypatch)
    dealers.connect("p-wait")
    oid = _outbox_record("p-wait")
    fake = FakeAPC(failures=100)
    outbox.deliver("p-wait", oid, client=fake.client())
    st = status.dealer_status("p-wait")
    assert st["outbox"]["waiting"] == 1
    assert staff("p-wait").get("/api/integrations/apc/status").json()["outbox_items"][0]["state"] == "waiting"
    for _ in range(outbox.MAX_ATTEMPTS):
        outbox.deliver("p-wait", oid, client=fake.client(), force=True)
    st = status.dealer_status("p-wait")
    assert st["outbox"]["failed"] == 1 and "outbox_failed" in {a["kind"] for a in st["alerts"]}


# --- kill switch --------------------------------------------------------------------------------


def test_local_kill_switch_stops_reads_and_writes(monkeypatch):
    _apc_env(monkeypatch)
    dealers.connect("p-kill")
    api, m = TestClient(app), staff("p-kill")
    assert m.post("/api/integrations/apc/enabled", json={"enabled": False}).json()["enabled"] is False
    refused = send(api, "p-kill", inventory("p-kill", "e1"))
    assert refused.status_code == 403 and raw("p-kill") == []
    oid = _outbox_record("p-kill")
    fake = FakeAPC()
    r = outbox.deliver("p-kill", oid, client=fake.client())
    assert fake.posts == 0 and r["state"] == "waiting" and "disabled" in r["reason"]
    assert pull.pull("p-kill", client=fake.client())["skipped"]
    m.post("/api/integrations/apc/enabled", json={"enabled": True})
    assert outbox.deliver("p-kill", oid, client=fake.client(), force=True)["state"] == "sent"


def test_disabling_in_the_sandbox_stops_the_dealer_here(sandbox):
    dealers.connect("sbx-b")
    try:
        r = sandbox.post("/sandbox/dealers/sbx-b/enabled", json={"enabled": False}).json()
        assert r["webhook"]["attempts"] == [200]
        assert dealers.get("sbx-b")["enabled"] is False
        assert pull.pull("sbx-b", client=sandbox)["skipped"]
        # Turned back on here only: the sandbox still refuses, so the puller turns it off again.
        dealers.set_enabled("sbx-b", True)
        assert pull.pull("sbx-b", client=sandbox)["stopped"] == "dealer disabled VoltVault in APC"
        assert dealers.get("sbx-b")["enabled"] is False
    finally:
        forget("sbx-b")


# --- backfill and reconcile -----------------------------------------------------------------


def test_backfill_pages_with_cursors_and_honours_retry_after(sandbox):
    dealers.connect("sbx-a", timezone="America/Chicago")
    clock = [1000.0]
    waits = []
    sbx.state.clock = lambda: clock[0]
    sbx.state.rate_limit = 2

    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds

    try:
        stats = pull.pull("sbx-a", client=sandbox, sleep=sleep, page_size=10)
        assert waits and all(w >= 1 for w in waits) and stats["waits"] == waits
        dealer = next(d for d in sbx.state.data.values() if d["id"] == "sbx-a")
        evs = sum(apc.keeps(k, x) is not False for k, key in (("inventory", "inventory"), ("repair_order", "repair_orders"), ("deal", "deals")) for x in dealer[key])
        assert stats["stored"] == evs and stats["dropped_non_ev"] > 0
        cursors = dealers.get("sbx-a")["cursors"]
        assert set(cursors) == {"inventory", "repair_orders", "deals"}
        again = pull.pull("sbx-a", client=sandbox, sleep=sleep, page_size=10)
        assert again["stored"] == 0 and again["requests"] == 3  # only boundary records come back
    finally:
        sbx.state.clock = time.monotonic
        forget("sbx-a")


def test_reconcile_runs_off_peak_in_the_dealers_time_zone():
    d = {"enabled": True, "timezone": "America/Chicago", "last_reconcile_at": None}
    assert pull.due(d, datetime(2026, 12, 15, 8, 30, tzinfo=timezone.utc))  # 02:30 in Chicago
    assert not pull.due(d, datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc))  # 09:00
    assert not pull.due(dict(d, timezone="America/Los_Angeles"), datetime(2026, 12, 15, 8, 30, tzinfo=timezone.utc))  # 00:30
    recent = dict(d, last_reconcile_at=datetime(2026, 12, 14, 20, 0, tzinfo=timezone.utc).isoformat())
    assert not pull.due(recent, datetime(2026, 12, 15, 8, 30, tzinfo=timezone.utc))
    assert not pull.due(dict(d, enabled=False), datetime(2026, 12, 15, 8, 30, tzinfo=timezone.utc))


# --- end to end ---------------------------------------------------------------------------------


def test_end_to_end_webhook_to_clean_tables_to_agent_to_write_back(sandbox):
    dealers.connect("sbx-a", mode="sandbox")
    try:
        delivered = sandbox.post("/sandbox/dealers/sbx-a/deliver", json={"duplicate_rate": 0.2, "reorder": True}).json()
        assert delivered["sent"] > 0 and all(e["attempts"][-1] == 200 for e in delivered["log"])
        assert any(e.get("duplicate") for e in delivered["log"])
        assert all(r["status"] in ("done", "stale") for r in raw("sbx-a"))
        assert {v["fuel_type"] for v in clean("sbx-a", "vehicles")} == {"ELECTRIC"}
        readings = [r for r in clean("sbx-a", "battery_readings") if r["state"] == "confirmed"]
        assert readings
        m = staff("sbx-a")
        vid = "tk-" + readings[0]["vin"].lower()
        v = m.get(f"/api/vehicles/{vid}").json()
        assert v["provenance"] == "Tekion APC" and v["assessment"]["interval"]
        # The battery-inclusion question is the dealer's to answer before an offer.
        m.post(f"/api/vehicles/{vid}/valuation", json={"revision": v["revision"], "base": v["base"] if "base" in v else 15000, "included": "no", "source": "Tekion APC ACV", "effective_date": "2026-11-16"})
        run = m.post(f"/api/vehicles/{vid}/agent-appraisals").json()
        assert run["status"] == "awaiting_approval"
        assert sbx.state.appraisals["sbx-a"] == []  # nothing leaves before approval
        done = m.post(f"/api/agent-appraisals/{run['id']}/decision", json={"action": "accept", "reason": "Checked against the tool report"}).json()
        assert done["status"] == "sent" and done["result"]["state"] == "sent" and done["result"]["delivered"] is True
        [received] = sbx.state.appraisals["sbx-a"]
        assert received["payload"]["decision"]["accepted"] == run["offer"]["amount"]
        assert received["payload"]["vehicle"]["vin"] == readings[0]["vin"]
        assert received["idempotencyKey"].startswith("voltvault:sbx-a:agent-")
        assert [a["appraisal_id"] for a in clean("sbx-a", "appraisals")] == ["agent-" + run["id"]]
        # A repeated delivery of the same version is recognised by the sandbox.
        with Session(engine) as s:
            r = get(s, "tekion_outbox", "agent-" + run["id"], "sbx-a")
        from apps.api.app.adapters import tekion

        assert sandbox.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}).status_code == 200
        assert tekion.push(r["payload"], client=sandbox, idempotency_key=r["idempotency_key"], dealer="sbx-a")["delivered"]
        assert len(sbx.state.appraisals["sbx-a"]) == 1
    finally:
        forget("sbx-a")


def test_shadow_mode_posts_nothing_and_reports_the_comparison(sandbox):
    dealers.connect("sbx-b", mode="shadow")
    try:
        sandbox.post("/sandbox/dealers/sbx-b/deliver", json={"duplicate_rate": 0, "reorder": False})
        m = staff("sbx-b")
        view = m.post("/api/integrations/apc/process").json()
        assert view["mode"] == "shadow" and view["write_back"].startswith("Shadow")
        report = m.get("/api/integrations/apc/shadow-report").json()
        assert report["synthetic"] is True and report["label"] == "Synthetic sandbox data. Not model performance."
        assert report["summary"]["vehicles"] > 0 and report["summary"]["with_offer"] <= report["summary"]["vehicles"]
        assert any(r["sale"] for r in report["rows"]) and all(r["dealer_appraisal"] for r in report["rows"])
        download = m.get("/api/integrations/apc/shadow-report?download=1")
        assert "attachment" in download.headers["content-disposition"]
        # An approved appraisal is held, not posted.
        vid = next(r for r in report["rows"] if r["health_range"])["vin"]
        pushed = m.post(f"/api/vehicles/tk-{vid.lower()}/tekion/push").json()
        assert pushed["state"] == "shadow" and sbx.state.appraisals["sbx-b"] == []
    finally:
        forget("sbx-b")


# --- status, alerts, archive ----------------------------------------------------------------


def test_thresholds_raise_alerts_and_email_once(monkeypatch):
    dealers.connect("p-alert")
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, user, password):
            pass

        def send_message(self, msg):
            sent.append(msg["Subject"])

    monkeypatch.setattr(status.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("ALERT_EMAIL", "ops@example.com")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    with schema.scoped("p-alert", write=False) as c:
        receiver.ingest(c, "p-alert", "apc", "slow", "inventory.updated", None, {"data": {}})
        c.execute(text("UPDATE raw_events SET received_at='2026-01-01T00:00:00+00:00' WHERE dealer_id='p-alert'"))
    st = status.dealer_status("p-alert")
    assert {a["kind"] for a in st["alerts"]} == {"event_delay"} and st["event_delay_seconds"] > 300
    assert sent == [("smtp.example.com", 587), "VoltVault alert (p-alert): event delay"]
    status.dealer_status("p-alert")
    assert len(sent) == 2  # emailed once per alert, not per check
    worker.drain("p-alert")  # the event is processed (it goes to the error list)
    kinds = {a["kind"] for a in status.dealer_status("p-alert")["alerts"]}
    assert "event_delay" not in kinds and "unmapped" in kinds


def test_nightly_copy_of_raw_events_goes_to_the_object_store(tmp_path, monkeypatch):
    monkeypatch.setenv("OBJECT_STORE_URL", str(tmp_path))
    dealers.connect("p-arch")
    send(TestClient(app), "p-arch", inventory("p-arch", "e1"))
    day = raw("p-arch")[0]["received_at"][:10]
    location, count = archive.copy_day("p-arch", day)
    assert count == 1 and location == str(tmp_path / f"raw_events/dealer=p-arch/date={day}.jsonl")
    line = json.loads((tmp_path / f"raw_events/dealer=p-arch/date={day}.jsonl").read_text())
    assert line["event_id"] == "e1" and line["dealer_id"] == "p-arch"


def test_manager_only_and_mode_changes():
    tech = staff("p-roles", "technician")
    assert tech.get("/api/integrations/apc/status").status_code == 403
    m = staff("p-roles")
    assert m.get("/api/integrations/apc/status").json()["connected"] is False
    assert m.post("/api/integrations/apc/mode", json={"mode": "shadow"}).status_code == 409
    view = m.post("/api/integrations/apc/connect", json={"mode": "sandbox"}).json()
    assert view["connected"] and view["mode"] == "sandbox" and view["model_versions"]["H"]
    assert m.post("/api/integrations/apc/mode", json={"mode": "write_back"}).json()["mode"] == "write_back"
    assert m.post("/api/integrations/apc/mode", json={"mode": "live"}).status_code == 422
    assert m.post("/api/integrations/apc/consent", json={"scope": "pooled_training", "granted": True}).json()["consent"]["pooled_training"]["signed_date"]


def test_demo_reset_clears_the_demo_dealers_platform_rows():
    from apps.api.app.main import reseed_demo

    dealers.connect("demo")
    send(TestClient(app), "demo", inventory("demo", "e-demo", vin="SBX9EV00000000099"))
    assert raw("demo")
    reseed_demo()
    assert raw("demo") == [] and dealers.get("demo") is None
