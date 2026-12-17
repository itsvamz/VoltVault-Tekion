"""Step 1 of the data plan: a BMS value is never a label, a replaced pack is never judged by
the car's age, one car has one key, and nothing dated later is used. All rows synthetic."""

import os
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.app import measurement as M
from apps.api.app.main import app
from apps.api.app.ml import service_tests, trade_ins
from apps.api.app.platform import contracts, dealers, governance, schema
from apps.api.app.store import all_records, engine, get
from scripts.ml import export_service_tests, locked_test

from apps.api.tests.test_platform import clean, inventory, send

VIN = "SBX9EV00000000071"


# --- what counts as a label ---------------------------------------------------------------


def _rows(*readings, visits=(), odometers=(), tz="America/Chicago"):
    base = {"dealer_id": "a", "vin": VIN, "state": "confirmed", "measurement": "health", "value": 90.0, "synthetic": 0,
            "kind": "diagnostic_test", "repair_order_id": None, "pack": "unknown"}
    cars = [{"dealer_id": d, "vin": VIN, "year": 2021, "make": "Chevrolet", "model": "Bolt EV", "in_service": "2021-03-01",
             "odometer_km": 99999.0, "synthetic": 0} for d in ("a", "b")]
    rows = [dict(base, id=f"r{i}", **r) for i, r in enumerate(readings)]
    return service_tests.assemble(rows, cars, list(visits), {"a": tz, "b": tz}, list(odometers))


@pytest.mark.parametrize("method", ["bms_estimate", "unknown", None, "something new"])
def test_a_bms_or_unknown_value_is_never_a_label(method):
    assert not M.is_label(method)
    rows = _rows({"date": "2026-01-10", "method": method})
    assert rows == [] and service_tests.progress(rows)["tests"] == 0


def test_only_the_two_measured_methods_are_labels():
    assert set(M.LABEL_METHODS) == {m for m in M.METHODS if M.is_label(m)} == {"independent_test", "measured_capacity"}
    for method in M.LABEL_METHODS:
        assert [r["method"] for r in _rows({"date": "2026-01-10", "method": method})] == [method]


@pytest.mark.parametrize("source,method,expected", [
    ("OEM diagnostic tool", "BMS capacity estimate", "bms_estimate"),
    ("Independent test", "BMS capacity estimate", "bms_estimate"),
    ("Independent test", "Measured usable energy", "independent_test"),
    ("OEM diagnostic tool", "Measured usable energy", "measured_capacity"),
    ("OEM dashboard", "Measured usable energy", "unknown"),
    ("Manual transcription", "Measured usable energy", "unknown"),
    ("Independent test", None, "unknown"),
])
def test_app_readings_map_to_a_method(source, method, expected):
    assert M.app_method({"source": source, "method": method}) == expected


def test_a_bms_value_does_not_make_a_trade_in_measured():
    deal = {"dealer_id": "a", "deal_id": "t", "vin": "NEW", "date": "2026-10-01", "deal_type": "retail", "trade_vin": VIN, "trade_acv": 18000.0,
            "trade_odometer_km": 60000.0, "trade_year": 2021, "trade_make": "Chevrolet", "trade_model": "Bolt EV", "synthetic": 0}
    r = {"dealer_id": "a", "vin": VIN, "date": "2026-09-20", "value": 91.0, "state": "confirmed", "measurement": "health", "synthetic": 0}

    def row(visits=(), **kw):
        return trade_ins.assemble([deal], [], [dict(r, **kw)], [], list(visits))[0][0]

    assert row(method="independent_test")["measured"]
    assert not row(method="bms_estimate")["measured"]
    assert not row(method="independent_test", date="2026-10-02")["measured"]  # made after the trade
    assert not row(method="independent_test", date="2026-06-01")["measured"]  # too old
    assert not row([{"dealer_id": "a", "vin": VIN, "date": "2026-09-01", "pack_replaced": 1}], method="independent_test")["measured"]


# --- facts known on the day ---------------------------------------------------------------


def test_mileage_never_comes_from_after_the_test():
    test = {"date": "2026-01-10", "method": "independent_test"}
    later = {"dealer_id": "a", "vin": VIN, "date": "2026-02-01", "km": 70000.0}
    before = {"dealer_id": "b", "vin": VIN, "date": "2025-12-20", "km": 61000.0}
    stale = {"dealer_id": "a", "vin": VIN, "date": "2025-01-01", "km": 40000.0}
    assert _rows(test)[0]["km"] is None  # not the vehicle's current 99,999 km
    assert _rows(test, odometers=[later, stale])[0]["km"] is None
    assert _rows(test, odometers=[later, before, stale])[0]["km"] == 61000.0


