"""Drift monitoring for Model H (Turn 4.6)."""

from fastapi.testclient import TestClient

from apps.api.app import health_model
from apps.api.app.main import app
from apps.api.app.ml import drift as D

client = TestClient(app)
CAR = {"id": "v", "year": 2022, "in_service": "2022-01-01", "pack": "original", "make": "Chevrolet", "model": "Bolt EV"}


def diag(value, i=0, source="Independent test", **kw):
    return {"id": f"r{i}", "vehicle": "v", "state": "confirmed", "measurement": "health", "basis": "usable capacity",
            "source": source, "method": "Measured usable energy", "pack": "original", "date": f"2026-0{1 + i % 9}-15", "miles": 20000, "value": value, **kw}


def expected():
    from datetime import date

    return health_model.estimate(D._age(CAR, date(2026, 1, 15)), 20000, CAR)


def test_on_target_readings_raise_no_alert():
    e = expected()
    r = D.drift([CAR], [diag(e["estimate"], i) for i in range(5)])
    assert r["status"] == "ok" and r["alerts"] == []
    assert r["readings"] == 5 and r["coverage"] == 1.0
    assert "5 real confirmed tests so far" in r["note"]
    assert r["headline"] == "Monitoring ready: 5 of 200 real battery tests"
    assert r["pipeline_test"] is None


def test_low_coverage_and_rising_error_alert():
    e = expected()
    far = e["interval"][0] - 6
    r = D.drift([CAR], [diag(far, i) for i in range(4)])
    assert r["status"] == "alert"
    assert any("Coverage" in a for a in r["alerts"]) and any("Average error" in a for a in r["alerts"])
    assert r["thresholds"]["max_error"] == round(D.reference()["mean_abs_error"] * 1.2, 2)


def test_only_confirmed_independent_tests_on_the_original_pack_count():
    e = expected()
    ignored = [
        diag(e["estimate"], 1, source="OEM dashboard"),
        diag(e["estimate"], 2, state="draft"),
        diag(e["estimate"], 3, pack="replacement"),
        diag(e["estimate"], 4, measurement="charge"),
        diag(e["estimate"], 5, source="OEM diagnostic tool", method="BMS capacity estimate"),
        diag(e["estimate"], 6, method="BMS capacity estimate"),
        diag(e["estimate"], 7, method="unknown"),
    ]
    r = D.drift([CAR], ignored)
    assert r["readings"] == 0 and r["status"] == "no_data"


def test_window_keeps_the_latest_200():
    e = expected()
    rows = [dict(diag(e["estimate"], 0), id=f"x{i}", date=f"2025-{1 + i % 12:02d}-{1 + i % 28:02d}") for i in range(250)]
    assert D.drift([CAR], rows)["readings"] == 200


def test_synthetic_readings_never_count_or_alert():
    e = expected()
    far = e["interval"][0] - 6
    demo_car = dict(CAR, id="d", vin="DEMO0000000000001", provenance="Demo fixture")
    synthetic = [
        diag(far, 1, provenance="Demo fixture"),
        diag(far, 2, provenance="demo fixture"),
        diag(far, 3, synthetic=True),
        diag(far, 4, actor="Demo technician"),
        dict(diag(far, 5), vehicle="d"),
    ]
    r = D.drift([CAR, demo_car], synthetic)
    assert r["readings"] == 0 and r["status"] == "no_data"
    assert r["coverage"] is None and r["alerts"] == []
    assert r["headline"] == "Monitoring ready: 0 of 200 real battery tests"
    assert "no coverage figure and no alert" in r["note"]
    p = r["pipeline_test"]
    assert p["readings"] == 5 and p["would_flag"] and "not model performance" in p["note"]


def test_real_and_synthetic_readings_are_kept_apart():
    e = expected()
    real = [diag(e["estimate"], i, provenance="Dealer-entered observation") for i in range(3)]
    fake = [diag(e["interval"][0] - 6, 10 + i, provenance="Demo fixture") for i in range(4)]
    r = D.drift([CAR], real + fake)
    assert r["readings"] == 3 and r["coverage"] == 1.0 and r["status"] == "ok"
    assert r["pipeline_test"]["readings"] == 4 and r["pipeline_test"]["coverage"] == 0.0


def test_endpoint_is_manager_only_and_demo_store_has_no_real_tests():
    client.post("/api/session", json={"role": "sales"})
    assert client.get("/api/ml/drift").status_code == 403
    client.post("/api/session", json={"role": "manager"})
    r = client.get("/api/ml/drift").json()
    assert r["readings"] == 0 and r["alerts"] == [] and r["coverage"] is None
    assert r["headline"] == "Monitoring ready: 0 of 200 real battery tests"
    assert r["reference"]["label"].startswith("549 held-out cars from Czechia, Slovakia and Poland")
    assert r["pipeline_test"]["readings"] > 0
    assert "not model performance" in r["pipeline_test"]["note"]


def test_nightly_job_runs_drift_and_flags_alerts(monkeypatch, tmp_path):
    from scripts.ml import nightly

    monkeypatch.setattr(nightly, "OUT", tmp_path)
    client.post("/api/session", json={"role": "manager"})  # make sure the demo store is seeded
    code = nightly.main(["--skip-eval"])
    written = list(tmp_path.glob("nightly-*.json"))
    assert len(written) == 1
    import json

    body = json.loads(written[0].read_text())
    assert "demo" in body["drift"] and "evaluation" not in body
    assert body["drift"]["demo"]["alerts"] == []  # the demo store holds synthetic readings only
    assert code == 0
