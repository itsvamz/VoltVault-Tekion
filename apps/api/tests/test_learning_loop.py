"""The learning loop (FULL_PLAN step 8). Every car, test and deal here is synthetic."""

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from apps.api.app import circularity, main, predictions, store
from apps.api.app.ml import drift, service_tests
from apps.api.app.platform import dealers, governance, worker
from apps.api.app.store import engine
from scripts.ml import pipeline
from scripts.ml.sources import tekion
from scripts.platform import learning

VIN = "SBX1EV00000000877"
CAR = {"id": "loop-1", "stock": "LOOP-1", "vin": VIN, "make": "Chevrolet", "model": "Bolt EV", "year": 2021, "miles": 30000, "in_service": "2021-03-01", "pack": "original", "base": 16000,
       "base_source": "Test", "included": "no", "revision": 1, "provenance": "Dealer entered", "synthetic": True, "scenario": "Synthetic test car"}
TEST = dict(value=88, measurement="health", date="2026-11-16", odometer=30010, unit="mi", source="Independent test", basis="usable capacity", pack="original",
            method="Measured usable energy", reference_basis="Original usable capacity")


@pytest.fixture
def client(monkeypatch):
    """The demo dealer with one more car. Everything the test adds is removed afterwards."""
    monkeypatch.setenv("LEARNING_LOOP", "on")
    c = TestClient(main.app)
    c.post("/api/session", json={"role": "manager"})
    with Session(engine) as s:
        before = set(s.execute(text("SELECT kind, id FROM records WHERE dealer='demo'")).all())
        store.put(s, "vehicle", CAR["id"], CAR)
        store.put(s, "visit", CAR["id"], {"id": CAR["id"], "vehicle": CAR["id"], "ro": "Not given", "state": "Inspection open"})
        s.commit()
    yield c
    with Session(engine) as s:
        for kind, id in set(s.execute(text("SELECT kind, id FROM records WHERE dealer='demo'")).all()) - before:
            store.delete(s, kind, id)
        s.commit()
    if dealers.get("demo"):
        governance.delete_dealer("demo", "test")


def kept(kind, vehicle=CAR["id"]):
    with Session(engine) as s:
        return [r for r in store.all_records(s, kind) if r["vehicle"] == vehicle]


def confirm(c, **changes):
    r = c.post(f"/api/service-visits/{CAR['id']}/capture-drafts", json=dict(TEST, **changes))
    assert r.status_code == 200, r.text
    r = c.post(f"/api/capture-drafts/{r.json()['id']}/confirm")
    assert r.status_code == 200, r.text
    return r.json()["reading"]


def test_nothing_is_saved_or_changed_while_the_setting_is_off(client, monkeypatch):
    monkeypatch.delenv("LEARNING_LOOP")
    client.get("/api/vehicles/loop-1")
    assert client.post("/api/predict", json={"vehicle_id": "loop-1"}).json()["saved"] is False
    confirm(client)
    assert kept("prediction") == kept("prediction_outcome") == []
    dealers.connect("demo")
    governance.grant("demo", "pooled_training", "2026-12-01")
    assert [r for r in governance.training_rows("battery_readings", dealer="demo") if r["vin"] == VIN] == []


def test_a_prediction_is_saved_once_for_each_state_of_the_evidence(client):
    for _ in range(3):
        assert client.get("/api/vehicles/loop-1").status_code == 200
    first = kept("prediction")
    assert sorted(p["model"] for p in first) == ["H", "L", "P"]
    assert {(p["as_of"], p["pack"], p["revision"]) for p in first} == {("2026-11-16", "original", 1)}
    confirm(client)
    assert len(kept("prediction")) == 6


