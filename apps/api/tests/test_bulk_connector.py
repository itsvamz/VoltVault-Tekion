"""Bulk Tekion Connector: every check, idempotency, unit fixes, quarantine and the routes."""

import json
import time
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

pytest.importorskip("duckdb")

from apps.api.app import signing
from apps.api.app.main import app
from apps.api.app.network import contracts, ingest, storage, tables
from apps.api.app.store import engine
from apps.api.tests.network_files import text as csv_text
from apps.api.tests.network_files import vin, visit

TODAY = date(2026, 11, 16)
DEALERS = ("demo", "synth-d1", "synth-d2", "synth-junk")


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    for name in storage.SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NETWORK_STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("FEATURE_BULK_CONNECTOR", "on")
    monkeypatch.setenv("LEDGER_SALT", "test-salt-test-salt")
    if not tables.ready():
        with engine.begin() as c:  # PostgreSQL: the app does not apply the migration, so the test does
            tables.apply(c)
    yield
    for d in DEALERS:
        tables.purge(d)
        with tables.writer(d) as c:
            c.execute(text("DELETE FROM vehicles WHERE dealer_id=:d AND source='bulk_export'"), {"d": d})
            c.execute(text("DELETE FROM battery_readings WHERE dealer_id=:d AND source='bulk_export'"), {"d": d})


def load(rows, tmp_path, name="export.csv", manifest=None, **kw):
    b = storage.Local()
    f = tmp_path / name
    f.write_text(rows if isinstance(rows, str) else csv_text(rows, **kw))
    b.put("uploads/demo/" + name, f)
    if manifest:
        m = tmp_path / "m.csv"
        m.write_text("row_number,fault,detail\n" + "\n".join(f"{n},{fault}," for n, fault in manifest) + "\n")
        b.put("uploads/demo/" + name.split(".")[0] + ".manifest.csv", m)
    return ingest.process("demo", ingest.create("demo", "uploads/demo/" + name, name), b, TODAY)


def car(n, visits=4, **kw):
    return [visit(n, i, health=h, **kw) for i, h in zip(range(visits), (95, 94.4, 94, 93.5, 93))]


def stored(table, dealer="synth-d1"):
    with tables.reader(dealer) as c:
        return tables.rows(c, f"SELECT * FROM {table} WHERE dealer_id=:d", d=dealer)


def test_a_clean_file_is_loaded_and_scored(tmp_path):
    petrol = [visit(90 + i, 0, fuelType="GASOLINE") for i in range(5)]
    r = load(car(1) + petrol + car(2), tmp_path)
    assert r["status"] == "done" and r["rows_in"] == 13 and r["rows_clean"] == 8
    assert r["report"]["disk_mb"] > 0 and r["report"]["memory_mb"] > 20 and r["report"]["processors"] >= 1
    assert r["report"]["not_ev"] == 5 and r["quarantined"] == {} and r["cars_scored"] == 2 and r["synthetic"] == 1
    assert {v["vin"]: round(v["odometer_km"] / ingest.KM) for v in stored("vehicles")} == {vin(1): 49000, vin(2): 49000}
    readings = stored("battery_readings")
    assert len(readings) == 8 and {x["kind"] for x in readings} == {"scan_tool"}
    for x in readings:
        contracts.BatteryReading(vin=x["vin"], dealer_id="synth-d1", measured_at=x["date"], health_pct=x["value"], source=x["kind"], evidence_grade="B", raw_event_id=x["raw_event_id"])
    s = stored("car_score")[0]
    assert 88 < s["health"] < 95 and s["low"] < s["health"] < s["high"] and s["method"] == "health_model" and s["readings"] == 4
    assert "Sample Customer" not in json.dumps(stored("vehicles") + readings, default=str)
    assert r["report"]["columns"]["customer_columns_dropped"] == ["customerName", "customerPhone"]
    files = storage.Local().keys("clean")
    assert any("dealer=synth-d1" in k and "month=2025-01" in k for k in files)
    assert b"Sample Customer" not in b"".join(storage.Local().path(k).read_bytes() for k in files)


