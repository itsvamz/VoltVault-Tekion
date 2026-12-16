"""Model P (Turn 8): hedonic trade-in value. Every dataset here is synthetic and is used
to test the maths and the pipeline, never reported as performance (CLAUDE.md rule 10)."""

import json
import math
import random
import time
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from apps.api.app.domain import POLICY
from apps.api.app.main import _sign_session, app
from apps.api.app.ml import hedonic as H
from apps.api.app.ml import model_p, trade_ins
from apps.api.app.platform import dealers, governance, pull, schema, worker
from apps.api.app.pricing import battery_pricing
from apps.apc_sandbox import main as sbx
from scripts.ml import evaluate_model_p as E
from scripts.ml.train_model_p import synthetic_rows
from scripts.sandbox import generate as gen

FIXTURE = Path(__file__).with_name("fixtures") / "model_p_parity.json"
TRUE_EFFECT = 0.012


def _fit_health(rows, health=None, weights=None):
    spec = dict(H.spec_for(rows, rows), health_by_model=[])
    f = H.wls(H.design(rows, spec, health), [math.log(r["acv"]) for r in rows], weights)
    return f["beta"][H.names(spec).index("health")], spec


def test_coefficient_recovery_on_a_known_effect():
    b, _ = _fit_health(synthetic_rows(n=400, health_effect=TRUE_EFFECT))
    assert b == pytest.approx(TRUE_EFFECT, abs=0.0015)


def test_wls_matches_the_closed_form_and_flags_a_rank_deficient_design():
    X = [[1.0, float(i), float(i % 3)] for i in range(12)]
    y = [2.0 + 0.5 * x[1] - 1.0 * x[2] for x in X]
    f = H.wls(X, y)
    assert f["beta"] == pytest.approx([2.0, 0.5, -1.0], abs=1e-9)
    assert H.wls([[1.0, x[1], 2 * x[1]] for x in X], y) is None


def test_eiv_correction_moves_the_estimate_toward_the_truth():
    rows = synthetic_rows(n=600, seed=3, health_effect=TRUE_EFFECT)
    rng = random.Random(4)
    noisy = []
    for r in rows:
        sd = 4.0 if rng.random() < 0.6 else 1.0
        noisy.append(dict(r, health=r["health"] + rng.gauss(0, sd), health_sd=sd))
    naive, spec = _fit_health(noisy)
    corrected, info = H.regression_calibration(noisy, spec)
    fixed, _ = _fit_health(noisy, corrected)
    assert info["applied"] and naive < TRUE_EFFECT  # classical error attenuates
    assert abs(fixed - TRUE_EFFECT) < abs(naive - TRUE_EFFECT)


def test_ipw_weights_sum_to_the_measured_count_and_favour_rarely_measured_cars():
    rows = synthetic_rows(n=300, seed=5)
    for r in rows:  # older cars are measured less often
        r["measured"] = r["age_years"] < 4 or r["trade_id"].endswith(("0", "5"))
    w, p, _ = H.ipw_weights(rows)
    measured = [r for r in rows if r["measured"]]
    assert len(w) == len(measured) and sum(w) == pytest.approx(len(measured))
    old = [wi for wi, r in zip(w, measured) if r["age_years"] >= 4]
    young = [wi for wi, r in zip(w, measured) if r["age_years"] < 4]
    assert sum(old) / len(old) > sum(young) / len(young)


def test_time_split_holds_out_the_latest_months_without_leakage():
    rows = synthetic_rows(n=200, seed=6)
    rows.append(dict(rows[0], trade_id="again", date="2026-06-20"))  # the same car, traded again late
    train, test = H.time_split(rows, 3)
    assert max(r["date"] for r in train) < min(r["date"] for r in test)
    assert rows[0]["vin"] not in {r["vin"] for r in train}
    with pytest.raises(H.Leakage):
        H.check_no_leakage(test[:3], train[:3])
    with pytest.raises(H.Leakage):
        H.check_no_leakage([dict(train[0], date="2020-01-01")], [dict(train[0], date="2026-01-01")])


