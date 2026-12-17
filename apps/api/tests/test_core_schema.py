"""Schema `core` (FULL_PLAN step 7): nothing is lost, dealers stay apart, two write at once."""

import json
import os
import subprocess
import sys
import threading
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from apps.api.app import core_schema as core
from apps.api.app import predictions, store
from apps.api.app.store import engine

ROOT = os.path.join(os.path.dirname(__file__), "../../..")
postgres = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Schema core needs PostgreSQL (TEST_DATABASE_URL)")

CAR = {"id": "v1", "stock": "S1", "vin": "1G1FY6S00N4100001", "make": "Chevrolet", "model": "Bolt EV", "year": 2022, "miles": 20100.5, "in_service": "2022-03-01",
       "pack": "original", "base": 15000, "base_source": "Book", "base_effective_date": "2026-11-01", "included": "no", "revision": 1, "provenance": "Dealer entered", "market": None}
READING = {"id": "r1", "vehicle": "v1", "pack": "original", "date": "2026-10-01", "value": 91.25, "miles": 20000, "source": "Independent test", "method": "Measured usable energy",
           "measurement": "health", "basis": "usable capacity", "state": "confirmed", "provenance": "Dealer-entered observation", "created_at": "2026-10-01T10:00:00+00:00", "attachment": None}
OUTPUT = {"model": "H", "model_version": "health-model-v1", "dataset_version": None, "inputs": {"miles": 20000}, "estimate": 91.0, "low": 88.5, "high": 93.5, "coverage": 0.8, "extra": {"unit": "%"}}


@pytest.fixture
def db(monkeypatch):
    """A fresh database schema with `core` beside it, double writing on."""
    name = "core_test_" + uuid.uuid4().hex[:12]
    with engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    eng = create_engine(engine.url.update_query_dict({"options": "-csearch_path=" + name}))
    config = Config(os.path.join(ROOT, "alembic.ini"))
    with eng.begin() as c:
        config.attributes["connection"] = c
        command.upgrade(config, "head")
    monkeypatch.setenv("CORE_WRITES", "on")
    yield eng
    eng.dispose()
    with engine.begin() as c:
        c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        c.execute(text(f'DROP SCHEMA IF EXISTS "{name}_core" CASCADE'))


def save(eng, *items, dealer="a"):
    with Session(eng) as s:
        for kind, record in items:
            store.put(s, kind, record["id"], record, dealer)
        s.commit()


def query(eng, sql, dealer="a", **values):
    with eng.begin() as c, core.scoped(c, dealer) as t:
        return t.run(sql, **values).all()


def differences(eng, dealer="a"):
    with eng.begin() as c:
        return core.compare(c, dealer)["differences"]


# --- no database needed ---------------------------------------------------------------------


def test_a_value_its_column_cannot_hold_is_kept_exactly():
    columns, rest = core.split("decision", {"id": "d", "vehicle": "v", "base": 100.123, "accepted": 8300, "at": "not a time", "reason": "", "note": {"a": 1}})
    assert float(columns["base"]) == 100.12 and columns["decided_at"] is None
    assert rest == {"base": 100.123, "at": "not a time", "note": {"a": 1}}


def test_predictions_behind_an_offer_come_only_from_what_the_decision_stored():
    assert core.behind({"recommendation": {"interval": [1, 2]}}) == []
    models = {"versions": {"H": "h1", "L": "l1", "P": "p1"}, "ranges": {"health_80": [80, 85], "health_at_horizon_90": [70, 76], "offer": [9000, 9500]}, "as_of": "2026-11-16"}
    got = core.behind({"models": models, "recommendation": {"pricing": {"coverage": 0.9, "horizon_years": 3, "expected_at_horizon": 73}}})
    assert [(p["model"], p["model_version"], p["estimate"], p["low"], p["high"], p["coverage"]) for p in got] == [
        ("H", "h1", None, 80, 85, 0.8), ("L", "l1", 73, 70, 76, 0.9), ("P", "p1", None, 9000, 9500, 0.9)]


def test_saving_a_prediction_works_without_core_and_checks_its_shape(monkeypatch):
    monkeypatch.delenv("CORE_WRITES", raising=False)
    store.migrate()
    with Session(engine) as s:
        ids = predictions.record(s, "shape-test", "v1", [OUTPUT, dict(OUTPUT, model="L")])
        assert len(set(ids)) == 2
        saved = store.get(s, "prediction", ids[0], "shape-test")
        assert saved["vehicle"] == "v1" and saved["estimate"] == 91.0
        with pytest.raises(ValueError, match="exactly these fields"):
            predictions.record(s, "shape-test", "v1", [{"model": "H"}])
        s.rollback()