def test_a_trade_without_a_usable_mileage_is_skipped_with_a_reason():
    deal = {"dealer_id": "a", "deal_id": "t", "vin": VIN, "date": "2026-10-01", "deal_type": "trade_in", "trade_acv": 18000.0, "synthetic": 0}
    car = {"dealer_id": "a", "vin": VIN, "year": 2021, "make": "Chevrolet", "model": "Bolt EV", "odometer_km": 99999.0, "synthetic": 0}
    rows, skipped = trade_ins.assemble([deal], [car], [], [{"dealer_id": "a", "vin": VIN, "date": "2026-10-09", "km": 70000.0}])
    assert rows == [] and "odometer missing" in skipped[0]["reason"]


# --- one key per car ---------------------------------------------------------------------------


def test_one_car_at_two_dealers_is_one_car(monkeypatch):
    rows = _rows({"date": "2026-03-01", "method": "independent_test"}, {"dealer_id": "b", "date": "2026-01-10", "method": "measured_capacity"})
    assert len(rows) == 1 and rows[0]["dealer"] == "b" and rows[0]["date"] == "2026-01-10"  # its first test, at either dealer
    local = M.car_key(VIN)
    assert local == M.car_key(" " + VIN.lower()) == rows[0]["car_id"] and VIN not in local
    monkeypatch.setenv("CAR_KEY_SECRET", "a test value")
    assert M.car_key(VIN) != local


def test_real_car_keys_are_never_written_with_the_local_key(monkeypatch, tmp_path):
    rows = _rows({"date": "2026-01-10", "method": "independent_test"}, tz="Europe/Berlin")
    us = _rows({"date": "2026-01-10", "method": "independent_test"}, odometers=[{"dealer_id": "a", "vin": VIN, "date": "2026-01-09", "km": 50000.0}])
    monkeypatch.delenv("CAR_KEY_SECRET", raising=False)
    monkeypatch.setattr(export_service_tests, "OUT", tmp_path / "out.json")
    monkeypatch.setattr(locked_test, "STATE", tmp_path / "locked.json")
    monkeypatch.setattr(service_tests, "load", lambda scope="pooled_training": rows)
    with pytest.raises(SystemExit, match="CAR_KEY_SECRET"):
        export_service_tests.main()
    monkeypatch.setattr(service_tests, "load", lambda scope="pooled_training": us)
    monkeypatch.setattr("sys.argv", ["locked_test", "--fill"])
    with pytest.raises(SystemExit, match="CAR_KEY_SECRET"):
        locked_test.main()
    assert list(tmp_path.iterdir()) == []


# --- replaced packs --------------------------------------------------------------------------


def test_pack_replacement_wording():
    for yes in ("HV Battery Replacement", "High-voltage battery pack replaced", "Replaced the traction battery", "Swap EV battery pack"):
        assert M.is_pack_replacement(yes), yes
    for no in ("EV battery inspection", "12V battery replacement", "Battery replacement", "HV battery module replacement",
               "Inspect HV battery, replace coolant", "Recommend HV battery replacement", "", None):
        assert not M.is_pack_replacement(no), no


def test_tests_on_a_replaced_pack_are_left_out_even_when_another_dealer_replaced_it():
    swap = [{"dealer_id": "b", "ro_id": "x", "vin": VIN, "date": "2025-06-01", "pack_replaced": 1}]
    assert _rows({"date": "2026-01-10", "method": "independent_test"}, visits=swap) == []
    assert _rows({"date": "2025-06-01", "method": "independent_test"}, visits=swap) == []  # same day: either pack
    assert len(_rows({"date": "2025-05-01", "method": "independent_test"}, visits=swap)) == 1
    assert _rows({"date": "2026-01-10", "method": "independent_test", "pack": "replacement"}) == []


def _ro(dealer, ro, when, health=None, op="EV battery inspection"):
    reports = [{"tool": "Scan tool", "measurementType": "SOH", "value": health, "unit": "%", "testedAt": when}] if health else []
    return {"eventId": ro, "eventType": "repairOrder.closed", "dealerId": dealer, "data": {
        "repairOrderId": ro, "vin": VIN, "vehicle": {"vin": VIN, "fuelType": "ELECTRIC"}, "closedDate": when,
        "odometer": {"value": 41000, "unit": "MI"}, "technicianNotes": "", "diagnosticReports": reports,
        "operations": [{"opCode": "EV1", "description": op}], "modifiedTime": when + "T12:00:00Z", "synthetic": True}}