def test_threshold_gating_counts_real_measured_trade_ins_only():
    rows = [dict(r, synthetic=False, model="Nissan Leaf" if i < 60 else "Kia Niro EV") for i, r in enumerate(synthetic_rows(n=299))]
    g = H.gate(rows + [dict(rows[0], synthetic=True)] * 50 + [dict(rows[0], measured=False)] * 10)
    assert g["measured_trade_ins"] == 299 and not g["pooled_ready"]
    assert g["label"] == "Model P: 299 of 300 measured trade-ins"
    g = H.gate(rows + [rows[0]])
    assert g["pooled_ready"] and g["models_with_own_effect"] == ["Kia Niro EV", "Nissan Leaf"]
    assert H.gate([dict(r, model="Kia Niro EV") for r in rows[:49]])["models_with_own_effect"] == []


def test_json_serving_matches_statsmodels_on_the_fixture():
    f = json.loads(FIXTURE.read_text())
    assert f["synthetic"] is True
    for r, expected in zip(f["rows"], f["statsmodels_predictions"]):
        assert model_p.predict(f["params"], r) == pytest.approx(expected, rel=1e-9)


def test_offer_range_widens_and_discounts_when_health_is_estimated():
    p = json.loads(FIXTURE.read_text())["params"]
    r = json.loads(FIXTURE.read_text())["rows"][0]
    measured = model_p.offer(p, r, health_sd=1.0, measured=True)
    estimated = model_p.offer(p, r, health_sd=5.0, measured=False)
    assert measured["discount"] == 0 and estimated["discount"] > 0
    assert estimated["range_90"][0] < measured["range_90"][0] and estimated["range_90"][1] > measured["range_90"][1]
    assert measured["per_point"] == round(measured["value"] * p["beta"][p["names"].index("health")])


# --- data: clean tables to trade-in rows -----------------------------------------------


def _deal(**kw):
    return dict({"dealer_id": "d", "deal_id": "t1", "vin": "NEW1", "date": "2026-10-01", "deal_type": "retail",
                 "trade_vin": "OLD1", "trade_acv": 18000.0, "recon_cost": 600.0, "trade_odometer_km": 64374.0,
                 "trade_year": 2021, "trade_make": "Chevrolet", "trade_model": "Bolt EV", "synthetic": 0}, **kw)


def test_assemble_joins_reading_window_model_h_fallback_and_disposal():
    deals = [_deal(), _deal(deal_id="t2", trade_vin="OLD2", trade_acv=15000.0),
             {"dealer_id": "d", "deal_id": "s1", "vin": "OLD1", "date": "2026-10-20", "deal_type": "wholesale", "sale_price": 17500.0, "synthetic": 0},
             {"dealer_id": "d", "deal_id": "s2", "vin": "OLD2", "date": "2026-10-25", "deal_type": "retail", "sale_price": 19000.0, "synthetic": 0}]
    readings = [{"dealer_id": "d", "vin": "OLD1", "date": "2026-09-01", "value": 91.0, "method": "measured_capacity", "state": "confirmed", "measurement": "health", "synthetic": 0},
                {"dealer_id": "d", "vin": "OLD2", "date": "2026-01-01", "value": 95.0, "method": "measured_capacity", "state": "confirmed", "measurement": "health", "synthetic": 0},
                {"dealer_id": "d", "vin": "OLD2", "date": "2026-09-30", "value": 60.0, "method": "measured_capacity", "state": "candidate", "measurement": "health", "synthetic": 0}]
    rows, skipped = trade_ins.assemble(deals, [], readings, [])
    one, two = rows
    assert not skipped and one["measured"] and one["health"] == 91.0 and one["health_sd"] == trade_ins.TOOL_SD
    assert one["wholesale_price"] == 17500.0 and one["retail_minus_recon"] is None and one["miles"] == 40000
    # OLD2: its confirmed reading is outside the 90-day window and the near one is unconfirmed.
    assert not two["measured"] and two["health_source"] == "model_h" and two["health_sd"] > 1
    assert two["retail_minus_recon"] == 19000.0 - 600.0 and two["model"] == "Chevrolet Bolt EV"


