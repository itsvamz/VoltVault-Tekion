"""VoltVault model service: ONNX Runtime for models that cannot ship to the Vercel function
as JSON (Turn 10.1, scale profile; TECH_PLAN serving constraint).

    MODEL_DIR=data/model_service .venv-scale/bin/uvicorn apps.model_service.main:app --port 8100

Same shape as the in-process models: given the model's features it returns the 80% range
(low, mid, high), as h_challengers.lgbm_band does. Loads every <variant>.json in MODEL_DIR
written by scripts/scale/export_onnx.py. Holds no data and no secrets; the API calls it
with MODEL_SERVICE_URL and a shared MODEL_SERVICE_TOKEN.
"""

import hmac
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

MODELS = {}
STATS = {"requests": 0, "seconds": 0.0}


def age_group(age, edges):
    return max(i for i, e in enumerate(edges) if age >= e)


class Variant:
    def __init__(self, meta_path):
        import onnxruntime as ort

        self.meta = json.loads(Path(meta_path).read_text())
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        self.sessions = [ort.InferenceSession(str(Path(meta_path).with_name(n)), opts, providers=["CPUExecutionProvider"])
                         for n in self.meta["onnx"]]

    def band(self, rows):
        """(low, mid, high) per row, exactly as lgbm_band: base + raw trees, quantile
        crossings sorted, then the age group's conformal margin on both ends."""
        import numpy as np

        x = np.asarray(rows, dtype=np.float32)
        raw = [s.run(None, {"x": x})[0].reshape(-1) for s in self.sessions]
        out = []
        for i, r in enumerate(rows):
            lo, mid, hi = sorted(float(b) + float(p[i]) for b, p in zip(self.meta["base"], raw))
            w = self.meta["conformal"][age_group(r[0], self.meta["groups"])]
            out.append((lo - w, mid, hi + w))
        return out


def load(model_dir=None):
    MODELS.clear()
    folder = Path(model_dir or os.getenv("MODEL_DIR", "data/model_service"))
    for meta in sorted(folder.glob("*.json")):
        MODELS[meta.stem] = Variant(meta)
    return list(MODELS)


@asynccontextmanager
async def lifespan(_app):
    load()
    yield


app = FastAPI(title="VoltVault model service", version="1.0.0", lifespan=lifespan)


class Features(BaseModel):
    age_years: float = Field(ge=0, le=40)
    odometer_10k_km: float = Field(ge=0, le=100)
    pack_band: float = Field(ge=0, le=10)
    registration_year: float = Field(ge=1990, le=2100)
    bms: float | None = Field(default=None, gt=0, le=120)  # BMS readings above 100% occur (training data: up to 103.3)


class Request(BaseModel):
    items: list[Features] = Field(min_length=1, max_length=500)


def _auth(token):
    want = os.getenv("MODEL_SERVICE_TOKEN", "")
    if not want or not hmac.compare_digest(token or "", "Bearer " + want):
        raise HTTPException(401, "Missing or wrong token")


@app.get("/health")
def health():
    return {"ok": bool(MODELS), "models": {k: {"status": v.meta["status"], "features": v.meta["features"]} for k, v in MODELS.items()}}


@app.get("/metrics")
def metrics():
    n = STATS["requests"]
    return {"requests": n, "mean_seconds": round(STATS["seconds"] / n, 6) if n else None}


@app.post("/v1/models/{variant}/band")
def band(variant: str, req: Request, authorization: str | None = Header(default=None)):
    _auth(authorization)
    m = MODELS.get(variant)
    if not m:
        raise HTTPException(404, "Unknown model")
    names = m.meta["features"]
    rows = []
    for it in req.items:
        d = it.model_dump()
        if "bms" in names and d["bms"] is None:
            raise HTTPException(422, "This model needs the BMS reading")
        rows.append([float(d[n]) for n in names])
    t = time.perf_counter()
    bands = m.band(rows)
    STATS["requests"] += 1
    STATS["seconds"] += time.perf_counter() - t
    return {"model": variant, "status": m.meta["status"],
            "bands": [{"low": round(lo, 3), "mid": round(mid, 3), "high": round(hi, 3)} for lo, mid, hi in bands]}