@pytest.fixture
def dealer(monkeypatch):
    monkeypatch.setenv("APC_WEBHOOK_SECRET", "test-webhook-secret")
    dealers.connect("p-pack")
    yield "p-pack"
    governance.delete_dealer("p-pack", "test")


@pytest.mark.parametrize("car_first", [True, False])
def test_a_replacement_repair_order_starts_a_new_pack_in_any_order(dealer, car_first):
    """The replacement arrives last, after both readings it affects."""
    api = TestClient(app)
    orders = [_ro(dealer, "RO-1", "2026-01-10", 78.0), _ro(dealer, "RO-3", "2026-09-10", 99.0), _ro(dealer, "RO-2", "2026-05-01", op="HV battery replacement")]
    car = inventory(dealer, "inv", vin=VIN)
    for event in [car, *orders] if car_first else [*orders, car]:
        send(api, dealer, event)
    rows = {r["repair_order_id"]: r for r in clean(dealer, "battery_readings")}
    assert {k: (r["method"], r["pack"]) for k, r in rows.items()} == {"RO-1": ("bms_estimate", "original"), "RO-3": ("bms_estimate", "replacement")}
    with Session(engine) as s:
        [v] = all_records(s, "vehicle", dealer)
        assert v["pack"] == "replacement"
        assert {r["value"]: r["pack"] for r in all_records(s, "reading", dealer)} == {78.0: "original", 99.0: "replacement"}
        assert get(s, "pack", v["id"] + ":replacement", dealer)["start_date"] == "2026-05-01"
        from apps.api.app.domain import assess

        a = assess(all_records(s, "reading", dealer), v["pack"], date(2026, 11, 16))
        assert a["count"] == 1 and a["last"]["value"] == 99.0  # the old pack's 78% no longer counts


# --- row checks --------------------------------------------------------------------------------


def test_contracts_reject_impossible_rows_and_label_notes():
    ok = {"vin": VIN, "date": "2026-01-10", "value": 90.0, "unit": "%", "kind": "diagnostic_test", "measurement": "health",
          "state": "confirmed", "method": "bms_estimate"}
    assert contracts.problem("battery_readings", ok) is None
    assert "value" in contracts.problem("battery_readings", dict(ok, value=140.0))
    assert "method" in contracts.problem("battery_readings", dict(ok, method="guess"))
    assert "method" in contracts.problem("battery_readings", {k: v for k, v in ok.items() if k != "method"})
    assert "note" in contracts.problem("battery_readings", dict(ok, kind="ro_note", method="independent_test"))
    assert "km" in contracts.problem("odometer_events", {"vin": VIN, "date": "2026-01-10", "km": -5.0})
    assert "date" in contracts.problem("odometer_events", {"vin": VIN, "date": "2026-13-45", "km": 5.0})


def test_a_row_that_breaks_a_contract_goes_to_the_error_list(dealer):
    bad = inventory(dealer, "bad", vin=VIN)
    bad["data"]["odometer"] = {"value": -10, "unit": "MI"}
    send(TestClient(app), dealer, bad)
    assert clean(dealer, "vehicles") == []
    with schema.scoped(dealer, write=False) as c:
        reason = c.execute(text("SELECT reason FROM platform_errors WHERE dealer_id=:d"), {"d": dealer}).scalar_one()
    assert "odometer_km" in reason


def test_the_database_refuses_an_unknown_method(dealer):
    insert = "INSERT INTO battery_readings (id, vin, kind, state, method, dealer_id, source, received_at) VALUES ('x', :v, 'diagnostic_test', 'confirmed', :m, :d, 't', 't')"
    with pytest.raises(IntegrityError):
        with schema.scoped(dealer) as c:
            c.execute(text(insert), {"v": VIN, "d": dealer, "m": "bms"})


# --- the model in use can be rebuilt ----------------------------------------------------------------


@pytest.mark.skipif(not os.getenv("ML_DATABASE_URL"), reason="needs the training database (ML_DATABASE_URL)")
def test_the_health_model_in_use_is_rebuilt_exactly_from_its_dataset(monkeypatch, tmp_path):
    import json

    from scripts import train_health_model as T

    shipped = json.loads(T.OUT.read_text())
    monkeypatch.setattr(T, "OUT", tmp_path / "health_model.json")
    T.main()
    assert json.loads(T.OUT.read_text()) == shipped