@pytest.fixture
def sandbox(monkeypatch):
    data = gen.generate(dealers=[("p-sbx", "Sandbox P", "America/Chicago")])
    sbx.state.reset(data)
    sbx.state.sleep = lambda s: None
    sbx.state.rate_limit = 1000
    monkeypatch.setenv("TEKION_APC_BASE_URL", "http://sandbox")
    monkeypatch.setenv("TEKION_APC_CLIENT_ID", "voltvault-sandbox")
    monkeypatch.setenv("TEKION_APC_CLIENT_SECRET", "sandbox-secret")
    yield TestClient(sbx.app, base_url="http://sandbox")
    sbx.state.reset()
    governance.delete_dealer("p-sbx", "test") if dealers.get("p-sbx") else None


def test_pipeline_runs_on_sandbox_deals_and_synthetic_never_counts(sandbox):
    dealers.connect("p-sbx", timezone="America/Chicago")
    governance.grant("p-sbx", "pooled_training", "2026-12-01")
    pull.pull("p-sbx", client=sandbox, sleep=lambda s: None, page_size=50)
    while worker.drain("p-sbx")["processed"]:
        pass
    rows, skipped = trade_ins.load()
    mine = [r for r in rows if r["dealer"] == "p-sbx"]
    assert mine and all(r["synthetic"] for r in mine) and not [s for s in skipped if s["deal_id"].startswith("p-sbx")]
    assert {r["health_source"] for r in mine} <= {"reading", "model_h"} and all(r["acv"] > 0 for r in mine)
    assert any(r["wholesale_price"] or r["retail_minus_recon"] for r in mine)
    progress = trade_ins.progress()
    assert progress["synthetic_trade_ins"] >= len(mine) and progress["measured_trade_ins"] == H.gate([r for r in rows if not r["synthetic"]])["measured_trade_ins"]
    report = E.evaluate({"rows": [r for r in rows if not r["synthetic"]]})
    assert report["status"] == "not_evaluated" and "of 300 measured trade-ins" in report["reason"]


def test_migration_adds_the_new_deal_columns_to_an_old_table(tmp_path):
    old = create_engine(f"sqlite:///{tmp_path}/old.db")
    with old.begin() as c:
        c.execute(text("CREATE TABLE deals (deal_id VARCHAR(80), dealer_id VARCHAR(40), trade_acv REAL)"))
        schema._add_columns(c)
        schema._add_columns(c)  # idempotent
    cols = {col["name"] for col in inspect(old).get_columns("deals")}
    assert set(schema.ADDED["deals"]) <= cols


def _manager(dealer):
    c = TestClient(app)
    c.cookies.set("bt_session", _sign_session({"dealer": dealer, "role": "manager", "expires_at": time.time() + 3600}))
    return c


def test_csv_deal_import_keeps_the_trade_in_columns():
    c = _manager("p-csv")
    r = c.post("/api/integrations/tekion/deals", json={"filename": "deals.csv", "rows": [{
        "Deal ID": "D-1", "Sale Date": "2026-11-02", "Sale Price": "41000", "VIN": "1G1FY6S00N4100001",
        "Year": "2026", "Make": "Chevrolet", "Model": "Equinox EV", "Deal Type": "Retail",
        "Trade VIN": "1G1FY6S08M4100002", "Trade ACV": "17250", "Trade Allowance": "18000",
        "Recon Cost": "650", "Trade Odometer": "31000"}]})
    assert r.status_code == 200, r.text
    with schema.scoped("p-csv", write=False) as conn:
        row = dict(conn.execute(text("SELECT * FROM deals WHERE dealer_id='p-csv'")).one()._mapping)
    assert row["trade_vin"] == "1G1FY6S08M4100002" and row["trade_acv"] == 17250 and row["trade_allowance"] == 18000
    assert row["recon_cost"] == 650 and row["trade_odometer_km"] == pytest.approx(31000 * 1.609344, abs=0.1)
    governance.delete_dealer("p-csv", "test")