def test_one_synthetic_car_goes_from_prediction_to_outcome_to_a_training_row(client, monkeypatch):
    """The check in FULL_PLAN step 8, up to the row Vamika's pipeline loads."""
    monkeypatch.setenv("DATABASE_URL", "set by conftest")
    client.get("/api/vehicles/loop-1")
    (health,) = [p for p in kept("prediction") if p["model"] == "H"]
    assert health["inputs"]["readings_used"] == 0
    reading = confirm(client)
    (outcome,) = kept("prediction_outcome")
    assert (outcome["prediction"], outcome["actual"], outcome["method"], outcome["observed_at"]) == (health["id"], 88, "independent_test", "2026-11-16")
    assert outcome["evidence"] == {"reading": reading["id"]} and outcome["synthetic"] is True

    dealers.connect("demo", timezone="America/Chicago")
    assert governance.training_rows("battery_readings", dealer="demo") == []  # no consent yet
    governance.grant("demo", "pooled_training", "2026-12-01")
    parts, _, counts = tekion.collect(include_synthetic=True)
    rows = [r for r in parts["health_test"][1] if r["measured_health"] == 88]
    assert len(rows) == 1 and rows[0]["measured_method"] == "independent_test" and rows[0]["synthetic"] is True
    assert rows[0]["age_years"] == pytest.approx(5.712, abs=0.01) and rows[0]["odometer_km"] == pytest.approx(30010 * 1.609344, abs=0.1)
    assert rows[0]["pack_band"] == "60-79 kWh"  # a dataset needs the pack size
    assert pipeline.validate("health_test", rows)[1] == []
    assert VIN not in json.dumps(rows, default=str) and "16000" not in json.dumps(rows, default=str)
    # The real pipeline run leaves it out, because it is synthetic.
    assert [r for r in tekion.collect()[0]["health_test"][1] if r["measured_health"] == 88] == []
    governance.revoke("demo", "pooled_training")
    assert governance.training_rows("battery_readings", dealer="demo") == []


def test_a_bms_value_is_never_an_outcome_or_a_training_row(client):
    client.get("/api/vehicles/loop-1")
    confirm(client, source="OEM dashboard", method="BMS capacity estimate")
    assert kept("prediction_outcome") == []
    dealers.connect("demo")
    governance.grant("demo", "pooled_training", "2026-12-01")
    assert [r for r in governance.training_rows("battery_readings", dealer="demo") if r["vin"] == VIN] == []


def test_staff_rows_have_the_clean_table_columns_and_no_price(client):
    confirm(client)
    dealers.connect("demo")
    governance.grant("demo", "pooled_training", "2026-12-01")
    for table in ("battery_readings", "vehicles", "odometer_events"):
        (row,) = [r for r in governance.training_rows(table, dealer="demo") if r["vin"] == VIN]
        with engine.connect() as c:
            assert set(row) == worker._columns(c, table)
        assert row["source"] == "voltvault_app" and row["synthetic"] == 1 and row.get("acv") is None
    tests = [r for r in service_tests.load() if r["vin"] == VIN]
    assert [(r["value"], r["year"], r["us"]) for r in tests] == [(88.0, 2021, True)]


def test_a_test_already_known_to_the_model_is_not_its_outcome(client):
    confirm(client)
    client.get("/api/vehicles/loop-1")
    latest = [p for p in kept("prediction") if p["revision"] == 2]
    assert len(latest) == 3 and kept("prediction_outcome") == []


def prediction(model, **kw):
    return dict({"id": "p-" + model, "vehicle": "v", "model": model, "as_of": "2026-11-16", "predicted_at": "2026-11-16T10:00:00+00:00", "pack": "original", "estimate": 4.0}, **kw)


def test_a_pack_size_is_passed_on_only_when_it_is_certain(client):
    with Session(engine) as s:
        store.put(s, "vehicle", CAR["id"], dict(CAR, make="Hyundai", model="Ioniq 5"))  # 58 or 77.4 kWh
        s.commit()
    confirm(client)
    dealers.connect("demo")
    governance.grant("demo", "pooled_training", "2026-12-01")
    (row,) = [r for r in governance.training_rows("vehicles", dealer="demo") if r["vin"] == VIN]
    assert row["pack_kwh"] is None


def a_test(date, value, **kw):
    return dict({"id": date, "date": date, "value": value, "pack": "original", "source": "Independent test", "method": "Measured usable energy", "created_at": date + "T12:00:00+00:00"}, **kw)