def test_double_writing_is_off_unless_asked_for(monkeypatch):
    monkeypatch.delenv("CORE_WRITES", raising=False)
    with Session(engine) as s:
        assert core.writing(s) is False


def test_a_vin_already_in_the_inventory_is_refused():
    from fastapi.testclient import TestClient

    from apps.api.app import main

    client = TestClient(main.app)
    client.post("/api/session", json={"role": "manager"})
    with Session(engine) as s:
        store.put(s, "vehicle", "vin-a", dict(CAR, id="vin-a", vin="1G1FY6S00N4100077"))
        store.put(s, "vehicle", "vin-b", dict(CAR, id="vin-b", vin="1G1FY6S00N4100078"))
        s.commit()
    body = {"revision": 1, "vin": "1G1FY6S00N4100077", "make": "Chevrolet", "model": "Bolt EV", "year": 2022, "reason": "Read from the windscreen"}
    try:
        r = client.post("/api/vehicles/vin-b/identity", json=body)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "duplicate_vin"
        assert client.post("/api/vehicles/vin-a/identity", json=body).status_code == 200  # its own VIN is fine
    finally:
        with Session(engine) as s:
            store.delete(s, "vehicle", "vin-a")
            store.delete(s, "vehicle", "vin-b")
            s.commit()


# --- PostgreSQL ------------------------------------------------------------------------------


@postgres
def test_records_go_to_columns_and_come_back_the_same(db):
    save(db, ("vehicle", CAR), ("reading", READING))
    assert differences(db) == []
    (row,) = query(db, "SELECT health, method, odometer_km, synthetic, superseded_by FROM {core}.battery_reading")
    assert tuple(row) == (91.25, "independent_test", pytest.approx(32186.88), False, None)
    assert [float(r[0]) for r in query(db, "SELECT amount FROM {core}.vehicle_valuation")] == [15000]
    assert query(db, "SELECT km FROM {core}.odometer_event")[0][0] == pytest.approx(32186.88)
    assert query(db, "SELECT extra FROM {core}.vehicle")[0][0]["miles"] == 20100.5


@postgres
def test_compare_finds_a_changed_column_and_a_missing_row(db):
    save(db, ("vehicle", CAR), ("reading", READING))
    query_free = "UPDATE {core}.battery_reading SET method='bms_estimate'"
    with db.begin() as c, core.scoped(c, "a") as t:
        t.run(query_free)
    assert differences(db) == [{"kind": "reading", "id": "r1", "fields": ["column method"]}]
    with db.begin() as c:
        core.delete(c, "reading", "r1", "a")
    assert differences(db) == [{"kind": "reading", "id": "r1", "fields": ["missing in core"]}]


@postgres
def test_the_starting_value_keeps_its_history(db):
    save(db, ("vehicle", CAR))
    save(db, ("vehicle", dict(CAR, revision=2)))  # the value did not change: no new row
    save(db, ("vehicle", dict(CAR, base=14000, base_effective_date="2026-11-10", revision=3)))
    rows = query(db, "SELECT amount, effective_at FROM {core}.vehicle_valuation ORDER BY seq")
    assert [(float(a), str(at.date())) for a, at in rows] == [(15000, "2026-11-01"), (14000, "2026-11-10")]
    with pytest.raises(DBAPIError, match="add-only"):
        query(db, "UPDATE {core}.vehicle_valuation SET amount=1")


@postgres
def test_a_new_pack_replaces_the_active_one(db):
    pack = {"id": "v1:replacement", "vehicle": "v1", "identifier": "replacement", "start_date": "2026-05-01", "start_odometer": None, "preceding_segment": "original", "replacement_evidence": "e1", "verification": "pending"}
    save(db, ("vehicle", CAR), ("reading", READING), ("pack", pack), ("vehicle", dict(CAR, pack="replacement", revision=2)))
    rows = query(db, "SELECT name, active, removed_on::text, is_original FROM {core}.battery_pack ORDER BY name")
    assert [tuple(r) for r in rows] == [("original", False, "2026-05-01", True), ("replacement", True, None, False)]
    assert differences(db) == []
    with pytest.raises(IntegrityError, match="one_active"):
        query(db, "UPDATE {core}.battery_pack SET active=true")


@postgres
def test_predictions_are_stored_and_never_changed(db):
    save(db, ("vehicle", CAR))
    with Session(db) as s:
        (id,) = predictions.record(s, "a", "v1", [OUTPUT])
        s.commit()
    assert query(db, "SELECT record_id, estimate, coverage FROM {core}.prediction")[0] == (id, 91.0, 0.8)
    assert differences(db) == []
    with pytest.raises(DBAPIError, match="add-only"):
        query(db, "UPDATE {core}.prediction SET estimate=99")


