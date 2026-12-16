"""ONNX model service (Turn 10.1, scale profile). The parity test needs onnxruntime and the
exported challenger (scripts/scale/export_onnx.py) and runs in .venv-scale; the API shape,
token and client checks run everywhere."""

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.app.ml import h_challengers as C
from apps.api.app.ml import model_service as client
from apps.model_service import main as svc

ROOT = Path(__file__).resolve().parents[3]
EXPORT = ROOT / "data/model_service/h_lgbm_reading.json"


class FakeVariant:
    meta = {"status": "challenger", "features": ["age_years", "odometer_10k_km", "pack_band", "registration_year", "bms"]}

    def band(self, rows):
        return [(r[4] - 3.0, r[4], r[4] + 3.0) for r in rows]


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("MODEL_SERVICE_TOKEN", "t0ken")
    monkeypatch.setattr(svc, "load", lambda model_dir=None: None)
    svc.MODELS.clear()
    svc.MODELS["h_lgbm_reading"] = FakeVariant()
    yield TestClient(svc.app)
    svc.MODELS.clear()


ITEM = {"age_years": 3.2, "odometer_10k_km": 4.1, "pack_band": 2, "registration_year": 2021, "bms": 91.0}


def test_service_returns_the_in_process_shape_and_needs_the_token(api):
    url = "/v1/models/h_lgbm_reading/band"
    assert api.post(url, json={"items": [ITEM]}).status_code == 401
    assert api.post(url, json={"items": [ITEM]}, headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = api.post(url, json={"items": [ITEM]}, headers={"Authorization": "Bearer t0ken"})
    assert r.status_code == 200
    assert r.json() == {"model": "h_lgbm_reading", "status": "challenger", "bands": [{"low": 88.0, "mid": 91.0, "high": 94.0}]}
    no_reading = dict(ITEM, bms=None)
    assert api.post(url, json={"items": [no_reading]}, headers={"Authorization": "Bearer t0ken"}).status_code == 422
    assert api.post(url, json={"items": [dict(ITEM, bms=140)]}, headers={"Authorization": "Bearer t0ken"}).status_code == 422
    assert api.post("/v1/models/unknown/band", json={"items": [ITEM]}, headers={"Authorization": "Bearer t0ken"}).status_code == 404


def test_service_refuses_everything_without_a_configured_token(api, monkeypatch):
    monkeypatch.delenv("MODEL_SERVICE_TOKEN")
    assert api.post("/v1/models/h_lgbm_reading/band", json={"items": [ITEM]}, headers={"Authorization": "Bearer "}).status_code == 401


def test_client_sends_the_feature_vector_and_returns_low_mid_high(monkeypatch):
    sent = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"bands": [{"low": 80.1, "mid": 83.0, "high": 86.2}]}).encode()

    def urlopen(req, timeout):
        sent.update(url=req.full_url, body=json.loads(req.data), auth=req.headers["Authorization"], timeout=timeout)
        return Resp()

    monkeypatch.setenv("MODEL_SERVICE_URL", "http://models:8100/")
    monkeypatch.setenv("MODEL_SERVICE_TOKEN", "t0ken")
    monkeypatch.setattr(client.urllib.request, "urlopen", urlopen)
    x = C.features(3.2, 4.1, 2, 2021, 91.0)
    assert client.configured() and client.band("h_lgbm_reading", x) == (80.1, 83.0, 86.2)
    assert sent["url"] == "http://models:8100/v1/models/h_lgbm_reading/band" and sent["auth"] == "Bearer t0ken" and sent["timeout"] == 2.0
    assert sent["body"] == {"items": [ITEM]}


@pytest.mark.skipif(not EXPORT.exists(), reason="run scripts/scale/export_onnx.py in .venv-scale first")
@pytest.mark.skipif(not os.getenv("ML_DATABASE_URL"), reason="needs the training database (ML_DATABASE_URL)")
def test_onnx_matches_the_tree_walker_on_real_rows():
    pytest.importorskip("onnxruntime")
    import numpy as np
    from scripts import train_health_model as T

    meta = json.loads(EXPORT.read_text())
    variant = svc.Variant(EXPORT)
    _, _, test = T.split(T.load())
    rows = [C.features(r["x"][0], r["x"][1], r["x"][2], r["reg_year"], r["bms"]) for r in test]
    onnx = variant.band(rows)
    # ONNX Runtime's tree ensemble reads float32 inputs (onnxmltools 1.17 has no float64
    # tree graph). Given the same float32 inputs, ONNX and the walker are the same model:
    rows32 = [[float(np.float32(v)) for v in x] for x in rows]
    same = max(abs(a - b) for o, w in zip(onnx, (C.lgbm_band(meta["walker"], x) for x in rows32)) for a, b in zip(o, w))
    assert same < 0.001, same
    # On the raw inputs a value that float32 rounds across a split threshold takes the
    # other branch. Measured: 3 of 549 test cars differ by more than 0.01 points (worst
    # 0.37), recorded in docs/scale.md. The bound keeps that rare.
    walker = [C.lgbm_band(meta["walker"], x) for x in rows]
    off = sum(max(abs(a - b) for a, b in zip(o, w)) > 0.01 for o, w in zip(onnx, walker))
    assert len(rows) > 100 and off <= 0.01 * len(rows), off


def test_client_refuses_non_http_urls(monkeypatch):
    monkeypatch.setenv("MODEL_SERVICE_URL", "file:///etc/passwd")
    with pytest.raises(ValueError, match="http"):
        client.band("h_lgbm_reading", C.features(3, 4, 2, 2021, 91.0))
