"""Real-world validation, market calibration and the Tekion connector."""

import random
import time

from fastapi.testclient import TestClient

from apps.api.app import calibration, realworld
from apps.api.app.adapters import tekion
from apps.api.app.domain import POLICY
from apps.api.app.main import _sign_session, app
from apps.api.app.pricing import battery_pricing


def manager(dealer):
    c = TestClient(app)
    c.cookies.set("bt_session", _sign_session({"dealer": dealer, "role": "manager", "expires_at": time.time() + 3600}))
    return c


def sales(n, per_point=150, seed=1):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        year = rng.choice([2020, 2021, 2022, 2023])
        miles = rng.randint(10000, 90000)
        health = rng.uniform(78, 99)
        age = 2026.4 - year - 0.5
        price = 42000 - 2600 * age - 350 * miles / 10000 + per_point * (health - 90) + rng.gauss(0, 600)
        rows.append({"sale_price": round(price), "sale_date": "2026-06-01", "year": year, "make": "Chevrolet",
                     "model": "Bolt EV" if i % 2 else "Bolt EUV", "odometer": miles, "battery_health": round(health, 1)})
    return rows


def test_real_world_check_covers_its_target_on_independent_tests():
    r = realworld.validation()
    assert r["cars"] == 2742
    assert 0.75 <= r["dashboard_to_independent"]["coverage"] <= 0.9
    assert r["dashboard_to_independent"]["mean_abs_error"] < 3
    assert r["ageing"]["ci95"][0] < r["ageing"]["loss_per_year"] < r["ageing"]["ci95"][1]
    assert r["source"]["licence"] == "CC BY 4.0"


def test_calibration_recovers_the_price_of_a_health_point():
    r = calibration.calibrate(sales(320))
    assert r["status"] == "calibrated"
    assert r["interval"][0] <= 150 <= r["interval"][1]
    assert abs(r["per_point"] - 150) < 25


def test_calibration_refuses_thin_or_flat_evidence():
    assert calibration.calibrate(sales(20))["status"] == "insufficient"
    thin = calibration.calibrate(sales(299))
    assert thin["status"] == "insufficient" and thin["reason"] == "299 of 300 measured sales needed"
    noisy = calibration.calibrate(sales(320, per_point=0, seed=7))
    assert noisy["status"] == "inconclusive" or noisy["interval"][0] < 40


def test_model_offsets_need_fifty_sales_of_that_model():
    rows = sales(320)
    for r in rows[:49]:
        r["model"] = "Bolt Rare"
    rows += [dict(r, model="Bolt Common") for r in sales(60, seed=3)]
    r = calibration.calibrate(rows)
    assert r["min_per_model"] == 50
    assert "Chevrolet Bolt Rare" not in r["models"]
    assert "Chevrolet Bolt Common" in r["models"]


def test_pricing_uses_the_market_rate_only_when_calibrated():
    v = {"make": "Chevrolet", "model": "Bolt EV", "year": 2023, "in_service": "2023-01-01", "pack": "original"}
    f = {"mean": [100, -2.3], "cov": [[9, 0], [0, 1]], "now": 3.9, "noise": 1.5}
    policy = dict(POLICY, pack_cost_per_kwh=108)
    market = {"status": "calibrated", "per_point": 150, "interval": [130, 170], "sales": 120, "method": calibration.METHOD}
    from datetime import date

    priced = battery_pricing(v, f, policy, date(2026, 11, 16), market)
    assert priced["per_point"] == 150 and priced["rate"] == "market" and priced["source"]["url"] is None
    fallback = battery_pricing(v, f, policy, date(2026, 11, 16), dict(market, status="inconclusive"))
    assert fallback["rate"] == "pack_cost" and fallback["per_point"] == round(65 * 108 / 100)


