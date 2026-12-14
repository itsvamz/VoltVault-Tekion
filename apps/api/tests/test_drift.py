"""Drift monitoring for Model H (Turn 4.6)."""

from fastapi.testclient import TestClient

from apps.api.app import health_model
from apps.api.app.main import app
from apps.api.app.ml import drift as D

client = TestClient(app)
CAR = {"id": "v", "year": 2022, "in_service": "2022-01-01", "pack": "original", "make": "Chevrolet", "model": "Bolt EV"}


def diag(value, i=0, source="OEM diagnostic tool", **kw):
    return {"id": f"r{i}", "vehicle": "v", "state": "confirmed", "measurement": "health", "basis": "usable capacity",
            "source": source, "pack": "original", "date": f"2026-0{1 + i % 9}-15", "miles": 20000, "value": value, **kw}


def expected():
    from datetime import date

    return health_model.estimate(D._age(CAR, date(2026, 1, 15)), 20000, CAR)


def test_on_target_readings_raise_no_alert():
    e = expected()
    r = D.drift([CAR], [diag(e["estimate"], i) for i in range(5)], synthetic=False)
    assert r["status"] == "ok" and r["alerts"] == []
    assert r["readings"] == 5 and r["coverage"] == 1.0
    assert "5 confirmed tests so far" in r["note"]


def test_low_coverage_and_rising_error_alert():
    e = expected()
    far = e["interval"][0] - 6
    r = D.drift([CAR], [diag(far, i) for i in range(4)], synthetic=False)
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
    ]
    r = D.drift([CAR], ignored, synthetic=False)
    assert r["readings"] == 0 and r["status"] == "no_data"


def test_window_keeps_the_latest_200():
    e = expected()
    rows = [dict(diag(e["estimate"], 0), id=f"x{i}", date=f"2025-{1 + i % 12:02d}-{1 + i % 28:02d}") for i in range(250)]
    assert D.drift([CAR], rows, synthetic=False)["readings"] == 200


def test_endpoint_is_manager_only_and_labels_synthetic_demo_data():
    client.post("/api/session", json={"role": "sales"})
    assert client.get("/api/ml/drift").status_code == 403
    client.post("/api/session", json={"role": "manager"})
    r = client.get("/api/ml/drift").json()
    assert r["synthetic"] is True and "not model performance" in r["note"]
    assert r["reference"]["label"].startswith("549 held-out cars from Czechia, Slovakia and Poland")
    assert r["readings"] > 0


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
    assert code == (1 if any(r["alerts"] for r in body["drift"].values()) else 0)