def test_which_test_checks_which_prediction():
    tests = [a_test("2026-10-01", 90), a_test("2026-12-01", 85), a_test("2028-11-15", 79), a_test("2029-11-15", 75)]
    check = lambda p, t=tests: [(m, a, d) for m, a, d, _ in predictions._checks(p, t, [])]  # noqa: E731
    assert check(prediction("H")) == [("independent_test", 85, "2026-12-01")]  # the first later one
    assert check(prediction("L")) == [("independent_test", 2.0, "2028-11-15")]  # the first at or below 80%
    assert check(prediction("L", estimate=0)) == []
    assert check(prediction("H"), [a_test("2026-12-01", 85, pack="replacement")]) == []
    assert check(prediction("H", predicted_at="2027-01-01T00:00:00+00:00"), tests[:2]) == []  # already on file


def test_a_price_is_checked_by_the_cars_own_later_deals():
    deal = dict(received_at="2026-12-05T00:00:00+00:00", trade_vin=None, trade_acv=None, vin=None, sale_price=None, deal_type="retail", synthetic=1)
    deals = [dict(deal, deal_id="1", date="2026-12-01", trade_vin=VIN, trade_acv=15000.0, vin="OTHER", sale_price=40000.0),
             dict(deal, deal_id="2", date="2026-12-20", vin=VIN, sale_price=17000.0, deal_type="wholesale"), dict(deal, deal_id="0", date="2026-01-01", vin=VIN, sale_price=1.0)]
    got = predictions._checks(prediction("P"), [], predictions._prices(deals, VIN))
    assert [(m, a, d) for m, a, d, _ in got] == [("trade_in_value", 15000.0, "2026-12-01"), ("wholesale_sale", 17000.0, "2026-12-20")]


def test_the_daily_pass_saves_matches_and_can_run_twice(client, monkeypatch):
    first = learning.run("demo")["demo"]
    assert first["predictions_saved"] >= 3 and first["outcomes_added"] == 0
    monkeypatch.setattr(governance, "dealer_rows", lambda table, dealer: [
        dict(deal_id="D1", date="2026-11-20", deal_type="trade_in", vin=None, trade_vin=VIN, trade_acv=15000.0, sale_price=None, received_at="2099-01-01", synthetic=1)])
    assert learning.run("demo")["demo"] == {"cars": first["cars"], "predictions_saved": 0, "outcomes_added": 1}
    assert learning.run("demo")["demo"]["outcomes_added"] == 0
    (outcome,) = kept("prediction_outcome")
    assert (outcome["model"], outcome["method"], outcome["actual"], outcome["synthetic"]) == ("P", "trade_in_value", 15000.0, True)


def item(id, value, change):
    return {"id": id, "status": "measure", "confident": False, "route": "keep", "value_of_reading": value, "route_change_chance": change}


def test_the_queue_puts_the_test_most_likely_to_change_the_decision_first():
    items = [item("a", 0.20, 0.1), item("b", 0.10, 0.6), item("c", 0.15, 0.6), item("d", 1.0, None)]
    fleet = lambda **kw: circularity.fleet([dict(i) for i in items], date(2026, 11, 16), **kw)["measure_next"]  # noqa: E731
    assert fleet() == ["d", "a", "c", "b"]  # today's order, unless asked
    assert fleet(by_decision=True) == ["d", "c", "b", "a"]


def test_drift_past_its_limit_marks_the_model_once():
    result = {"status": "alert", "alerts": ["Coverage 60% is below 75%"], "readings": 40, "latest": "2026-12-01"}
    with Session(engine) as s:
        assert drift.mark(s, "loop-drift", dict(result, status="ok", alerts=[])) is False
        assert [drift.mark(s, "loop-drift", result) for _ in range(2)] == [True, False]
        s.commit()
    try:
        (mark,) = [m for m in governance.retrain_marks() if m["dealer_id"] == "loop-drift"]
        assert mark["model"] == "H" and mark["reason"] == "Drift: Coverage 60% is below 75% (40 real battery tests, latest 2026-12-01)"
    finally:
        with engine.begin() as c:
            c.execute(text("DELETE FROM retrain_marks WHERE dealer_id='loop-drift'"))