def test_export_columns_are_matched_loosely_and_bad_rows_reported():
    vehicles, problems = tekion.inventory_rows([
        {"Stock #": "T100", "VIN": "1G1FY6S05P4100001", "Model Year": "2023", "Make": "Chevrolet",
         "Model": "Bolt EV", "Odometer": "31,250", "ACV": "$21,400", "In-Service Date": "04/18/2023", "RO #": "RO-1"},
        {"VIN": "BAD", "Year": "2023", "Make": "Ford", "Model": "Mach-E", "Mileage": "1", "Price": "1"},
        {"VIN": "1G1FY6S05P4100002", "Make": "Ford"},
    ])
    assert vehicles == [{"vin": "1G1FY6S05P4100001", "stock": "T100", "year": 2023, "make": "Chevrolet",
                         "model": "Bolt EV", "miles": 31250, "in_service": "2023-04-18", "base": 21400, "ro": "RO-1"}]
    assert [p["row"] for p in problems] == [3, 4]
    deal = tekion.deal_rows([{"Sold Date": "2026-05-02", "Selling Price": "$24,900", "SOH": "91%", "Year": "2022",
                              "Make": "Hyundai", "Model": "Ioniq 5", "Mileage": "40000"}])[0]
    assert deal["sale_price"] == 24900 and deal["battery_health"] == 91 and deal["sale_date"] == "2026-05-02"


def test_apc_stays_off_without_partner_configuration(monkeypatch):
    for k in tekion.ENV:
        monkeypatch.delenv(k, raising=False)
    assert tekion.status()["mode"] == "exports"
    assert tekion.push({"schema": tekion.SCHEMA}) == {"delivered": False, "channel": "outbox", "reason": "APC not configured"}


def test_tekion_import_calibration_and_outbox_end_to_end():
    c = manager("tekion-test")
    inv = c.post("/api/integrations/tekion/inventory", json={"rows": [
        {"Stock": "T200", "VIN": "1G1FY6S05P4100003", "Year": "2023", "Make": "Chevrolet", "Model": "Bolt EV",
         "Odometer": "28000", "ACV": "22000"}]}).json()
    assert inv["created"] == 1
    again = c.post("/api/integrations/tekion/inventory", json={"rows": [
        {"Stock": "T200", "VIN": "1G1FY6S05P4100003", "Year": "2023", "Make": "Chevrolet", "Model": "Bolt EV",
         "Odometer": "29000", "ACV": "21500"}]}).json()
    assert again == dict(again, created=0, updated=1)
    v = c.get("/api/vehicles/tk-1g1fy6s05p4100003").json()
    assert v["miles"] == 29000 and v["provenance"] == "Tekion export"
    assert c.post("/api/vehicles/tk-1g1fy6s05p4100003/tekion/push").status_code == 422  # no reading yet

    deals = [{"Sale Price": r["sale_price"], "Sale Date": r["sale_date"], "Year": r["year"], "Make": r["make"],
              "Model": r["model"], "Odometer": r["odometer"], "Battery Health": r["battery_health"]} for r in sales(320)]
    assert c.get("/api/pricing/calibration").json() == dict(c.get("/api/pricing/calibration").json(), status="none", sales=0, min_sales=300)
    cal = c.post("/api/integrations/tekion/deals", json={"rows": deals, "filename": "deals.csv"}).json()
    assert cal["status"] == "calibrated" and c.get("/api/pricing/calibration").json()["sales"] == 320
    status = c.get("/api/integrations/tekion").json()
    assert status["imported_vehicles"] == 1 and status["calibration"]["status"] == "calibrated"
    assert c.post("/api/pricing/calibration/clear").json()["status"] == "none"

    demo = manager("demo")
    pushed = demo.post("/api/vehicles/1/tekion/push").json()
    assert pushed["channel"] == "outbox" and pushed["payload"]["schema"] == tekion.SCHEMA
    assert demo.get("/api/integrations/tekion").json()["outbox"][0]["id"] == pushed["id"]

    tech = TestClient(app)
    tech.post("/api/session", json={"role": "technician"})
    assert tech.post("/api/integrations/tekion/deals", json={"rows": []}).status_code == 403