@postgres
def test_one_dealer_cannot_read_change_or_link_to_anothers_rows(db):
    save(db, ("vehicle", CAR), ("reading", READING), dealer="a")
    save(db, ("vehicle", dict(CAR, id="v2")), dealer="b")  # the same car may be at two dealers
    tables = ("vehicle", "vehicle_valuation", "battery_pack", "battery_reading", "odometer_event")
    for table in tables:
        assert {r[0] for r in query(db, f"SELECT dealer_id FROM {{core}}.{table}", dealer="b")} <= {"b"}
    assert query(db, "UPDATE {core}.vehicle SET stock='x' WHERE dealer_id='a' RETURNING id", dealer="b") == []
    other = core.key("a", "vehicle", "v1")
    with pytest.raises(DBAPIError, match="row-level security"):
        query(db, "INSERT INTO {core}.odometer_event (id, dealer_id, vehicle_id, read_at, km) VALUES (gen_random_uuid(), 'a', :v, now(), 1)", dealer="b", v=other)
    with pytest.raises(IntegrityError, match="foreign key"):
        query(db, "INSERT INTO {core}.odometer_event (id, dealer_id, vehicle_id, read_at, km) VALUES (gen_random_uuid(), 'b', :v, now(), 1)", dealer="b", v=other)


@postgres
def test_every_table_has_a_dealer_policy_that_binds_its_owner(db):
    with db.connect() as c:
        rows = c.execute(text("SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relkind='r' AND relnamespace=CAST(:s AS regnamespace)"), {"s": f'"{core.name(c)}"'}).all()
        links = c.execute(text("SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE contype='f' AND connamespace=CAST(:s AS regnamespace)"), {"s": f'"{core.name(c)}"'}).all()
    assert len(rows) == 10 and all(r[1] and r[2] for r in rows)
    assert links and all("(dealer_id" in d for _, d in links)


@postgres
def test_the_session_is_left_as_it_was_and_both_copies_roll_back_together(db):
    with Session(db) as s:
        store.put(s, "vehicle", "v1", CAR, "a")
        assert s.execute(text("SELECT current_setting('role'), current_setting('app.dealer', true)")).one() == ("none", "")
        with pytest.raises(IntegrityError):
            store.put(s, "reading", "r1", dict(READING, value=140), "a")
    with db.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM records")).scalar() == 0
    assert query(db, "SELECT 1 FROM {core}.vehicle") == []


@postgres
def test_copying_old_records_twice_gives_no_differences(db, monkeypatch):
    monkeypatch.setenv("CORE_WRITES", "off")
    save(db, ("vehicle", CAR), ("reading", READING), ("reading", dict(READING, id="bad", vehicle="gone")))
    for _ in range(2):
        with db.begin() as c:
            result = core.copy(c, "a")
        assert result["copied"] == {"dealer": 0, "vehicle": 1, "pack": 0, "reading": 1, "prediction": 0, "decision": 0}
        assert result["failed"] == [{"kind": "reading", "id": "bad", "reason": "LookupError"}]
    assert [(d["id"], d["fields"]) for d in differences(db)] == [("bad", ["missing in core"])]
    with Session(db) as s:
        store.delete(s, "reading", "bad", "a")
        store.delete(s, "reading", "r1", "a")
        s.commit()
    with db.begin() as c:
        core.copy(c, "a")
    assert differences(db) == [] and query(db, "SELECT 1 FROM {core}.battery_reading") == []


@postgres
def test_a_car_saved_before_double_writing_is_copied_when_it_is_needed(db, monkeypatch):
    monkeypatch.setenv("CORE_WRITES", "off")
    save(db, ("vehicle", CAR))
    monkeypatch.setenv("CORE_WRITES", "on")
    save(db, ("reading", READING))
    assert differences(db) == []


@postgres
def test_two_dealers_write_at_once_and_one_dealer_waits_its_turn(db):
    def try_lock(dealer):
        with db.connect() as c:
            try:
                store.serialize_write(c, "200ms", dealer)
                return True
            except DBAPIError:
                return False

    with Session(db) as s:
        store.serialize_write(s, dealer="a")
        store.put(s, "vehicle", "v1", CAR, "a")
        done = threading.Event()

        def other():
            with Session(db) as s2:
                store.serialize_write(s2, "2s", "b")
                store.put(s2, "vehicle", "v1", CAR, "b")
                s2.commit()
            done.set()

        thread = threading.Thread(target=other)
        thread.start()
        thread.join(10)
        assert done.is_set(), "dealer b waited for dealer a"
        assert not try_lock("a")
        assert not try_lock(None), "start-up and reset wait for every dealer"
        s.commit()
    with Session(db) as s:
        store.serialize_write(s)
        assert not try_lock("a")


