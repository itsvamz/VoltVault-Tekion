"""The seeded demo fleet shows every route, the measure-next queue and the pipeline.

Outcomes come from the unchanged models applied to the synthetic `sf-` readings in
store.SEMIFINAL_EXAMPLES; if a model changes, fix the demo data, never the model.
"""

from fastapi.testclient import TestClient

from apps.api.app import circularity
from apps.api.app.main import app
from apps.api.app.store import DEMO_VEHICLES, SEMIFINAL_EXAMPLES, seed_semifinal_examples


def manager():
    c = TestClient(app)
    c.post("/api/session", json={"role": "manager"})
    return c


def fleet():
    return manager().get("/api/circularity").json()


def confident(r, route):
    return [i["id"] for i in r["items"] if i["status"] == "confident" and i["route"] == route]


def test_fleet_shows_every_route():
    r = fleet()
    assert len(confident(r, "second_life")) >= 2
    assert len(confident(r, "disclose")) >= 1
    assert len(confident(r, "keep")) >= 1
    assert sum(i["status"] == "borderline" for i in r["items"]) >= 1
    assert r["counts"]["second_life"] >= 2 and r["counts"]["disclose"] >= 1


def test_measure_next_queue_has_three_packs_worth_measuring():
    r = fleet()
    assert len(r["measure_next"]) >= 3
    items = {i["id"]: i for i in r["items"]}
    for id in r["measure_next"]:
        assert items[id]["value_of_reading"] >= circularity.WORTH_MEASURING


def test_second_life_pipeline_and_embodied_emissions_are_non_zero():
    r = fleet()
    assert r["pipeline"][-1]["mwh"] > 0
    assert r["embodied_t_co2e_in_use"][0] > 0


def test_backtest_still_runs_on_the_new_fleet():
    b = manager().get("/api/forecast/backtest").json()
    assert b["packs"] > 0 and b["coverage"] is not None and b["mean_abs_error"] is not None
    assert any(row["vehicle"].startswith("sf-") for row in b["rows"])


def test_new_vehicles_have_a_sourced_capacity_or_none():
    sourced = {s["url"] for s in circularity.SOURCES}
    for spec in SEMIFINAL_EXAMPLES:
        cap = circularity.capacity(spec)
        if spec["make"] in ("Nissan", "Kia") or (spec["model"], spec["year"]) == ("Bolt EV", 2019):
            assert cap, spec["id"]
        if cap is None:
            continue
        assert cap[0] <= cap[1]
    # Every make/model added for the semifinal fleet names its source.
    assert "https://www.fueleconomy.gov/feg/bymodel/2019_Nissan_Leaf.shtml" in sourced
    assert "https://kiamedia.com/us/en/models/ev6/2022/specifications" in sourced
    assert "https://www.anl.gov/taps/d3-2019-chevrolet-bolt" in sourced
    assert circularity.capacity({"make": "Hyundai", "model": "Kona Electric", "year": 2021}) is None


def test_capacity_is_year_and_trim_specific():
    cap = circularity.capacity
    assert cap({"make": "Chevrolet", "model": "Bolt EV", "year": 2019}) == (60.0, 60.0)
    assert cap({"make": "Chevrolet", "model": "Bolt EV", "year": 2021}) == (65.0, 65.0)
    assert cap({"make": "Nissan", "model": "Leaf", "year": 2020, "trim": "SV Plus"}) == (62.0, 62.0)
    assert cap({"make": "Nissan", "model": "Leaf", "year": 2019, "trim": "SV"}) == (40.0, 40.0)
    assert cap({"make": "Nissan", "model": "Leaf", "year": 2019}) == (40.0, 62.0)
    assert cap({"make": "Nissan", "model": "Leaf", "year": 2017}) is None
    assert cap({"make": "Kia", "model": "EV6", "year": 2022, "trim": "Light"}) == (58.0, 58.0)
    assert cap({"make": "Kia", "model": "EV6", "year": 2022}) == (58.0, 77.4)