BAD = [
    ("missing_field", dict(vin="")),
    ("missing_field", dict(odometer="")),
    ("wrong_dealer", dict(dealerId="other-dealer")),
    ("bad_vin", dict(vin="SYN0000000000000I")),
    ("bad_vin", dict(vin="SHORT")),
    ("bad_type", dict(closeDate="last week")),
    ("bad_type", dict(odometer="forty")),
    ("bad_type", dict(batteryHealthPct="good")),
    ("bad_type", dict(batteryTestType="GUESS")),
    ("future_date", dict(openDate="2027-01-01", closeDate="2027-01-02")),
    ("date_order", dict(openDate="2025-05-01", closeDate="2025-04-01")),
    ("odometer_range", dict(odometer=-5)),
    ("charge_not_health", dict(batteryTestLabel="SOC", batteryHealthPct=72)),
    ("charge_not_health", dict(batteryTestLabel="Charge level", batteryHealthPct=72)),
    ("health_range", dict(batteryHealthPct=12)),
    ("odometer_drop", dict(odometer=30000)),
    ("health_jump", dict(batteryHealthPct=58)),
]


@pytest.mark.parametrize("reason,change", BAD, ids=[f"{r}-{i}" for i, (r, _) in enumerate(BAD)])
def test_each_fault_is_held_with_its_reason(reason, change, tmp_path):
    rows = car(1) + car(2)
    rows[2] = dict(rows[2], **change)
    r = load(rows, tmp_path)
    assert r["quarantined"] == {reason: 1} and r["rows_clean"] == 7
    kept = stored("quarantine_row", "demo")
    assert len(kept) == 1 and kept[0]["reason"] == reason and kept[0]["row_number"] == 3 and kept[0]["detail"]
    assert len(storage.Local().keys("clean/rejected")) == 1


def test_values_that_climb_within_a_day_are_charge(tmp_path):
    rows = car(1)
    for i, (at, value) in enumerate((("08:00", 45), ("08:40", 62), ("09:20", 81))):
        rows.append(visit(1, 3, repairOrderId=f"RO-s{i}", health=value, batteryTestAt=f"2025-10-08T{at}"))
    r = load(rows, tmp_path)
    assert r["quarantined"] == {"charge_not_health": 3} and r["rows_clean"] == 4


def test_two_tools_on_one_day_are_not_charge(tmp_path):
    rows = car(1) + [visit(1, 3, repairOrderId="RO-x", health=95.1, kind="DASHBOARD", batteryTestAt="2025-10-07T16:00")]
    assert load(rows, tmp_path)["quarantined"] == {}


@pytest.mark.parametrize("at", [0, 1, 2, 3])
def test_km_sent_as_miles_is_fixed(at, tmp_path):
    rows = car(1) + car(2)
    rows[at] = dict(rows[at], odometer=round(float(rows[at]["odometer"]) * 1.609344))
    r = load(rows, tmp_path)
    assert r["unit_fixes"] == 1 and r["quarantined"] == {} and r["rows_clean"] == 8
    assert all(round(v["odometer_km"] / ingest.KM) == 49000 for v in stored("vehicles"))


def test_km_with_the_right_unit_is_not_a_fix_and_a_blank_unit_is_settled(tmp_path):
    def km(rows, unit):
        return [dict(x, odometer=round(x["odometer"] * 1.609344), odometerUnit=unit) for x in rows]

    r = load(car(1) + km(car(2, dealer="synth-d2"), "KM"), tmp_path)
    assert r["unit_fixes"] == 0 and r["quarantined"] == {}
    r = load(car(1) + car(3) + km(car(2, dealer="synth-d2"), ""), tmp_path, "blank.csv")
    assert r["unit_fixes"] == 4 and round(stored("vehicles", "synth-d2")[0]["odometer_km"] / ingest.KM) == 49000