# --- wiring ------------------------------------------------------------------------------


def _fit_for_pricing():
    return {"mean": (95.0, -2.0), "cov": [[1.0, 0.0], [0.0, 0.25]], "now": 3.0, "noise": 1.5, "prior": None}


def test_pricing_uses_model_p_only_when_in_use_and_says_why():
    vehicle = {"make": "Chevrolet", "model": "Bolt EV", "year": 2022, "miles": 30000}
    rule = battery_pricing(vehicle, _fit_for_pricing(), POLICY, date(2026, 12, 1),
                           price_model=model_p.status_line({"status": "insufficient_data", "as_of": "2026-12-15", "reason": "it needs more measured trade-ins",
                                                           "gate": {"label": "Model P: 0 of 300 measured trade-ins", "measured_trade_ins": 0, "min_pooled": 300}}))
    assert rule["rate"] != "model_p" and rule["price_model"]["applied"] == "rule"
    assert rule["price_model"]["reason"].startswith("Model P: 0 of 300 measured trade-ins")
    params = json.loads(FIXTURE.read_text())["params"]
    params = dict(params, gate={"measured_trade_ins": 412})
    used = battery_pricing(vehicle, _fit_for_pricing(), POLICY, date(2026, 12, 1), model_p=params)
    r = model_p.row(vehicle, date(2026, 12, 1), 95.0 - 2.0 * 3.0)
    assert used["rate"] == "model_p" and used["price_model"]["applied"] == "model_p"
    assert used["per_point"] == round(model_p.value_per_point(params, r)) and "412 measured trade-ins" in used["per_point_basis"]


def test_desk_status_and_tekion_card_show_the_rule_and_the_progress():
    c = _manager("demo")
    tekion = c.get("/api/integrations/tekion").json()["model_p"]
    assert tekion["progress"]["label"].startswith("Model P: ") and tekion["progress"]["min_pooled"] == 300
    assert tekion["applied"]["applied"] == "rule"
    stored = model_p.load()
    assert tekion["last_report"]["status"] == stored["status"] and tekion["last_report"]["as_of"] == stored["as_of"]
    priced = [p for p in (c.get(f"/api/vehicles/{i}").json()["recommendation"].get("pricing") for i in range(1, 8)) if p]
    assert priced, "some demo vehicle is priced"
    for pricing in priced:
        assert pricing["price_model"] == model_p.status_line(stored)
        assert pricing["price_model"]["reason"].startswith(stored["gate"]["label"])


def test_shipped_parameters_match_the_report_and_carry_no_coefficients_until_in_use():
    stored = model_p.load()
    report = json.loads((Path(E.ROOT) / "docs/ml/reports/model_p.json").read_text())
    assert stored["gate"] == report["gate"] and stored["synthetic"] is False and report["synthetic"] is False
    if stored["status"] != "in_use":
        assert "beta" not in stored and not model_p.in_use(stored)


def test_synthetic_rows_never_write_reports_or_app_parameters(tmp_path):
    data = tmp_path / "t.json"
    data.write_text(json.dumps({"rows": [], "synthetic": True}))
    import sys

    argv = sys.argv
    try:
        sys.argv = ["evaluate_model_p", "--data", str(data), "--out", str(E.REPORT)]
        with pytest.raises(SystemExit, match="synthetic"):
            E.main()
    finally:
        sys.argv = argv
