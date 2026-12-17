"""Tekion rows in the training database (data plan step 2). Every car and dealer is made up."""

import json
import os

import pytest

from apps.api.app import store
from apps.api.app.ml import trade_ins
from apps.api.app.platform import dealers, governance, schema
from scripts.ml import datasets, db, locked_test, pipeline
from scripts.ml.sources import tekion

US, EU = "America/Chicago", "Europe/Berlin"
VINS = [f"SBX9EV000000009{i:02d}" for i in range(4)]


def tables(real=True):
    """Two US dealers and one in Germany. Dealer b saw car 0 too, and dealer c tested car 2."""
    s = 0 if real else 1
    car = {"year": 2021, "make": "Chevrolet", "model": "Bolt EV", "in_service": "2021-03-01", "pack_kwh": 65.0, "synthetic": s}
    test = {"state": "confirmed", "measurement": "health", "method": "measured_capacity", "pack": "unknown", "repair_order_id": None, "synthetic": s}
    deal = {"deal_type": "retail", "vin": "NEW", "trade_acv": 18000.0, "trade_odometer_km": 60000.0, "recon_cost": None, "trade_allowance": None, "synthetic": s}
    return {
        "vehicles": [{"dealer_id": d, "vin": v, **car} for d, v in (("a", VINS[0]), ("b", VINS[0]), ("a", VINS[1]), ("c", VINS[2]))],
        "battery_readings": [
            {"id": "1", "dealer_id": "a", "vin": VINS[0], "date": "2026-01-10", "value": 91.0, **test},
            {"id": "2", "dealer_id": "a", "vin": VINS[1], "date": "2026-02-10", "value": 88.0, **test, "method": "bms_estimate"},
            {"id": "3", "dealer_id": "c", "vin": VINS[2], "date": "2026-03-10", "value": 86.0, **test},
        ],
        "service_visits": [],
        "odometer_events": [{"dealer_id": d, "vin": v, "date": "2026-01-05", "km": 50000.0} for d, v in (("b", VINS[0]), ("c", VINS[2]))],
        "deals": [
            {"dealer_id": "a", "deal_id": "D-100", "trade_vin": VINS[0], "date": "2026-02-01", **deal},
            {"dealer_id": "a", "deal_id": "D-101", "trade_vin": "1FTPETR0L00000001", "trade_year": 2019, "trade_make": "Ford", "trade_model": "F-150", "date": "2026-02-02", **deal},
            {"dealer_id": "c", "deal_id": "D-300", "trade_vin": VINS[2], "date": "2026-03-20", **deal},
        ],
    }


ZONES = {"a": US, "b": US, "c": EU}
LOCKED = {"status": "locked", "car_ids": []}


def test_a_petrol_car_traded_in_for_an_ev_is_not_a_price_example():
    t = tables()
    rows, skipped = trade_ins.assemble(t["deals"], t["vehicles"], t["battery_readings"], [], [])
    assert {r["trade_id"] for r in rows} == {"D-100", "D-300"}
    assert [(s["deal_id"], s["reason"]) for s in skipped] == [("D-101", "The trade-in is not on record as an electric car")]


def test_rows_pass_the_shared_contract_and_carry_no_vin_dealer_or_deal_id():
    t = tables()
    health, _ = tekion.health_rows(t, ZONES, LOCKED)
    price, rejects = tekion.price_rows(t, ZONES)
    for table, rows in (("health_test", health), ("price_example", price)):
        assert pipeline.validate(table, rows)[1] == []
    # Car 1 has only a BMS value, so it is not a label.
    assert sorted(r["measured_health"] for r in health) == [86.0, 91.0]
    assert [(r["price"], r["health"], r["health_method"]) for r in price] == [(18000.0, 91.0, "measured_capacity")]
    assert sorted(why.split(":")[0] for _, why in rejects) == ["Currency unknown", "The trade-in is not on record as an electric car"]
    text = json.dumps([health, price, rejects], default=str)
    for secret in (*VINS, "D-100", "D-101", "D-300", "1FTPETR0L00000001"):
        assert secret not in text
    assert all(len(k) == 16 for r in health + price for k in r["extra"]["dealers"])


def test_a_row_names_every_dealer_it_was_made_from():
    health, _ = tekion.health_rows(tables(), ZONES, LOCKED)
    [car] = [r for r in health if r["measured_health"] == 91.0]
    assert car["odometer_km"] == 50000.0  # only dealer b knew it
    assert car["extra"]["dealers"] == sorted([tekion.dealer_key("a"), tekion.dealer_key("b")])


