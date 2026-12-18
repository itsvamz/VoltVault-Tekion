"""The sample Tekion feed: the real path, a sandbox dealer of its own, and the demo untouched."""

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from apps.api.app.main import _sign_session, app, reseed_demo
from apps.api.app.platform import dealers, outbox, pull, sample_feed, schema
from apps.api.app.store import engine
from scripts.sandbox import sample_feed as builder

URL = "/api/integrations/apc"
BOX = dealers.SANDBOX_DEALER
EVENTS = 38  # 9 cars (one petrol), 24 repair orders, 5 deals


def staff(role="manager"):
    c = TestClient(app)
    c.cookies.set("bt_session", _sign_session({"dealer": "demo", "role": role, "expires_at": time.time() + 3600}))
    return c


@pytest.fixture(autouse=True)
def empty_sandbox(monkeypatch):
    for k in ("TEKION_APC_BASE_URL", "TEKION_APC_CLIENT_ID", "TEKION_APC_CLIENT_SECRET"):
        monkeypatch.delenv(k, raising=False)
    sample_feed.clear()
    yield
    sample_feed.clear()


def rows_of(dealer):
    """Every row of a dealer, table by table."""
    out = {}
    with engine.connect() as c:
        for table, column in (("records", "dealer"), ("public_tokens", "dealer"), ("platform_dealers", "dealer_id")):
            out[table] = sorted(map(str, c.execute(text(f"SELECT * FROM {table} WHERE {column}=:d"), {"d": dealer}).all()))
    out["records"] = [r for r in out["records"] if "access_log" not in r]  # looking is logged
    with schema.scoped(dealer, write=False) as c:
        for table in schema.TABLES:
            out[table] = sorted(map(str, c.execute(text(f"SELECT * FROM {table} WHERE dealer_id=:d"), {"d": dealer}).all()))
    return out


