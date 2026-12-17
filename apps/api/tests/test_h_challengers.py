"""Model H challengers, reading correction by group, Tekion service tests and the locked
US test (Turn 9). Fixtures are short fits on real Zenodo rows written by the training
scripts; they test serving, never performance. Platform rows here are test data."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from apps.api.app.ml import h_challengers as C
from apps.api.app.measurement import car_key
from apps.api.app.ml import service_tests
from apps.api.app.ml.model_l import predict_trees
from apps.api.app.platform import dealers, governance, schema, worker
from scripts.ml import export_service_tests, locked_test

FIXTURES = Path(__file__).with_name("fixtures")
REPORTS = Path(__file__).resolve().parents[3] / "docs/ml/reports"


def _fixture(name):
    return json.loads((FIXTURES / name).read_text())


# --- quantile LightGBM ------------------------------------------------------------------


def test_tree_walker_matches_lightgbm_on_every_probe_car():
    f = _fixture("h_lgbm_parity.json")
    for model, expected in zip(f["models"], f["lightgbm"]):
        for x, want in zip(f["probe"], expected):
            assert model["base"] + predict_trees(model, x) == pytest.approx(want, abs=1e-9)


def test_quantile_trees_are_monotonic_in_age_odometer_and_reading():
    f = _fixture("h_lgbm_parity.json")
    assert f["constraints"] == [-1, -1, 0, 0, 1]
    for model in f["models"]:
        for x in f["probe"]:
            for i, sign in ((0, -1), (1, -1), (4, 1)):
                values = []
                for step in range(25):
                    z = list(x)
                    z[i] = x[i] * 0.2 + step * (0.6 if i < 2 else 1.5) + (0 if i < 2 else 70)
                    values.append(model["base"] + predict_trees(model, z))
                diffs = [b - a for a, b in zip(values, values[1:])]
                assert all(sign * d >= -1e-9 for d in diffs), (i, diffs)


def test_lgbm_band_sorts_crossed_quantiles_and_widens_per_age_group():
    flat = {"tree_info": []}
    params = {"models": [dict(flat, base=92.0), dict(flat, base=90.0), dict(flat, base=88.0)], "conformal": [0.5, 1, 1, 1, 3]}
    assert C.lgbm_band(params, [1.0, 1, 1, 2024]) == (87.5, 90.0, 92.5)
    assert C.lgbm_band(params, [8.0, 1, 1, 2017]) == (85.0, 90.0, 95.0)


# --- hierarchical Bayesian --------------------------------------------------------------


def test_posterior_json_serving_matches_pymc_on_the_fixture():
    f = _fixture("h_bayes_parity.json")
    for p, mean, sd in zip(f["probe"], f["pymc_mean"], f["pymc_predictive_sd"]):
        lo, mid, hi = C.bayes_band(f["params"], p["x"], p["group"])
        assert mid == pytest.approx(mean, rel=1e-9)
        assert (hi - lo) / (2 * C.Z80) == pytest.approx(sd, rel=1e-6)


def test_an_unseen_band_borrows_its_powertrain_with_a_wider_range():
    f = _fixture("h_bayes_parity.json")
    x = f["probe"][0]["x"]
    seen = C.bayes_band(f["params"], x, f["probe"][0]["group"])
    unseen = C.bayes_band(f["params"], x, "BEV:9")
    assert unseen == C.bayes_band(f["params"], x, "BEV:new")
    assert unseen[2] - unseen[0] >= seen[2] - seen[0]


# --- reading correction by group --------------------------------------------------------


def test_group_reading_fusion_is_model_ls_kalman_update_and_falls_back_to_pooled():
    from scripts import train_health_model as T

    assert C.fuse(90, 2.0, 92, -0.7, 2.6) == pytest.approx(T.fuse(90, 2.0, 92, -0.7, 2.6)[0], abs=1e-12)
    params = {"pooled": {"bias": -0.7, "noise_sd": 2.6}, "groups": {"0": {"bias": 0.0, "noise_sd": 1.9}}}
    assert C.reading_params(params, 0) == (0.0, 1.9)
    assert C.reading_params(params, 4) == (-0.7, 2.6)


SERVED = {"h_lgbm.json": ("h_lgbm", "h_lgbm_reading"), "h_bayes.json": ("h_bayes", "h_bayes_reading"),
          "h_reading.json": ("reading_by_band", "reading_by_age")}


def test_reports_exist_for_every_challenger_and_only_winners_are_served():
    data = Path(__file__).resolve().parents[1] / "app/data"
    for served, names in SERVED.items():
        winners = []
        for name in names:
            r = json.loads((REPORTS / f"{name}.json").read_text())
            assert r["passes_rule_9"] == bool(r["selection"]["passes"] and r["selection_cv"]["passes"])
            assert r["dev_test"]["label"].startswith("549 held-out cars") and r["cross_validation"]["repeats"] == 3
            winners += [name] if r["passes_rule_9"] else []
        assert (data / served).exists() == bool(winners)
        if winners:
            assert sorted(json.loads((data / served).read_text())["variants"]) == sorted(winners)


# --- Tekion service tests and consent ---------------------------------------------------


def _put(dealer, vin, value=91.0, date="2026-11-02", synthetic=0, tz="America/Chicago", method="independent_test"):
    dealers.connect(dealer, timezone=tz)
    meta = {"source": "test", "received_at": "2026-11-02T00:00:00Z", "modified_at": "2026-11-02T00:00:00Z", "synthetic": synthetic}
    with schema.scoped(dealer) as c:
        worker.upsert(c, "vehicles", dealer, {"vin": vin, "year": 2021, "make": "Chevrolet", "model": "Bolt EV", "pack_kwh": 65.0,
                                             "in_service": "2021-03-01"}, meta)
        worker.upsert(c, "service_visits", dealer, {"ro_id": f"RO-{vin}", "vin": vin, "date": date, "odometer_km": 52000.0}, meta)
        worker.upsert(c, "battery_readings", dealer, {"id": f"RO-{vin}:tool:0", "vin": vin, "date": date, "value": value, "unit": "%",
                                                     "kind": "diagnostic_test", "measurement": "health", "state": "confirmed", "method": method,
                                                     "repair_order_id": f"RO-{vin}"}, meta)


@pytest.fixture
def platform_dealers():
    from apps.api.app import store

    names = ["h-us-a", "h-us-b", "h-eu", "h-syn"]
    store.migrate()
    schema.migrate()
    yield names
    for d in names:
        if dealers.get(d):
            governance.delete_dealer(d, "test")


def test_service_tests_respect_consent_and_flag_us_and_synthetic(platform_dealers):
    _put("h-us-a", "1G1FY6S00M4100001")
    _put("h-us-b", "1G1FY6S00M4100002")
    _put("h-eu", "WVWZZZE10M4100003", tz="Europe/Berlin")
    _put("h-syn", "SBX9EV00000000004", synthetic=1)
    mine = lambda: [r for r in service_tests.load() if r["dealer"].startswith("h-")]  # noqa: E731
    assert mine() == []  # no pooled consent yet
    for d in ("h-us-a", "h-eu", "h-syn"):
        governance.grant(d, "pooled_training", "2026-12-01")
    rows = {r["dealer"]: r for r in mine()}
    assert set(rows) == {"h-us-a", "h-eu", "h-syn"}  # h-us-b never consented
    assert rows["h-us-a"]["us"] and not rows["h-eu"]["us"] and rows["h-syn"]["synthetic"]
    assert rows["h-us-a"]["km"] == 52000.0 and rows["h-us-a"]["age_years"] == pytest.approx(5.67, abs=0.01)
    assert rows["h-us-a"]["car_id"] == car_key("1G1FY6S00M4100001") and "1G1FY6S" not in rows["h-us-a"]["car_id"]
    candidates = [r for r in service_tests.locked_candidates(mine())]
    assert [r["dealer"] for r in candidates] == ["h-us-a"]  # real, US, consented only
    keep, counts = export_service_tests.training_rows(mine(), locked_test.empty())
    assert [k["car_id"] for k in keep] == [rows["h-eu"]["car_id"]]  # US reserved while filling; synthetic dropped
    assert counts["synthetic_dropped"] == 1 and counts["reserved_for_locked_test"] == 1
    assert all("vin" not in k and "dealer" not in k for k in keep)
    governance.revoke("h-us-a", "pooled_training")
    assert "h-us-a" not in {r["dealer"] for r in mine()}


# --- locked test ------------------------------------------------------------------------


def _cars(n):
    return [{"car_id": f"car-{i:03d}"} for i in range(n)]


def test_locked_test_fills_in_order_then_freezes():
    state = locked_test.fill(locked_test.empty(size=3), _cars(2))
    assert state["status"] == "filling" and state["car_ids"] == ["car-000", "car-001"]
    state = locked_test.fill(state, _cars(6))
    assert state["status"] == "locked" and state["car_ids"] == ["car-000", "car-001", "car-002"]
    assert state["hash"] == locked_test.digest(state["car_ids"])
    assert locked_test.fill(state, [{"car_id": "late"}]) == state


def test_locked_test_opens_once_per_release_and_never_before_it_is_full():
    with pytest.raises(locked_test.Refused, match="0 of 3 tests"):
        locked_test.open_for(locked_test.empty(size=3), "2027.1")
    state = locked_test.fill(locked_test.empty(size=3), _cars(3))
    when = datetime(2027, 1, 5, tzinfo=timezone.utc)
    opened = locked_test.open_for(state, "2027.1", now=when)
    assert opened["openings"] == [{"release": "2027.1", "opened_at": "2027-01-05T00:00:00+00:00", "hash": state["hash"]}]
    with pytest.raises(locked_test.Refused, match="already opened for release 2027.1"):
        locked_test.open_for(opened, "2027.1")
    assert len(locked_test.open_for(opened, "2027.2")["openings"]) == 2
    tampered = dict(opened, car_ids=["car-000", "car-001", "swapped"])
    with pytest.raises(locked_test.Refused, match="no longer matches"):
        locked_test.open_for(tampered, "2027.3")


def test_the_cli_records_the_opening_before_scoring(tmp_path, monkeypatch):
    path = tmp_path / "locked.json"
    locked_test.write(locked_test.fill(locked_test.empty(size=1), _cars(1)), path)
    monkeypatch.setattr(locked_test, "STATE", path)
    monkeypatch.setattr(locked_test, "REPORTS", tmp_path)
    monkeypatch.setattr(service_tests, "load", lambda scope="pooled_training": [])
    monkeypatch.setattr(schema, "migrate", lambda: None)

    def boom(*a, **k):
        raise RuntimeError("crash while scoring")

    monkeypatch.setattr(locked_test, "score", boom)
    monkeypatch.setattr("sys.argv", ["locked_test", "--release", "2027.1"])
    with pytest.raises(RuntimeError):
        locked_test.main()
    assert [o["release"] for o in locked_test.read(path)["openings"]] == ["2027.1"]
    with pytest.raises(SystemExit, match="already opened"):
        locked_test.main()


def test_the_app_shows_us_validation_progress_and_keeps_the_european_label():
    import time

    from fastapi.testclient import TestClient

    from apps.api.app.main import _sign_session, app

    c = TestClient(app)
    c.cookies.set("bt_session", _sign_session({"dealer": "demo", "role": "manager", "expires_at": time.time() + 3600}))
    d = c.get("/api/ml/drift").json()
    v = d["us_validation"]
    assert v["label"] == f"US validation: {v['tests']} of 200 tests" and v["locked"] is False
    assert "European development test" in v["note"] and "development test" in d["reference"]["label"]
    assert "car_ids" not in json.dumps(v)
    stored = json.loads((Path(__file__).resolve().parents[1] / "app/data/locked_test.json").read_text())
    assert stored["status"] == "filling" and stored["hash"] == locked_test.digest(stored["car_ids"])