WORKFLOW = """
import json, sys
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from apps.api.app import core_schema as core, main
from apps.api.app.platform import dealers, governance
from apps.api.app.store import all_records, engine
from scripts.platform import core_backfill

def same(stage):
    r = core_backfill.run(copy=False)["demo"]
    assert r["differences"] == [], (stage, r["differences"][:5])
    return r["checked"]

def ok(r, status=200):
    assert r.status_code == status, r.text
    return r.json()

out = {"seeded": same("seed")}
c = TestClient(main.app)
ok(c.post("/api/session", json={"role": "manager"}))
car = lambda id="sf-05": ok(c.get("/api/vehicles/" + id))
reading = dict(value=84, measurement="health", date="2026-11-10", odometer=48650, unit="mi", source="OEM dashboard", basis="usable capacity", pack="original",
               method="BMS capacity estimate", reference_basis="Original usable capacity")
draft = ok(c.post("/api/service-visits/sf-05/capture-drafts", json=reading))
first = ok(c.post(f"/api/capture-drafts/{draft['id']}/confirm"))["reading"]
same("confirm")
v = car()
fixed = ok(c.post(f"/api/readings/{first['id']}/supersede", json={"revision": v["revision"], "reason": "Typed the wrong value", "operation_id": "fix-00000001", "reading": dict(reading, value=85)}))
same("supersede")
v = car()
ok(c.post(f"/api/readings/{fixed['id']}/exclude", json={"revision": v["revision"], "reason": "Not trusted by the manager"}))
same("exclude")
v = car("sf-03")
ok(c.post("/api/vehicles/sf-03/valuation", json={"revision": v["revision"], "base": 14100.5, "included": "no", "source": "Auction guide", "effective_date": "2026-11-12"}))
v = car("sf-03")
decision = ok(c.post("/api/vehicles/sf-03/appraisals", json=dict(revision=v["revision"], base=v["base"], included=v["included"], operation_id="core-decision-1", policy_version=v["policy"]["version"])))
same("decide")
ok(c.post("/api/predict", json={"vehicle_id": "sf-03"}))
out["after"] = same("predict")
other = car("sf-04")
body = {"revision": other["revision"], "vin": "1G1FY6S00N4100001", "make": "Chevrolet", "model": "Bolt EV", "year": 2019, "reason": "Read from the windscreen"}
ok(c.post("/api/vehicles/sf-04/identity", json=body))
refused = c.post("/api/vehicles/sf-03/identity", json=dict(body, revision=car("sf-03")["revision"]))
assert refused.status_code == 409 and refused.json()["detail"]["code"] == "duplicate_vin"
same("identity")
with engine.begin() as conn, core.scoped(conn, "demo") as t:
    row = core.rows(t, "decision")["core-decision-1"]
    out["links"] = sorted(r[0] for r in t.run("SELECT p.model FROM {core}.appraisal_prediction l JOIN {core}.prediction p ON p.id=l.prediction_id"))
stored = core.rebuild("decision", row)
assert main.reproduce(stored) == main.reproduce(decision) == decision["recommendation"]
dealers.connect("demo", mode="sandbox")
dealers.set_enabled("demo", False)
with engine.begin() as conn, core.scoped(conn, "demo") as t:
    assert tuple(t.run("SELECT mode, enabled FROM {core}.dealer").one()) == ("sandbox", False)
governance.delete_dealer("demo", "manager")
out["deleted"] = same("delete tekion rows")
main.reseed_demo()
out["reset"] = same("reset")
print("RESULT " + json.dumps(out))
"""


@postgres
def test_the_whole_app_writes_both_copies_with_no_differences():
    """The real app, start-up to demo reset, in its own process with CORE_WRITES=on."""
    name = "core_app_" + uuid.uuid4().hex[:12]
    with engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    url = engine.url.update_query_dict({"options": "-csearch_path=" + name}).render_as_string(hide_password=False)
    env = dict(os.environ, DATABASE_URL=url, CORE_WRITES="on", DEMO_MODE="true", DATA_MODE="fixture", ASSESSMENT_DATE="2026-11-16")
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True)
        run = subprocess.run([sys.executable, "-c", WORKFLOW], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        assert run.returncode == 0, run.stderr[-3000:]
        out = json.loads(next(x for x in run.stdout.splitlines() if x.startswith("RESULT "))[7:])
    finally:
        with engine.begin() as c:
            c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
            c.execute(text(f'DROP SCHEMA IF EXISTS "{name}_core" CASCADE'))
    assert out["seeded"]["vehicle"] == store.DEMO_VEHICLES and out["reset"] == out["seeded"]
    assert out["after"]["reading"] == out["seeded"]["reading"] + 2
    assert out["after"]["prediction"] == 3 and out["after"]["decision"] == 1
    assert out["links"] == ["H", "L", "P"]
    assert out["deleted"]["vehicle"] == store.DEMO_VEHICLES - 1  # the one imported from Tekion