def send(c, **kw):
    r = c.post(URL + "/sample-feed", json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_shipped_files_are_the_ones_the_script_builds():
    shipped = Path(sample_feed.DATA)
    assert json.loads((shipped / "tekion_sample_feed.json").read_text()) == builder.feed()
    for folder in (shipped, builder.ROOT / "data" / "sandbox"):
        assert (folder / "tekion_export_sample.csv").read_text() == builder.sample_csv()
    assert all(r["synthetic"] for k in sample_feed.EVENT_OF for r in builder.feed()[k])
    assert len(sample_feed.events(extras=True)) <= sample_feed.MAX_EVENTS


def test_every_stage_is_counted():
    run = send(staff())["run"]
    assert (run["received"], run["verified"], run["duplicates"], run["not_ev"], run["stored"]) == (EVENTS, EVENTS, 0, 1, EVENTS - 1)
    assert (run["checked"], run["rejected"], run["waiting"]) == (EVENTS - 1, 0, 0)
    assert run["clean_rows"]["vehicles"] == 8 and run["clean_rows"]["service_visits"] == 24 and run["clean_rows"]["deals"] == 5
    assert run["appraisals"] == sample_feed.APPRAISALS
    v = staff().get(URL + "/sandbox").json()
    assert v["name"] == "Tekion sandbox dealer" and v["synthetic"] and v["last_run"]["received"] == EVENTS
    assert len(v["cars"]) == 8 and v["notes"] and v["readings"]
    assert sum(v["totals"]["readings_by_method"].values()) == len(v["readings"])
    for r in v["readings"]:
        assert r["method"] == "bms_estimate" and not r["true_test"] and 0 < r["value"] <= 100 and r["repair_order"] and r["car"]
    assert "@example.com" not in json.dumps(rows_of(BOX))


def test_a_second_run_is_all_duplicates():
    c = staff()
    first = send(c)["totals"]
    second = send(c)
    assert second["run"]["duplicates"] == EVENTS - 1 and second["run"]["stored"] == 0 and second["run"]["appraisals"] == 0
    assert set(second["run"]["clean_rows"].values()) == {0} and second["totals"] == first


def test_duplicates_are_dropped_and_the_bad_record_is_rejected_with_a_reason():
    c = staff()
    for n in (1, 2):  # the rejection can be shown again
        r = send(c, extras=True)
        assert r["run"]["received"] == EVENTS + 3 and r["run"]["duplicates"] == (2 if n == 1 else EVENTS + 1)
        assert r["run"]["rejected"] == 1 and r["totals"]["rejected"] == n
    assert "odometer" in r["rejected"][0]["reason"] and "sample-bad" in r["rejected"][0]["record"]
    assert r["totals"]["clean_rows"]["service_visits"] == 24


@pytest.mark.parametrize("action", ["feed", "csv", "confirm", "clear"])
def test_the_demo_dealer_does_not_change(action):
    reseed_demo()
    c, t = staff(), staff("technician")
    pages = ["/api/vehicles?limit=100", "/api/circularity", "/api/reports", "/api/integrations/tekion", "/api/service-visits"]

    def seen():
        return [c.get(p).json() for p in pages] + [t.get(p).json() for p in pages[:2]] + [c.get("/api/vehicles/sf-05").json()]

    if action != "feed":
        send(c)
    seen()  # reads are logged, so compare from after the first look
    before = rows_of("demo")
    screens = seen()
    if action == "feed":
        send(c, extras=True)
    elif action == "csv":
        c.post(URL + "/sandbox/csv", json={"rows": [dict(zip(builder.CSV_ROWS[0], r)) for r in builder.CSV_ROWS[1:]], "filename": "x.csv"}).raise_for_status()
    elif action == "confirm":
        note = c.get(URL + "/sandbox").json()["notes"][0]["id"]
        c.post(f"{URL}/sandbox/notes/{note}/confirm").raise_for_status()
    else:
        c.post(URL + "/sandbox/clear").raise_for_status()
    now = rows_of("demo")
    assert now == before
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM records WHERE dealer='demo' AND kind='vehicle'")).scalar() == 38
    assert seen() == screens


def test_confirming_a_note_makes_it_a_reading():
    c = staff()
    v = send(c)
    note = v["notes"][0]
    after = c.post(f"{URL}/sandbox/notes/{note['id']}/confirm").json()
    assert after["notes_waiting"] == v["notes_waiting"] - 1 and len(after["readings"]) == len(v["readings"]) + 1
    added = [r for r in after["readings"] if r["from"] == "Technician note, confirmed"]
    assert len(added) == 1 and added[0]["value"] == note["value"] and added[0]["repair_order"] == note["repair_order"]
    assert not added[0]["true_test"]
    assert c.post(f"{URL}/sandbox/notes/nothing/confirm").status_code == 404


def test_every_waiting_note_can_be_confirmed_or_says_why_not():
    c = staff()
    v = send(c)
    codes = [c.post(f"{URL}/sandbox/notes/{n['id']}/confirm").status_code for n in v["notes"]]
    assert set(codes) == {200}, codes


def test_the_sample_csv_is_imported_for_the_sandbox_dealer():
    import csv
    import io

    c = staff()
    r = c.get(URL + "/sandbox/sample.csv")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    out = c.post(URL + "/sandbox/csv", json={"rows": rows, "filename": "tekion_export_sample.csv"}).json()
    assert out["run"]["kind"] == "csv" and out["run"]["received"] == 4 and out["run"]["rejected"] == 1
    assert out["run"]["clean_rows"]["vehicles"] == 3 and {x["from"] for x in out["cars"]} == {"CSV export"}
    assert "VIN" in out["rejected"][0]["reason"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM records WHERE kind='vehicle' AND dealer=:d AND payload LIKE '%\"synthetic\": true%'"), {"d": BOX}).scalar() == 3
    assert c.post(URL + "/sandbox/csv", json={"rows": rows * 20}).status_code == 422


def test_clear_removes_only_the_sandbox_dealer():
    c = staff()
    send(c, extras=True)
    assert any(rows_of(BOX).values())
    v = c.post(URL + "/sandbox/clear").json()
    assert v["totals"] is None and v["cars"] == [] and not any(rows_of(BOX).values())


def test_sandbox_appraisals_are_held_and_never_posted(monkeypatch):
    monkeypatch.setenv("TEKION_APC_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("TEKION_APC_CLIENT_ID", "x")
    monkeypatch.setenv("TEKION_APC_CLIENT_SECRET", "x")
    send(staff())
    with Session(engine) as s:
        held = sample_feed.all_records(s, "tekion_outbox", BOX)
    assert len(held) == sample_feed.APPRAISALS and {r["state"] for r in held} == {"held"}
    assert all(r["payload"]["synthetic"] and r["payload"]["decision"]["accepted"] is None for r in held)
    assert outbox.run(BOX) == {}
    monkeypatch.setattr(pull, "due", lambda d, at=None: True)
    monkeypatch.setattr(pull, "pull", lambda d, **kw: d)
    assert BOX not in pull.run_due()


@pytest.mark.parametrize("role", ["technician", "sales"])
def test_managers_only(role):
    c = staff(role)
    assert c.get(URL + "/sandbox").status_code == 403
    for path, body in (("/sample-feed", {}), ("/sandbox/csv", {"rows": [{}]}), ("/sandbox/clear", {}), ("/sandbox/notes/x/confirm", {})):
        assert c.post(URL + path, json=body).status_code == 403
    assert TestClient(app).post(URL + "/sample-feed", json={}).status_code == 401


def test_the_page_shows_the_dealers_real_name():
    c = staff()
    assert c.get(URL + "/status").json()["name"] == "Northline Motors"
    was = dealers.get("demo")
    c.post(URL + "/connect", json={"mode": "sandbox"})
    assert c.get(URL + "/status").json()["name"] == "Northline Motors"
    if not was:
        schema.purge("demo")


def test_the_page_lists_the_prepared_appraisals():
    c = staff()
    found = send(c)["appraisals"]
    assert len(found) == sample_feed.APPRAISALS and {a["state"] for a in found} == {"held"}
    assert all(a["stock"] and a["car"] and a["health"][0] < a["health"][1] and a["starting_value"] > 0 for a in found)
    # The feed does not say whether the starting value counts the battery, so no offer is made up.
    assert all(a["offer"] is None for a in found)
    assert "vin" not in json.dumps(found).lower()
    assert c.post(URL + "/sandbox/clear").json()["appraisals"] == []