def test_duplicates_and_late_rows(tmp_path):
    rows = car(1)
    again = dict(rows[1])
    same_reading = dict(rows[2], repairOrderId="RO-other")
    r = load([rows[0], rows[2], rows[1], rows[3], again, same_reading], tmp_path)
    assert r["duplicates"] == 2 and r["rows_clean"] == 5 and r["quarantined"] == {}
    assert r["report"]["reordered"] == 2 and r["report"]["readings"] == 4


def test_a_junk_dealer_is_held_whole_and_hurts_nobody(tmp_path):
    junk = [visit(1, i % 4, dealer="synth-junk", repairOrderId=f"J{i}", odometer=-1 if i % 2 else 5) for i in range(24)]
    r = load(car(1) + junk, tmp_path)
    assert r["quarantined"] == {"odometer_range": 12, "untrusted_dealer": 12} and r["rows_clean"] == 4


def test_the_same_file_twice_adds_nothing(tmp_path):
    first = load(car(1), tmp_path)
    again = load(car(1), tmp_path, "copy.csv")
    assert again["status"] == "repeat" and again["report"]["repeat_of"] == first["run_id"]
    # A different file that repeats old rows: nothing is stored twice.
    more = load(car(1, 5), tmp_path, "longer.csv")
    assert more["status"] == "done" and more["report"]["readings_added"] == 1 and len(stored("battery_readings")) == 5
    # An older file never moves a car's state back.
    load(car(1, 2), tmp_path, "older.csv")
    assert round(stored("vehicles")[0]["odometer_km"] / ingest.KM) == 52000
    assert ingest.process("demo", first["run_id"])["report"] == first["report"]  # a second click


def test_renamed_columns_stop_the_file(tmp_path):
    r = load(csv_text(car(1), rename={"odometer": "mileageIn", "batteryHealthPct": "hvBatterySoh"}), tmp_path)
    assert r["status"] == "stopped" and r["rows_clean"] == 0 and stored("vehicles") == []
    found = r["report"]["problem"]
    assert found["code"] == "schema_drift" and found["columns"]["missing"] == ["odometer", "batteryHealthPct"]
    assert found["columns"]["likely"] == {"odometer": "mileageIn", "batteryHealthPct": "hvBatterySoh"}


def test_the_scorecard_counts_caught_missed_and_wrongly_stopped(tmp_path):
    rows = car(1) + car(2)
    rows[1] = dict(rows[1], batteryTestLabel="SOC")
    rows[6] = dict(rows[6], vin="")
    rows.append(dict(rows[0]))
    r = load(rows, tmp_path, manifest=[(2, "charge_as_health"), (7, "missing_vin"), (9, "duplicate"), (8, "km_as_miles")])
    card = r["report"]["scorecard"]
    assert card["injected"] == 4 and card["caught"] == 3 and card["missed"] == 1 and card["synthetic"]
    assert card["good_rows_stopped"] == 0 and card["recall"] == 0.75 and card["missed_detail"][0]["fault"] == "km_as_miles"


# ---- Routes -------------------------------------------------------------------------


def staff(role="manager"):
    c = TestClient(app)
    c.cookies.set("bt_session", signing.sign({"dealer": "demo", "role": role, "expires_at": time.time() + 600}, signing.SESSION_SECRET))
    return c