def test_cars_kept_for_the_locked_test_and_synthetic_cars_stay_out():
    filling = {"status": "filling", "car_ids": []}
    assert [r["country"] for r in tekion.health_rows(tables(), ZONES, filling)[0]] == [None]  # only the German test
    assert tekion.health_rows(tables(real=False), ZONES, LOCKED)[0] == []
    assert tekion.price_rows(tables(real=False), ZONES) == ([], [])


def test_refuses_the_local_key_a_missing_address_and_github(monkeypatch):
    monkeypatch.delenv("CAR_KEY_SECRET", raising=False)
    monkeypatch.setattr(tekion, "read", lambda: (tables(), ZONES))
    with pytest.raises(SystemExit, match="CAR_KEY_SECRET"):
        tekion.collect()
    monkeypatch.undo()
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="DATABASE_URL"):
        tekion.read()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(SystemExit, match="never runs on GitHub"):
        pipeline.tekion()


def test_only_consented_dealers_are_read(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.getenv("DATABASE_URL") or "set by conftest")
    store.migrate()
    schema.migrate()
    for d in ("p-yes", "p-no"):
        dealers.connect(d, timezone=US)
    governance.grant("p-yes", "pooled_training", "2026-12-01")
    try:
        assert "p-yes" in tekion.read()[1] and "p-no" not in tekion.read()[1]
        governance.revoke("p-yes", "pooled_training")
        assert "p-yes" not in tekion.read()[1]
    finally:
        for d in ("p-yes", "p-no"):
            governance.delete_dealer(d, "test")


@pytest.mark.skipif(not os.getenv("ML_TEST_DATABASE_URL"), reason="needs a throwaway PostgreSQL in ML_TEST_DATABASE_URL")
def test_withdrawn_consent_deletes_rows_and_marks_versions(monkeypatch):
    """Rolled back at the end. Never point this at the real training database."""
    from sqlalchemy import text

    monkeypatch.setenv("ML_DATABASE_URL", os.environ["ML_TEST_DATABASE_URL"])
    monkeypatch.setenv("CAR_KEY_SECRET", "test only")
    monkeypatch.setattr(locked_test, "read", lambda: LOCKED)
    db.migrate()

    def load(c, zones, **kw):
        t = {k: [r for r in rows if r["dealer_id"] in zones] for k, rows in tables().items()}
        monkeypatch.setattr(tekion, "read", lambda: (t, zones))
        parts, allowed, _ = tekion.collect()
        pipeline.load_tekion(c, parts, allowed, **kw)

    def count(c, table):
        return c.execute(text(f"SELECT count(*) FROM ml.{table} WHERE source LIKE 'tekion%'")).scalar()

    with db.engine().connect() as c:
        t = c.begin()
        assert datasets.build(c, "health-tekion") == (None, 0, False)
        load(c, ZONES)
        assert (count(c, "health_test"), count(c, "price_example")) == (2, 1)
        first, n, _ = datasets.build(c, "health-tekion")
        assert n == 2
        consent = c.execute(text("SELECT consent FROM ml.dataset_version WHERE id = :v"), {"v": first}).scalar()
        assert consent["dealers"] == sorted(tekion.dealer_key(d) for d in "abc")
        prices, _, _ = datasets.build(c, "trade-ins")

        # Dealer b leaves. It gave car 0 its mileage, so that row goes, although dealer a tested it.
        load(c, {"a": US, "c": EU})
        state = dict(c.execute(text("SELECT id, status FROM ml.dataset_version WHERE id IN (:a, :b)"), {"a": first, "b": prices}).all())
        assert state == {first: "withdrawn", prices: "ready"}
        with pytest.raises(SystemExit):
            datasets.current(c, "health-tekion")
        second, _, _ = datasets.build(c, "health-tekion")
        assert second != first and datasets.current(c, "health-tekion") == second

        # Dealer b signs again: the first version holds its rows again and is current.
        load(c, ZONES)
        assert datasets.build(c, "health-tekion") == (first, 2, True) and datasets.current(c, "health-tekion") == first
        assert datasets.build(c, "health-tekion") == (first, 2, False)

        # A wrong app database or key looks like everyone leaving at once.
        with pytest.raises(SystemExit, match="nothing was changed"):
            load(c, {})
        assert count(c, "health_test") >= 2
        load(c, {}, confirm=True)
        assert (count(c, "health_test"), count(c, "price_example")) == (0, 0)
        assert datasets.build(c, "health-tekion") == (None, 0, False)
        t.rollback()
