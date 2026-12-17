"""Routes of the bulk ingest function (/api/ingest/...). Managers only, for their own dealer.

start   -> a run and a link: the browser sends the file straight to the bucket, because Vercel
           refuses request bodies over 4.5 MB
sample  -> a run on a synthetic file that is already in the bucket
run     -> load it; the page follows progress on /api/battery-network/runs/{id}
"""

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from .. import signing
from ..store import consume_public_request
from . import ingest, on, storage, tables

router = APIRouter(prefix="/api/ingest")
SAMPLES = {
    "export": ("network_50k.csv.gz", "Sample Tekion export"),
    "renamed": ("network_50k.drift.csv", "Export with renamed columns"),
    "million": ("network_1m.csv.gz", "One million rows"),
}


def fail(status, code, message):
    raise HTTPException(status, detail={"code": code, "message": message})


def manager(request):
    if not on("bulk_connector"):
        fail(404, "not_found", "Not found")
    a = signing.verify(request.cookies.get("bt_session", ""), signing.SESSION_SECRET)
    if not a or a.get("expires_at", 0) <= time.time():
        fail(401, "session_required", "Choose a demo role to continue")
    origin = request.headers.get("origin", "")
    if request.method != "GET" and origin and origin not in signing.allowed_origins() and not re.fullmatch(signing.PREVIEW_ORIGIN, origin):
        fail(403, "origin", "Untrusted request origin")
    if a["role"] != "manager":
        fail(403, "permission", "Only a manager can load data")
    if not tables.ready():
        fail(503, "not_set_up", "The Battery Network tables are not set up on this database")
    return a


PER_MINUTE = 10  # requests one address may make that start or load something
UPLOADS_A_DAY = 60  # files one dealer may send in a day while the demo lets anyone be its manager


def limit(request):
    """By address, on the counter the public pages use."""
    # Vercel sets x-forwarded-for itself; elsewhere the connection's own address is used.
    address = request.headers.get("x-forwarded-for", "").split(",")[0].strip() if os.getenv("VERCEL") else ""
    address = address or (request.client.host if request.client else "unknown")
    key = hashlib.sha256(("load:" + address).encode()).hexdigest()
    if consume_public_request(key, int(time.time()) // 60) > PER_MINUTE:
        fail(429, "rate_limit", "Too many loads. Try again in a minute")


def daily_limit(dealer):
    """Every upload takes space in a bucket with a fixed free size. Samples take none, so they
    keep working when this is reached."""
    if os.getenv("DEMO_MODE", "true") == "true" and ingest.uploads_since(dealer, 24) >= UPLOADS_A_DAY:
        fail(429, "rate_limit", "The demo has had its uploads for today. Use a sample instead")


def bucket():
    try:
        return storage.store()
    except storage.NotConfigured as e:
        fail(503, "no_bucket", str(e))


class Start(BaseModel):
    filename: str = Field(min_length=5, max_length=200)
    size: int = Field(gt=0)


class Sample(BaseModel):
    name: str


class Run(BaseModel):
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")


@router.get("/samples")
def samples(request: Request):
    manager(request)
    b = bucket()
    return {"items": [{"name": n, "label": label} for n, (file, label) in SAMPLES.items() if b.exists(ingest.SAMPLE_PREFIX + file)]}


@router.post("/start")
def start(body: Start, request: Request):
    a = manager(request)
    try:
        end = ingest.suffix(body.filename)
    except ingest.Stop as e:
        fail(422, e.code, str(e))
    if body.size > storage.max_upload():
        fail(422, "too_big", f"The file is over {storage.max_upload() // 1_000_000} MB. Split it by year")
    limit(request)
    daily_limit(a["dealer"])
    b = bucket()
    import uuid

    key = f"uploads/{a['dealer']}/{uuid.uuid4().hex}{end}"
    run = ingest.create(a["dealer"], key, Path(body.filename).name)
    return {"run_id": run, "put_url": b.upload_url(key, body.size) or f"/api/ingest/upload/{run}"}


@router.put("/upload/{run}")
async def upload(run: str, request: Request):
    """Local folder only: where there is no bucket, the app takes the file itself."""
    a = manager(request)
    b = bucket()
    row = ingest.get(a["dealer"], run)
    if not isinstance(b, storage.Local) or not row or row["status"] != "waiting":
        fail(404, "not_found", "Not found")
    size = 0
    with tempfile.NamedTemporaryFile() as f:
        async for part in request.stream():
            size += len(part)
            if size > storage.max_upload():
                fail(413, "too_big", "The file is too big")
            f.write(part)
        f.flush()
        b.put(row["object_key"], f.name)
    return {"bytes": size}


@router.post("/sample")
def sample(body: Sample, request: Request):
    a = manager(request)
    file, label = SAMPLES.get(body.name) or fail(404, "not_found", "No such sample")
    limit(request)
    if not bucket().exists(ingest.SAMPLE_PREFIX + file):
        fail(404, "no_sample", "The sample file is not in the bucket")
    return {"run_id": ingest.create(a["dealer"], ingest.SAMPLE_PREFIX + file, label, synthetic=True)}


@router.post("/run")
async def run(body: Run, request: Request):
    a = manager(request)
    b = bucket()
    try:
        row = await run_in_threadpool(ingest.process, a["dealer"], body.run_id, b)
    except KeyError:
        fail(404, "not_found", "No such run")
    except Exception as e:  # the run already says it failed; the log says why
        import logging

        logging.getLogger("voltvault.ingest").error(json.dumps({"run": body.run_id, "error": type(e).__name__}))
        row = ingest.get(a["dealer"], body.run_id)
    return row
