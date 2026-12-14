"""Circularity planner: route probabilities, value of information, fleet pipeline."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from apps.api.app import circularity
from apps.api.app.main import app
from apps.api.app.store import DEMO_VEHICLES

TODAY = date(2026, 11, 16)


def vehicle(**kw):
    return {"id": "x", "make": "Chevrolet", "model": "Bolt EV", "year": 2023, "pack": "original",
            "in_service": "2022-11-16", **kw}


def plan(values, v=None):
    rs = [{"id": f"r{i}", "date": str(TODAY - timedelta(days=d)), "value": h, "source": "OEM diagnostic tool"}
          for i, (d, h) in enumerate(values)]
    return circularity.plan(v or vehicle(), rs, {"input_ids": [r["id"] for r in rs]}, [], TODAY)


def test_probabilities_cover_every_route():
    p = plan([(700, 96), (350, 94), (20, 92)])
    assert abs(sum(p["probabilities"].values()) - 1) < 1e-6


def test_healthy_well_measured_pack_stays_on_the_road():
    p = plan([(1200, 99), (800, 98), (400, 97.5), (20, 97)])
    assert p["status"] == "confident" and p["route"] == "keep"
    assert p["value_of_reading"] < 0.01


def test_worn_pack_is_routed_to_second_life():
    p = plan([(1200, 82), (800, 77), (400, 73), (20, 70.5)])
    assert p["route"] == "second_life" and p["status"] == "confident"
    assert p["years_to_second_life"] is None  # already at the window


def test_an_unmeasured_pack_is_worth_measuring_more_than_a_measured_one():
    cold = plan([])
    measured = plan([(1200, 95), (800, 93), (400, 91), (20, 89)])
    assert cold["readings_used"] == 0
    assert cold["value_of_reading"] > measured["value_of_reading"]


def test_unknown_pack_age_asks_for_a_reading():
    p = plan([], vehicle(pack="replacement", in_service=None))
    assert p["route"] is None and p["status"] == "measure" and p["value_of_reading"] == 1.0


def test_capacity_and_embodied_emissions_are_ranges():
    p = plan([(20, 90)], vehicle(make="Hyundai", model="Ioniq 5"))
    assert p["capacity_kwh"] == [58.0, 77.4]
    lo, hi = p["embodied_t_co2e"]
    assert lo == round(58 * 61 / 1000, 1) and hi == round(77.4 * 106 / 1000, 1)


def test_fleet_endpoint_ranks_measure_next_and_projects_the_pipeline():
    c = TestClient(app)
    c.post("/api/session", json={"role": "manager"})
    r = c.get("/api/circularity").json()
    assert r["packs"] == len(r["items"]) == DEMO_VEHICLES
    assert sum(r["counts"].values()) == DEMO_VEHICLES
    voi = {i["id"]: i["value_of_reading"] for i in r["items"]}
    queue = r["measure_next"]
    # Ranked by value of a reading; an empty queue must mean every route is already settled.
    assert all(voi[a] >= voi[b] for a, b in zip(queue, queue[1:]))
    status = {i["id"]: i["status"] for i in r["items"]}
    assert all(status[i] == "measure" for i in queue)
    assert queue or "measure" not in status.values()
    cumulative = [row["mwh"] for row in r["pipeline"]]
    assert cumulative == sorted(cumulative) and len(cumulative) == 10
    assert all(row["low"] <= row["mwh"] <= row["high"] for row in r["pipeline"])
    assert "_fit" not in r["items"][0]


def test_vehicle_detail_carries_its_plan_for_every_role():
    for role in ("manager", "technician", "sales"):
        c = TestClient(app)
        c.post("/api/session", json={"role": role})
        assert c.get("/api/vehicles/1").json()["circularity"]["label"]


def test_a_pack_measured_today_is_not_sent_back_for_another_reading():
    borderline = [(1200, 96), (800, 93.5), (400, 91), (30, 88.5)]
    assert plan(borderline)["value_of_reading"] > 0
    today = plan(borderline + [(0, 88)])
    assert today["value_of_reading"] == 0 and today["status"] != "measure"