def test_scenarios_land_as_labelled():
    c = manager()
    r = c.get("/api/circularity").json()
    items = {i["id"]: i for i in r["items"]}
    by_scenario = {}
    for spec in SEMIFINAL_EXAMPLES:
        by_scenario.setdefault(spec["scenario"], []).append(spec["id"])
    for id in by_scenario["Worn pack, second life"]:
        assert items[id]["route"] == "second_life" and items[id]["confident"]
        assert items[id]["years_to_second_life"] is not None and items[id]["years_to_second_life"] <= 1.5
    for id in by_scenario["Retail with disclosure"]:
        assert items[id]["route"] == "disclose" and items[id]["confident"]
    for id in by_scenario["Thin evidence, measure first"]:
        assert id in r["measure_next"]
    for id in by_scenario["Borderline"]:
        assert items[id]["status"] == "borderline"

    (healthy,) = by_scenario["Older Bolt, healthy"]
    rec = c.get("/api/vehicles/" + healthy).json()["recommendation"]
    # Pricing uses a 90% range (TECH_PLAN rule 10), so the low end can dip below zero;
    # the range as a whole still favours the healthy pack.
    assert rec["adjustment"][1] > 0 and sum(rec["adjustment"]) > 0
    assert rec["pricing"]["coverage"] == 0.9

    (fast,) = by_scenario["Heavy DC fast charging"]
    v = c.get("/api/vehicles/" + fast).json()
    assert v["recommendation"]["adjustment"][1] < 0
    assert v["forecast"]["estimate"] < v["forecast"]["model_estimate"]["estimate"]

    (intake,) = by_scenario["Intake baseline only"]
    v = c.get("/api/vehicles/" + intake).json()
    assert v["evidence_state"] == "baseline_only" and v["baseline"]["value"] == 90.0

    (imported,) = by_scenario["Imported from Tekion, no reading"]
    v = c.get("/api/vehicles/" + imported).json()
    assert v["provenance"] == "Tekion export" and v["included"] == "unknown"
    assert v["readings"] == [] and v["recommendation"]["interval"] is None


def test_seeding_is_additive_and_never_overwrites():
    c = manager()
    total = c.get("/api/vehicles", params={"limit": 100}).json()["total"]
    assert total >= DEMO_VEHICLES
    before = c.get("/api/vehicles/sf-01").json()
    seed_semifinal_examples()
    after = c.get("/api/vehicles/sf-01").json()
    assert c.get("/api/vehicles", params={"limit": 100}).json()["total"] == total
    assert after["revision"] == before["revision"] and len(after["readings"]) == len(before["readings"])


def test_demo_highlights_are_public_live_and_allow_listed():
    c = TestClient(app)
    r = c.get("/api/public/demo-highlights")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert "noindex" in r.headers["x-robots-tag"]
    body = r.json()
    plan = fleet()
    assert body["counts"] == plan["counts"]
    assert body["measure_next"] == len(plan["measure_next"]) >= 3
    assert body["embodied_t_co2e_in_use"] == plan["embodied_t_co2e_in_use"]
    assert [e["route"] for e in body["examples"]] == ["second_life", "disclose", "keep"]
    for e in body["examples"]:
        assert set(e) == {"year", "make", "model", "route", "label", "probabilities"}
        assert all(isinstance(p, int) for p in e["probabilities"].values())
    text = r.text
    vehicles = manager().get("/api/vehicles", params={"limit": 100}).json()["items"]
    for v in vehicles:
        assert v["vin"] not in text and v["stock"] not in text
        assert f'"{v["id"]}"' not in text
    for word in ("vin", "stock", "base", "price", "id", "adjustment"):
        assert f'"{word}"' not in text


def test_demo_highlights_are_rate_limited(monkeypatch):
    from apps.api.app import main

    monkeypatch.setattr(main, "consume_public_request", lambda key, window: 91)
    assert TestClient(app).get("/api/public/demo-highlights").status_code == 429


def test_demo_highlights_hidden_outside_demo_mode(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "false")
    assert TestClient(app).get("/api/public/demo-highlights").status_code == 404
