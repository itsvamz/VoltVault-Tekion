"""Staff access logging (Turn 10.2; TECH_PLAN "Security"): an audit row for every staff read
of VIN-level data."""

import pytest


def test_every_staff_read_of_vin_level_data_leaves_an_access_row():
    import time

    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    from apps.api.app import main
    from apps.api.app.store import all_records, engine

    dealer = "acc-" + __import__("uuid").uuid4().hex[:6]
    c = TestClient(main.app)
    c.cookies.set("bt_session", main._sign_session({"dealer": dealer, "role": "manager", "expires_at": time.time() + 3600}))
    assert c.get("/api/vehicles").status_code == 200
    c.get("/api/reports")
    c.get("/api/vehicles/does-not-exist")  # 404: nothing was read
    c.get("/api/session")  # not VIN-level data
    with Session(engine) as s:
        rows = all_records(s, "access_log", dealer)
    assert sorted(r["path"] for r in rows) == ["/api/reports", "/api/vehicles"]
    assert all(r["role"] == "manager" and r["action"] == "read" and r["at"] for r in rows)
    assert {r["entity"] for r in rows} == {"list"}
    anon = TestClient(main.app)
    anon.get("/api/vehicles")
    with Session(engine) as s:
        assert len(all_records(s, "access_log", dealer)) == 2


@pytest.mark.parametrize("path,logged", [("/api/vehicles/v1", True), ("/api/vehicles/v1/external/vpic", True), ("/api/attachments/a1", True),
                                         ("/api/service-visits/r1", True), ("/api/agent-appraisals/run1", True), ("/api/tasks", False),
                                         ("/api/vehicles/v1/assessment", False), ("/api/public/reports/t", False)])
def test_access_log_covers_the_vin_level_routes(path, logged):
    from apps.api.app import main

    assert bool(main._VIN_READS.match(path)) is logged
