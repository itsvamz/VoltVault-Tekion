"""Schema `core`, part 2 (FULL_PLAN step 9): visits, deals, reports, photos, consent and logs,
and reading from `core`. Every car, deal and photo here is synthetic."""

import json
import os
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from apps.api.app import core_schema as core
from apps.api.app import store
from apps.api.app.platform import apc, schema, worker
from apps.api.app.store import engine
from apps.api.tests.test_core_schema import CAR, READING, ROOT, differences, postgres, query, save
from apps.api.tests.test_core_schema import db as core_db  # noqa: F401  (a fixture)
from scripts.platform import manual_migrations

VIN = CAR["vin"]
VISIT = {"id": "v1", "vehicle": "v1", "ro": "RO-1", "state": "Inspection open"}
PHOTO = {"id": "a" * 64, "created_at": "2026-10-01T10:00:00+00:00"}
REPORT = {"id": "rep1", "vehicle": "v1", "token": "tok", "status": "draft", "integrity": "x", "vehicle_revision": 1,
          "payload": {"vin": "•" * 11 + VIN[-6:], "miles": 20100.0, "expires_on": "2026-12-31", "readings": [{"value": 91.25}]}}
AUDIT = {"id": "au1", "entity": "v1", "action": "Saved", "actor": "manager", "at": "2026-10-01T10:00:00+00:00"}
ACCESS = {"id": "ac1", "path": "/api/vehicles/v1", "resource": "vehicles", "entity": "v1", "role": "sales", "action": "read", "at": "2026-10-01T10:00:00+00:00"}
DEAL = {"deal_id": "D1", "vin": VIN, "date": "2026-10-05", "deal_type": "retail", "trade_vin": None, "trade_acv": None, "sale_price": 21000.5, "modified_at": "2026-10-05T10:00:00+00:00"}


