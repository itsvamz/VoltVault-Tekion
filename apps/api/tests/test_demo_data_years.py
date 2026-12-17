"""Every real car in the demo and sample data is one a US dealer could really own.

Years are US model years and packs are the sizes sold that year, within the years the demo
uses. Sources: docs/finals/DEMO_DATA_AUDIT.md."""

import csv
import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.app.main import app
from apps.api.app.store import SEMIFINAL_EXAMPLES
from scripts.sandbox import generate

ROOT = Path(__file__).resolve().parents[3]
SAMPLES = ROOT / "apps/web/public/samples"
US = {  # model: {model year: pack sizes in kWh, empty when the demo states none}
    "Bolt EV": {y: {60} if y < 2020 else {65} for y in range(2017, 2024)},
    "Bolt EUV": {2022: {65}, 2023: {65}},
    "Mustang Mach-E": {2021: {68, 88}, 2022: {70, 91}, 2023: {70, 72, 91}, 2024: {72, 91}, 2026: set()},
    "Ioniq 5": {2022: {58, 77.4}, 2023: {58, 77.4}, 2024: {58, 77.4}, 2026: set()},
    "EV6": {2022: {58, 77.4}, 2026: set()},
    "Leaf": {**{y: {40, 62} for y in range(2019, 2023)}, 2026: set()},
    "Kona Electric": {2021: {64}},
    "Equinox EV": {2026: set()},
}


def sold(model, year, kwh=None):
    years = US[model]
    return int(year) in years and (kwh is None or kwh in years[int(year)])


def test_the_rule_knows_the_impossible_cars():
    for model, year in (("Ioniq 5", 2019), ("Ioniq 5", 2021), ("Mustang Mach-E", 2019), ("Bolt EUV", 2024), ("Bolt EUV", 2021), ("Bolt EV", 2026), ("EV6", 2021)):
        assert not sold(model, year)
    assert not sold("Bolt EV", 2019, 65.0)


def test_demo_fleet():
    c = TestClient(app)
    c.post("/api/session", json={"role": "manager"})
    cars = c.get("/api/vehicles?limit=100").json()["items"]
    fleet = [v for v in cars if v["stock"].startswith(("EV-24", "EV-25"))]
    assert len(fleet) >= 26 + len(SEMIFINAL_EXAMPLES)
    assert [(v["stock"], v["year"], v["model"]) for v in fleet if not sold(v["model"], v["year"])] == []
    # A model year goes on sale the year before, at the earliest; Ford opened its 2024 Mach-E order book in November 2023.
    assert [v["stock"] for v in fleet if v.get("in_service") and int(v["in_service"][:4]) < v["year"] - 1] == []
    assert [v["stock"] for v in fleet if v["model"] == "Mustang Mach-E" and v["year"] == 2024 and (v.get("in_service") or "2024") < "2023-11"] == []
    # Stale evidence: no reading implies more miles than the car's own yearly pace allows.
    for v in (v for v in fleet if v.get("scenario") == "Stale evidence"):
        start = date.fromisoformat(v["in_service"])
        for r in v["readings"]:
            assert r["miles"] / (date.fromisoformat(r["date"]) - start).days * 365 < 20000, (v["stock"], r["date"])
        assert [r["miles"] for r in sorted(v["readings"], key=lambda r: r["date"])] == sorted(r["miles"] for r in v["readings"])


def sandbox_cars():
    for d in json.loads((ROOT / "data/sandbox/apc_sandbox.json").read_text())["dealers"]:
        yield from d["inventory"]
        yield from (e["data"] for e in d["events"] if e["eventType"] == "inventory.updated")
        yield from (r["vehicle"] for r in d["repair_orders"])
        for deal in d["deals"]:
            yield deal["vehicle"]
            if "tradeIn" in deal:
                yield deal["tradeIn"]
    feed = json.loads((ROOT / "apps/api/app/data/tekion_sample_feed.json").read_text())
    yield from feed["inventory"]


def test_tekion_sandbox_and_sample_feed():
    cars = [v for v in sandbox_cars() if v["fuelType"] == "ELECTRIC"]
    assert len(cars) > 100
    assert [v for v in cars if not sold(v["model"], v["year"], v.get("batteryCapacityKwh"))] == []


def test_a_makers_own_tool_only_tests_its_own_cars():
    for d in json.loads((ROOT / "data/sandbox/apc_sandbox.json").read_text())["dealers"]:
        for r in d["repair_orders"]:
            for report in r["diagnosticReports"]:
                make = r["vehicle"]["make"]
                assert generate.MAKER_TOOL.get(report["tool"], make) == make, r["repairOrderId"]
            for name, tool in generate.TOOLS:
                if tool in generate.MAKER_TOOL and name in r["technicianNotes"]:
                    assert generate.MAKER_TOOL[tool] == r["vehicle"]["make"], r["repairOrderId"]


@pytest.mark.parametrize("path", [
    SAMPLES / "tekion-inventory-sample.csv", SAMPLES / "tekion-closed-deals-sample.csv",
    ROOT / "data/sandbox/tekion_export_sample.csv", ROOT / "apps/api/app/data/tekion_export_sample.csv",
], ids=lambda p: p.name + " in " + p.parent.name)
def test_downloadable_samples(path):
    rows = list(csv.DictReader(path.open()))
    assert rows and [r for r in rows if not sold(r["Model"], r["Year"])] == []
