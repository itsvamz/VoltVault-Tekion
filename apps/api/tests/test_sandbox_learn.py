"""Step 7, "Learn": synthetic outcomes, a challenger, our selection rule, and nothing goes live."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from apps.api.app import health_model
from apps.api.app.main import _sign_session, app
from apps.api.app.platform import learn, sample_feed
from apps.api.tests.test_sample_feed import rows_of
from scripts.sandbox import learn_data

URL = "/api/integrations/apc"


def staff(role="manager"):
    c = TestClient(app)
    c.cookies.set("bt_session", _sign_session({"dealer": "demo", "role": role, "expires_at": time.time() + 3600}))
    return c


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setenv("FEATURE_TEKION_LEARN", "on")
    sample_feed.clear()
    yield
    sample_feed.clear()


def shipped(name):
    return json.loads((learn.DATA / name).read_text())


def cars():
    coef = health_model.model()["linear"]["coef"]
    return [dict(c, predicted=learn.predict(coef, learn.features(c))) for c in shipped("tekion_sample_outcomes.json")["cars"]]


def test_the_shipped_outcomes_are_the_ones_the_script_builds():
    built = learn_data.outcomes()
    assert shipped("tekion_sample_outcomes.json") == json.loads(json.dumps(built))
    assert built["synthetic"] and all(c["synthetic"] and c["tested_on"] > c["traded_in"] > c["in_service"] for c in built["cars"])
    assert str(learn_data.BASE_DATE) > max(c["tested_on"] for c in built["cars"])


def test_the_real_sums_give_back_the_live_model():
    z = shipped("zenodo_health_sums.json")
    assert z["cars"] == health_model.model()["split"]["train"]
    assert [round(b, 5) for b in learn.solve(z["xtx"], z["xty"])] == health_model.model()["linear"]["coef"]


def test_held_out_cars_never_reach_the_fit():
    before = learn.evaluate(cars())
    assert before["learned_from"] + before["calibrated_on"] + before["held_out"] == before["matched"] == learn_data.CARS
    moved = [dict(c, tested_health=50.0) if learn.part(c["vin"]) == "held_out" else c for c in cars()]
    learners = lambda cs: [c for c in cs if learn.part(c["vin"]) == "learn"]  # noqa: E731
    assert learn.fit(learners(moved)) == learn.fit(learners(cars()))
    assert learn.evaluate(moved)["challenger"]["width"] == pytest.approx(before["challenger"]["width"], abs=0.5)
    assert learn.evaluate(moved)["challenger"]["error"] > before["challenger"]["error"]


def test_the_decision_is_the_selection_rules():
    r = learn.evaluate(cars())
    assert (r["decision"] == "Promote") == all(c["ok"] for c in r["checks"])
    # With nothing new to learn the rule keeps the current model.
    same = [dict(c, tested_health=round(c["predicted"], 1)) for c in cars()]
    assert learn.evaluate(same)["decision"] == "Keep current model"


def test_train_changes_the_sandbox_only_and_clear_removes_it():
    c = staff()
    early = c.post(URL + "/sandbox/learn")
    assert early.status_code == 422 and "no_outcomes" in early.text
    assert c.post(URL + "/sample-feed", json={}).json()["learn"] == {"matched": learn_data.CARS, "result": None}
    model, demo = health_model.MODEL_FILE.read_bytes(), rows_of("demo")
    offer = c.get("/api/vehicles/sf-05").json()["recommendation"]
    started = time.monotonic()
    result = c.post(URL + "/sandbox/learn").json()["learn"]["result"]
    assert time.monotonic() - started < 10
    assert result["synthetic"] and result["decision"] in ("Promote", "Keep current model") and result["learned_from"] > 100
    assert health_model.MODEL_FILE.read_bytes() == model and rows_of("demo") == demo
    assert c.get("/api/vehicles/sf-05").json()["recommendation"] == offer
    # The earlier predictions stay as they were when the feed is sent again.
    assert c.post(URL + "/sample-feed", json={}).json()["learn"]["result"] == result
    assert c.post(URL + "/sandbox/clear").json()["learn"] == {"matched": 0, "result": None}


@pytest.mark.parametrize("role", ["technician", "sales"])
def test_managers_only(role):
    assert staff(role).post(URL + "/sandbox/learn").status_code == 403


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("FEATURE_TEKION_LEARN")
    c = staff()
    assert c.post(URL + "/sample-feed", json={}).json()["learn"] is None
    assert not any("sandbox_learn" in r for r in rows_of(learn.DEALER)["records"])
    assert c.post(URL + "/sandbox/learn").status_code == 404