@pytest.fixture
def db(core_db):  # noqa: F811
    """With the rights on the platform's tables that the app's start-up gives."""
    with core_db.begin() as c:
        name = c.execute(text("SELECT current_schema()")).scalar()
        c.execute(text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{name}" TO {schema.ROLE}'))
    return core_db


# --- no database needed ---------------------------------------------------------------------


def test_reads_stay_on_records_unless_asked_for(monkeypatch):
    monkeypatch.delenv("CORE_READS", raising=False)
    with Session(engine) as s:
        assert not any(core.reading(s, k) for k in core.KINDS)
        monkeypatch.setenv("CORE_READS", "all")
        monkeypatch.delenv("CORE_WRITES", raising=False)
        # Reading a copy that is not being written would show old data, so it is refused.
        assert not any(core.reading(s, k) for k in core.KINDS)


@pytest.mark.parametrize("trade, fuel", [({"fuelType": "gasoline"}, "GASOLINE"), ({"vehicle": {"fuelType": "BEV"}}, "BEV"), ({}, None)])
def test_a_deal_keeps_the_trade_ins_fuel_type(trade, fuel):
    deal = {"dealId": "D", "modifiedTime": "2026-10-05T10:00:00Z", "dealType": "RETAIL", "contractDate": "2026-10-05", "vin": VIN, "tradeIn": trade}
    assert apc.map_deal(deal)["rows"]["deals"][0]["trade_fuel_type"] == fuel


def test_one_cars_records_come_from_rows_already_loaded(monkeypatch):
    monkeypatch.delenv("CORE_WRITES", raising=False)
    store.migrate()
    with Session(engine) as s:
        store.put(s, "reading", "fv-1", dict(READING, id="fv-1", vehicle="fv"), "fv-dealer")
        store.put(s, "reading", "fv-2", dict(READING, id="fv-2", vehicle="other"), "fv-dealer")
        assert [r["id"] for r in store.for_vehicle(s, "reading", "fv", "fv-dealer")] == ["fv-1"]
        store.put(s, "reading", "fv-3", dict(READING, id="fv-3", vehicle="fv"), "fv-dealer")
        assert len(store.for_vehicle(s, "reading", "fv", "fv-dealer")) == 2  # a write clears the cache
        s.rollback()


# --- PostgreSQL ------------------------------------------------------------------------------


def clean(eng, table, row, dealer="a"):
    with eng.begin() as c:
        schema.scope(c, dealer)
        return worker.upsert(c, table, dealer, row, {"source": "apc", "received_at": "2026-10-06T00:00:00+00:00", "raw_event_id": "e1", "synthetic": 1})


def everything(eng, dealer="a"):
    save(eng, ("vehicle", CAR), ("visit", VISIT), ("attachment", PHOTO), ("reading", dict(READING, visit="v1", attachment=PHOTO["id"])), ("report", REPORT),
         ("audit", AUDIT), ("access_log", ACCESS), dealer=dealer)
    clean(eng, "deals", DEAL, dealer)
    clean(eng, "service_visits", {"ro_id": "RO-9", "vin": VIN, "date": "2026-10-02", "op_codes": ["EV01"], "odometer_km": 32000.5, "modified_at": "2026-10-02T10:00:00+00:00"}, dealer)
    with eng.begin() as c:
        c.execute(text("INSERT INTO data_consent (dealer_id, scope, signed_date, source, received_at, synthetic) VALUES (:d, 'own_use', '2026-10-01', 't', 't', 0) ON CONFLICT DO NOTHING"), {"d": dealer})
        core.mirror(c, "data_consent", "own_use", dealer)


@postgres
def test_every_new_type_is_stored_linked_and_rebuilt_the_same(db):
    everything(db)
    assert differences(db) == []
    (r,) = query(db, "SELECT v.ro_number, a.sha256 FROM {core}.battery_reading r JOIN {core}.service_visit v ON v.id=r.visit_id JOIN {core}.attachment a ON a.id=r.attachment_id")
    assert tuple(r) == ("RO-1", PHOTO["id"])
    (d,) = query(db, "SELECT d.kind, d.sale_price::float, d.closed_on::text, d.currency, v.record_id FROM {core}.deal d JOIN {core}.vehicle v ON v.id=d.sold_vehicle_id")
    assert tuple(d) == ("retail", 21000.5, "2026-10-05", "USD", "v1")
    (ro,) = query(db, "SELECT closed_on::text, op_codes, vehicle_id IS NOT NULL FROM {core}.service_visit WHERE ro_number='RO-9'")
    assert tuple(ro) == ("2026-10-02", ["EV01"], True)
    assert query(db, "SELECT expires_at::text FROM {core}.report")[0][0] == "2026-12-31"


@postgres
def test_reads_switch_to_core_and_back_one_type_at_a_time(db, monkeypatch):
    monkeypatch.delenv("CORE_READS", raising=False)
    everything(db)
    with db.begin() as c, core.scoped(c, "a") as t:  # make the two copies tell us which is read
        t.run("UPDATE {core}.vehicle SET stock='FROM CORE'")
        t.run("UPDATE {core}.battery_reading SET tool='FROM CORE'")

    def read():
        with Session(db) as s:
            return store.get(s, "vehicle", "v1", "a")["stock"], store.all_records(s, "reading", "a")[0].get("tool"), store.for_vehicle(s, "reading", "v1", "a")[0].get("tool")

    assert read() == ("S1", None, None)
    monkeypatch.setenv("CORE_READS", "vehicle")
    assert read() == ("FROM CORE", None, None)
    monkeypatch.setenv("CORE_READS", "vehicle, reading")
    assert read() == ("FROM CORE",) * 3
    monkeypatch.delenv("CORE_READS")
    assert read() == ("S1", None, None)
    monkeypatch.setenv("CORE_READS", "all")
    monkeypatch.setenv("CORE_WRITES", "off")
    assert read() == ("S1", None, None)


@postgres
def test_a_write_is_seen_by_the_next_read_from_core(db, monkeypatch):
    monkeypatch.setenv("CORE_READS", "all")
    save(db, ("vehicle", CAR), ("reading", READING))
    with Session(db) as s:
        assert len(store.for_vehicle(s, "reading", "v1", "a")) == 1
        store.put(s, "reading", "r2", dict(READING, id="r2"), "a")
        assert [r["id"] for r in store.for_vehicle(s, "reading", "v1", "a")] == ["r1", "r2"]
        assert store.get(s, "reading", "missing", "a") is None
        store.delete(s, "reading", "r2", "a")
        assert [r["id"] for r in store.all_records(s, "reading", "a")] == ["r1"]


@postgres
def test_one_cars_readings_are_found_by_index(db):
    cars = [dict(CAR, id=f"v{i}", vin=f"1G1FY6S00N41{i:05d}") for i in range(1, 21)]
    save(db, *(("vehicle", v) for v in cars), *(("reading", dict(READING, id=f"{v['id']}-{n}", vehicle=v["id"])) for v in cars for n in range(20)))
    with db.begin() as c:
        c.execute(text(f'ANALYZE "{core.name(c)}".battery_reading'))
    with db.begin() as c, core.scoped(c, "a") as t:
        plan = "\n".join(r[0] for r in t.run("EXPLAIN SELECT * FROM {core}.battery_reading x WHERE x.dealer_id=:dealer_id AND x.vehicle_id=:v", v=core.key("a", "vehicle", "v1")))
    assert "battery_reading_vehicle" in plan


@postgres
def test_a_report_snapshot_never_changes_and_holds_no_full_vin(db):
    everything(db)
    save(db, ("report", dict(REPORT, status="published")))
    assert query(db, "SELECT status FROM {core}.report")[0][0] == "published" and differences(db) == []
    with pytest.raises(DBAPIError, match="never changes"):
        save(db, ("report", dict(REPORT, payload=dict(REPORT["payload"], miles=1))))
    with pytest.raises(IntegrityError, match="check"):
        save(db, ("report", dict(REPORT, id="rep2", token="t2", payload=dict(REPORT["payload"], vin=VIN))))


@postgres
def test_times_stay_the_same_when_a_photo_is_sent_twice_or_has_none(db):
    save(db, ("attachment", PHOTO), ("attachment", dict(PHOTO, created_at="2026-10-02T10:00:00+00:00")), ("attachment", {"id": "b" * 64}))
    assert differences(db) == []
    save(db, ("attachment", {"id": "b" * 64, "created_at": "2026-10-03T10:00:00+00:00"}))
    assert differences(db) == []


@postgres
def test_logs_are_add_only(db):
    everything(db)
    for table in ("audit_log", "access_log"):
        with pytest.raises(DBAPIError, match="add-only"):
            query(db, f"UPDATE {{core}}.{table} SET action='x'")


@postgres
def test_one_dealer_cannot_see_or_link_to_anothers_new_rows(db):
    everything(db)
    save(db, ("vehicle", dict(CAR, id="v2", vin="1G1FY6S00N4100002")), dealer="b")
    tables = ("service_visit", "deal", "report", "attachment", "consent", "audit_log", "access_log")
    for table in tables:
        assert query(db, f"SELECT 1 FROM {{core}}.{table}", dealer="b") == []
        assert query(db, f"SELECT 1 FROM {{core}}.{table}") != []
    with pytest.raises(IntegrityError, match="foreign key"):
        query(db, "INSERT INTO {core}.report (id, dealer_id, vehicle_id, token, snapshot, integrity, status) VALUES (gen_random_uuid(), 'b', :v, 't', '{}', 'x', 'draft')", dealer="b", v=core.key("a", "vehicle", "v1"))


@postgres
def test_a_repair_order_number_belongs_to_one_row_and_none_is_lost(db):
    save(db, ("vehicle", CAR), ("vehicle", dict(CAR, id="v2", vin="1G1FY6S00N4100002")), ("visit", VISIT), ("visit", dict(VISIT, id="v2", vehicle="v2")))
    save(db, ("visit", {"id": "x", "vehicle": "v1", "ro": "Not given", "state": "open"}), ("visit", {"id": "y", "vehicle": "v2", "ro": "Not given", "state": "open"}))
    assert sorted(query(db, "SELECT record_id, ro_number FROM {core}.service_visit"), key=str) == [("v1", "RO-1"), ("v2", None), ("x", None), ("y", None)]
    assert differences(db) == []


@postgres
def test_deals_and_repair_orders_can_arrive_before_the_car(db):
    clean(db, "deals", dict(DEAL, vin="OTHERVIN000000001", trade_vin=VIN, trade_acv=9000, trade_fuel_type="ELECTRIC"))
    clean(db, "service_visits", {"ro_id": "RO-9", "vin": VIN, "date": "2026-10-02", "modified_at": "2026-10-02T10:00:00+00:00"})
    assert differences(db) == []
    save(db, ("vehicle", CAR))
    assert differences(db) == []
    assert query(db, "SELECT sold_vehicle_id IS NULL, traded_vehicle_id IS NOT NULL, trade_fuel_type FROM {core}.deal") == [(True, True, "ELECTRIC")]


@postgres
def test_the_buyer_link_table_has_no_row_level_security(db):
    with db.connect() as c:
        assert c.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass('public_tokens')")).scalar() is False


@postgres
def test_raw_events_work_before_and_after_the_manual_change(db, monkeypatch):
    from apps.api.app.platform import archive, receiver

    monkeypatch.setattr(schema, "engine", db)
    when = "2026-10-05T10:00:00.5+00:00"

    def types():
        with db.connect() as c:
            return {r[0]: r[1] for r in c.execute(text("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='raw_events'"))}

    def store_and_claim(id, at=when):
        with db.begin() as c:
            assert receiver.ingest(c, "a", "apc", id, "x", at, {"data": {"b": 1, "a": "é"}, "synthetic": True})
            assert receiver.ingest(c, "a", "apc", id, "x", at, {}) is None  # still stored once
        (ev,) = worker.claim("a", "w1")
        assert schema.as_json(ev["payload"])["data"] == {"b": 1, "a": "é"} and isinstance(ev["received_at"], str)
        with db.begin() as c:
            worker.finish(c, "a", ev, {"status": "done"})

    before = types()
    store_and_claim("1")
    assert manual_migrations.run("raw-events", eng=db) == "1 events, 0 that do not convert"
    assert types() == before
    with db.begin() as c:
        c.execute(text("CREATE VIEW a_dbt_view AS SELECT payload FROM raw_events"))
    with pytest.raises(SystemExit, match="a_dbt_view.*Nothing changed"):
        manual_migrations.run("raw-events", True, db)
    with db.begin() as c:
        c.execute(text("DROP VIEW a_dbt_view"))
    assert types() == before
    manual_migrations.run("raw-events", True, db)
    assert (types()["payload"], types()["outcome"], types()["received_at"]) == ("jsonb", "jsonb", "timestamp with time zone")
    store_and_claim("2")
    store_and_claim("3", at="not a time")
    monkeypatch.setattr(archive, "_write", lambda key, body: body)
    with db.connect() as c:
        day = str(c.execute(text("SELECT max(received_at AT TIME ZONE 'UTC')::date FROM raw_events")).scalar())
    body, n = archive.copy_day("a", day)
    assert n == 3 and json.loads(body.splitlines()[1])["payload"]["synthetic"] is True
    manual_migrations.run("raw-events-undo", True, db)
    assert types() == before
    with db.connect() as c:
        assert c.execute(text("SELECT occurred_at FROM raw_events WHERE event_id='1'")).scalar() == "2026-10-05T10:00:00.500000+00:00"
    store_and_claim("4")


SCREENS = """
import io, json, os, re, sys
from datetime import date
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session
from apps.api.app import core_schema as core, main
from apps.api.app.platform import dealers, governance
from apps.api.app.store import all_records, engine
from scripts.platform import core_backfill
from scripts.scale.dbt_parity import load_sandbox

c = TestClient(main.app)
def role(r): assert c.post("/api/session", json={"role": r}).status_code == 200
def ok(r): assert r.status_code == 200, r.text; return r.json()
role("manager")
photo = io.BytesIO(); Image.new("RGB", (40, 30), (10, 90, 60)).save(photo, "PNG")
image = ok(c.post("/api/uploads", files={"file": ("a.png", photo.getvalue(), "image/png")}))["id"]
test = dict(value=84, measurement="health", date="2026-11-10", odometer=48650, unit="mi", source="Independent test", basis="usable capacity", pack="original",
            method="Measured usable energy", reference_basis="Original usable capacity", attachment=image)
d = ok(c.post("/api/service-visits/sf-05/capture-drafts", json=test)); ok(c.post(f"/api/capture-drafts/{d['id']}/confirm"))
v = ok(c.get("/api/vehicles/sf-03"))
ok(c.post("/api/vehicles/sf-03/appraisals", json=dict(revision=v["revision"], base=v["base"], included=v["included"], operation_id="screens-1", policy_version=v["policy"]["version"])))
r = ok(c.post("/api/vehicles/sf-05/reports")); ok(c.post(f"/api/reports/{r['id']}/publish"))
load_sandbox(("demo",))
dealers.update("demo", mode="shadow"); ok(c.post("/api/integrations/apc/process"))
governance.grant("demo", "pooled_training", "2026-12-01")
assert core_backfill.run(copy=False)["demo"]["differences"] == []

with Session(engine) as s:
    ids = {"vehicles": [x["id"] for x in all_records(s, "vehicle")], "tokens": [x["token"] for x in all_records(s, "report") if x["status"] == "published"], "visits": [x["id"] for x in all_records(s, "visit")]}
FILL = {"/api/vehicles/{id}": ids["vehicles"], "/api/attachments/{id}": [image], "/api/service-visits/{id}": ids["visits"], "/api/agent-appraisals/{run}": [], "/api/vehicles/{id}/external/{provider}": []}
paths = []
def routes(rs):
    for x in rs:
        if "GET" in (getattr(x, "methods", None) or ()) and x.path.startswith("/api/"):
            yield x.path
for path in sorted(set(routes(main.app.routes))):
    if "{token}" in path: paths += [path.replace("{token}", t) for t in ids["tokens"]]
    elif "{" in path: paths += [re.sub(r"{\\w+}", i, path) for i in FILL[path]]
    else: paths.append(path)
assert len(paths) > 60, len(paths)

def plain(x):
    # Lists that records returns in no set order compare as sets.
    if isinstance(x, dict): return {k: sorted((json.dumps(plain(i), sort_keys=True) for i in v)) if k in ("activity", "decisions", "packs", "events", "readings", "items") and isinstance(v, list) else plain(v) for k, v in x.items()}
    return [plain(i) for i in x] if isinstance(x, list) else x

def screens():
    out = {}
    for who in ("manager", "technician", "sales", None):
        if who: role(who)
        else: c.cookies.clear()
        for p in paths:
            r = c.get(p)
            kind = r.headers.get("content-type", "")
            body = plain(r.json()) if "json" in kind else len(r.content) if "pdf" in kind else r.content.hex()
            if p == "/api/reports" and isinstance(body, list): body = sorted(body, key=lambda x: x["id"])
            for k in ("expires_at", "event_delay_seconds", "generated_at"):  # the clock
                isinstance(body, dict) and body.pop(k, None)
            out[f"{who} {p}"] = [r.status_code, body]
    training = {t: sorted(json.dumps(x, sort_keys=True, default=str) for x in governance.training_rows(t)) for t in ("deals", "service_visits", "vehicles", "battery_readings")}
    assert training["deals"] and training["service_visits"]
    out["training rows"] = [0, training]
    return out

main.consume_public_request = lambda *a: 0  # the crawl opens more public pages than a visitor may
used = []
real = core.rows
core.rows = lambda t, kind, *a, **k: (used.append(kind), real(t, kind, *a, **k))[1]
os.environ.pop("CORE_READS", None); old = screens(); assert not used
os.environ["CORE_READS"] = "all"; new = screens(); seen = sorted(set(used))
os.environ.pop("CORE_READS"); n = len(used); back = screens(); assert len(used) == n
wrong = [k for k in old if old[k] != new[k]] + ["back: " + k for k in old if old[k] != back[k]]
def first(a, b, at=""):
    if type(a) is type(b) and isinstance(a, dict) and a.keys() == b.keys(): return next((f for k in a if (f := first(a[k], b[k], at + "." + k))), None)
    if type(a) is type(b) and isinstance(a, list) and len(a) == len(b): return next((f for i, (x, y) in enumerate(zip(a, b)) if (f := first(x, y, f"{at}[{i}]"))), None)
    return None if a == b else f"{at}: {str(a)[:600]} || {str(b)[:600]}"
for k in wrong[:6]: print("DIFF", k, first(old[k.removeprefix("back: ")], (back if k.startswith("back") else new)[k.removeprefix("back: ")]), file=sys.stderr)
print("RESULT " + json.dumps({"compared": len(old), "ok": sum(v[0] == 200 for v in old.values()), "wrong": wrong[:20], "kinds": seen}))
"""


@postgres
def test_every_screen_is_the_same_from_core_and_from_records():
    """Every GET the app answers, for each role and signed out: from `records`, from `core`,
    then from `records` again."""
    name = "core_screens_" + uuid.uuid4().hex[:12]
    with engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    url = engine.url.update_query_dict({"options": "-csearch_path=" + name}).render_as_string(hide_password=False)
    env = dict(os.environ, DATABASE_URL=url, CORE_WRITES="on", DEMO_MODE="true", DATA_MODE="fixture", ASSESSMENT_DATE="2026-11-16")
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True)
        run = subprocess.run([sys.executable, "-c", SCREENS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
        assert run.returncode == 0, "\n".join(x for x in run.stderr.splitlines() if not x.startswith("{"))[-4000:]
        out = json.loads(next(x for x in run.stdout.splitlines() if x.startswith("RESULT "))[7:])
    finally:
        with engine.begin() as c:
            c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
            c.execute(text(f'DROP SCHEMA IF EXISTS "{name}_core" CASCADE'))
    assert out["wrong"] == [], "\n".join(x for x in run.stderr.splitlines() if not x.startswith("{"))[-4000:]
    assert out["ok"] > 150
    assert {"vehicle", "reading", "visit", "report", "attachment", "audit", "decision", "pack", "deal", "consent", "repair_order"} <= set(out["kinds"])


@postgres
def test_a_missing_core_schema_is_reported_once_and_writes_go_on(monkeypatch, caplog):
    """Found by three cold starts with CORE_WRITES on before the migration: one log line for
    every write filled the output pipe and the start-up stopped."""
    from sqlalchemy import create_engine

    name = "core_missing_" + uuid.uuid4().hex[:12]
    eng = create_engine(engine.url.update_query_dict({"options": "-csearch_path=" + name}))
    with engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    monkeypatch.setenv("CORE_WRITES", "on")
    monkeypatch.setenv("CORE_READS", "all")
    monkeypatch.setattr(core, "_said", set())
    try:
        with eng.begin() as c:
            c.execute(text("CREATE TABLE records (kind text, id text, dealer text, payload text, PRIMARY KEY (kind, id, dealer))"))
        with Session(eng) as s:
            for n in range(20):
                store.put(s, "reading", f"r{n}", dict(READING, id=f"r{n}"), "a")
            s.commit()
            assert len(store.all_records(s, "reading", "a")) == 20
    finally:
        eng.dispose()
        with engine.begin() as c:
            c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
    assert sum("core schema is missing" in r.message for r in caplog.records) == 1