def test_upload_run_and_report_through_the_api(tmp_path):
    c = staff()
    bad = dict(visit(2, 1), vin="")
    body = csv_text(car(1) + [bad]).encode()
    s = c.post("/api/ingest/start", json={"filename": "my export.csv", "size": len(body)}).json()
    assert c.put(s["put_url"], content=body).json() == {"bytes": len(body)}
    r = c.post("/api/ingest/run", json={"run_id": s["run_id"]}).json()
    assert r["status"] == "done" and r["rows_in"] == 5
    view = c.get("/api/battery-network/runs/" + s["run_id"]).json()
    assert view["examples"]["missing_field"][0]["row"] == 5 and "object_key" not in view
    assert c.get("/api/battery-network/runs").json()["items"][0]["run_id"] == s["run_id"]
    assert c.get("/api/ingest/samples").json() == {"items": []}
    assert c.post("/api/ingest/sample", json={"name": "export"}).status_code == 404
    assert c.post("/api/ingest/run", json={"run_id": "0" * 32}).status_code == 404
    assert c.post("/api/ingest/start", json={"filename": "x.xlsx", "size": 5}).status_code == 422
    assert c.post("/api/ingest/start", json={"filename": "x.csv", "size": 10**10}).status_code == 422
    assert c.post("/api/ingest/start", json={"filename": "x.csv", "size": 5}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_what_the_model_found(tmp_path):
    old = {"modelYear": 2017, "inServiceDate": "2017-01-10"}
    cars = [car(n, **old) for n in (1, 2, 3)] + [[visit(n, 0, **old)] for n in (4, 5)]
    r = load(sum(cars, []), tmp_path)
    f = r["report"]["found"]
    stored_scores = {s["vin"]: s for s in stored("car_score")}
    assert f["cars"] == len(stored_scores) == 5 and f["without_reading"] == 2
    assert sum(b["cars"] for b in f["health"]) == 5
    assert [b["from"] for b in f["health"]] == [0, 60, 65, 70, 75, 80, 85, 90, 95]
    # A car with no reading is the one most worth a test, and its VIN is cut short.
    first = f["test_first"][0]
    assert first["vin_end"] in (vin(4)[-6:], vin(5)[-6:]) and first["readings"] == 0 and first["confidence_gain"] > 0
    assert vin(4) not in json.dumps(f) and vin(5) not in json.dumps(f)
    full = next(v for v in stored_scores if v.endswith(first["vin_end"]))
    assert first["range"] == [stored_scores[full]["low"], stored_scores[full]["high"]]


def test_the_health_bars_hold_the_edges():
    from apps.api.app.network import findings

    made = [findings.car({"vin": f"V{i:016d}"}, {"health": h, "low": h, "high": h, "readings": 1}, (0.0, 0.0)) for i, h in enumerate((0, 59.9, 60, 64.9, 95, 100))]
    f = findings.summary(made)
    assert [b["cars"] for b in f["health"]] == [2, 2, 0, 0, 0, 0, 0, 0, 2] and f["test_first"] == []
    assert findings.summary([]) is None


def test_managers_only_and_off_by_default(monkeypatch):
    start = {"filename": "x.csv", "size": 5}
    assert staff("technician").post("/api/ingest/start", json=start).status_code == 403
    assert staff("sales").get("/api/battery-network/runs").status_code == 403
    assert TestClient(app).post("/api/ingest/start", json=start).status_code == 401
    monkeypatch.delenv("FEATURE_BULK_CONNECTOR")
    c = staff()
    assert c.get("/api/battery-network/features").json() == {"bulk_connector": False, "battery_ledger": False, "cohort_model": False}
    assert c.get("/api/battery-network/runs").status_code == 404
    assert c.post("/api/ingest/start", json=start).status_code == 404


def test_a_storage_key_cannot_leave_its_folder():
    with pytest.raises(ValueError):
        storage.Local().path("../../etc/passwd")


def test_the_bucket_is_required_on_vercel(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(storage.NotConfigured):
        storage.store()
    assert staff().post("/api/ingest/start", json={"filename": "x.csv", "size": 5}).status_code == 503



def test_one_wrong_odometer_does_not_get_the_next_visits_held(tmp_path):
    """The visit that disagrees with the most others is held, not the good ones after it."""
    rows = car(1, 5)
    rows[1] = dict(rows[1], odometer=90000)
    r = load(rows, tmp_path)
    assert r["quarantined"] == {"odometer_drop": 1} and stored("quarantine_row", "demo")[0]["row_number"] == 2
    rows = car(2, 5)
    rows[3] = dict(rows[3], odometer=12)  # the same for one that is far too low
    r = load(rows, tmp_path, "low.csv")
    assert r["quarantined"] == {"odometer_drop": 1} and [x["detail"] for x in stored("quarantine_row", "demo") if x["run_id"] == r["run_id"]] == ["went from 46000.0 to 12.0 miles"]
