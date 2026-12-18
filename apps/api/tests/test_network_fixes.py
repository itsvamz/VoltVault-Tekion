"""What the Battery Network must not do to the rest of the app: change an offer, outlive a dealer
that left, or let anyone fill the free bucket."""

import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

pytest.importorskip("duckdb")

from apps.api.app import signing, store
from apps.api.app.main import app
from apps.api.app.network import forget, ingest, ingest_api, ledger, storage, tables
from apps.api.app.platform import deletion, governance, projection
from apps.api.app.store import Session, engine
from apps.api.tests.network_files import text as csv_text
from apps.api.tests.network_files import vin, visit


@pytest.fixture(autouse=True)
def on(monkeypatch, tmp_path):
    for name in storage.SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NETWORK_STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("OBJECT_STORE_URL", str(tmp_path / "archive"))
    monkeypatch.setenv("FEATURE_BULK_CONNECTOR", "on")
    monkeypatch.setenv("FEATURE_BATTERY_LEDGER", "on")
    monkeypatch.setenv("LEDGER_SALT", "test-salt-test-salt")
    if not tables.ready():
        with engine.begin() as c:
            tables.apply(c)
    with engine.begin() as c:
        c.execute(text("DELETE FROM rate_limits"))


@pytest.fixture
def dealer(tmp_path):
    """A dealer that shared, and loaded one file with a good car and a bad row."""
    d = "net-" + uuid.uuid4().hex[:8]
    ledger.grant(d, "manager")
    rows = [visit(1, i, dealer=d, health=h, kind="DASHBOARD") for i, h in enumerate((95, 94.4, 94))]
    f = tmp_path / "x.csv"
    f.write_text(csv_text([*rows, visit(2, 0, dealer=d, vin="SHORT")]))
    key = f"uploads/{d}/x.csv"
    storage.Local().put(key, f)
    done = ingest.process(d, ingest.create(d, key, "x.csv"), storage.Local())
    assert done["status"] == "done" and done["report"]["shared"] == 3
    yield d
    forget.rows(d)
    with tables.writer(d) as c:
        for t in ("vehicles", "battery_readings"):
            c.execute(text(f"DELETE FROM {t} WHERE dealer_id=:d"), {"d": d})


def staff(dealer="demo", role="manager"):
    c = TestClient(app)
    c.cookies.set("bt_session", signing.sign({"dealer": dealer, "role": role, "expires_at": time.time() + 600}, signing.SESSION_SECRET))
    return c


def test_bulk_readings_never_become_tool_reports_in_the_app(dealer):
    car = {"id": "v-" + dealer, "vin": vin(1), "stock": "N-1", "year": 2021, "make": "Make A", "model": "Model A1", "miles": 46000, "pack": "original", "revision": 1, "in_service": "2021-01-10"}
    with Session(engine) as s:
        store.put(s, "vehicle", car["id"], car, dealer)
        projection.history(s, dealer, vin(1))
        assert store.all_records(s, "reading", dealer) == []
        s.rollback()


def test_a_leaving_dealer_takes_rows_shared_readings_and_files(dealer, monkeypatch):
    before = deletion.count(dealer)
    assert before["ingest_run"] == 1 and before["ledger_entry"] == 3 and before["quarantine_row"] == 1 and before["car_score"] == 1
    assert before["export_files"] >= 4  # the upload, two kinds of clean file, the rejected rows
    monkeypatch.setenv("FEATURE_BULK_CONNECTOR", "")  # hidden pages still have rows
    monkeypatch.setenv("FEATURE_BATTERY_LEDGER", "")
    receipt = deletion.run(dealer, "the dealer principal")
    assert not any(deletion.count(dealer).values())
    assert receipt["counts"]["ledger_entry"] == 3 and receipt["counts"]["export_files"] == before["export_files"]


def test_the_api_deletion_takes_the_network_rows_too(dealer):
    receipt = governance.delete_dealer(dealer, "manager")
    assert receipt["counts"]["ledger_entry"] == 3
    assert not any(forget.count(dealer).values())


def test_nothing_is_deleted_when_shared_readings_cannot_be_found(dealer, monkeypatch):
    monkeypatch.delenv("LEDGER_SALT")
    for job in (deletion.run, governance.delete_dealer):
        with pytest.raises(forget.NeedsSalt):
            job(dealer, "x")
    monkeypatch.setenv("LEDGER_SALT", "test-salt-test-salt")
    assert forget.count(dealer)["ledger_entry"] == 3


def test_loads_are_limited_by_address():
    c = staff()
    codes = [c.post("/api/ingest/sample", json={"name": "export"}).status_code for _ in range(ingest_api.PER_MINUTE + 1)]
    assert set(codes[:-1]) == {404} and codes[-1] in (404, 429)  # 404: no sample here. The minute may turn over
    codes += [c.post("/api/ingest/sample", json={"name": "export"}).status_code for _ in range(ingest_api.PER_MINUTE)]
    assert 429 in codes


def test_the_demo_takes_small_files_and_a_fixed_number_a_day(dealer, monkeypatch):
    c = staff(dealer)
    big = c.post("/api/ingest/start", json={"filename": "a.csv", "size": storage.DEMO_UPLOAD_BYTES + 1})
    assert big.status_code == 422 and "25 MB" in big.json()["detail"]["message"]
    monkeypatch.setattr(ingest_api, "UPLOADS_A_DAY", 2)
    codes = [c.post("/api/ingest/start", json={"filename": "a.csv", "size": 10}).status_code for _ in range(2)]
    assert codes == [200, 429]  # the fixture's file was the first
    monkeypatch.setenv("DEMO_MODE", "false")
    assert storage.max_upload() == storage.MAX_UPLOAD_BYTES and c.post("/api/ingest/start", json={"filename": "a.csv", "size": 10}).status_code == 200


def test_the_upload_cap_does_not_stop_our_own_samples(dealer, tmp_path, monkeypatch):
    """The one-million-row sample is 34 MB, over the demo's cap for uploads."""
    monkeypatch.setattr(storage, "DEMO_UPLOAD_BYTES", 10)
    file = tmp_path / "big.csv"
    file.write_text(csv_text([visit(901, 1)]))
    b, got = storage.store(), {}
    for key in (ingest.SAMPLE_PREFIX + "big.csv", f"uploads/{dealer}/big.csv"):
        b.put(key, file)
        got[key.split("/")[0]] = ingest.process(dealer, ingest.create(dealer, key, "big.csv"), b)
    assert got["samples"]["status"] == "done" and got["samples"]["rows_in"] == 1
    assert got["uploads"]["status"] == "stopped" and got["uploads"]["report"]["problem"]["code"] == "too_big"


def test_the_phone_menu_scrolls_before_any_network_page_has_loaded():
    from pathlib import Path

    src = Path(__file__).resolve().parents[2] / "web/src"
    assert ".ws-mobile-nav.many" in (src / "style.css").read_text()
    assert ".ws-mobile-nav.many" not in (src / "network/network.css").read_text()


def test_data_drop_stays_hidden_where_files_cannot_be_loaded(monkeypatch):
    import importlib.util

    c = staff()
    assert c.get("/api/battery-network/features").json()["bulk_connector"] is True
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "duckdb" else real(name, *a))
    assert c.get("/api/battery-network/features").json() == {"bulk_connector": False, "battery_ledger": True, "cohort_model": False}
