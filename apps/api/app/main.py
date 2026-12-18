import importlib.util
import os
import re
import uuid
import secrets
import hashlib
import hmac
import json
import io
import logging
import httpx
from fastapi.middleware.cors import CORSMiddleware
from . import observability as obs
from datetime import date, timedelta
from typing import Literal
from fastapi import FastAPI, Depends, HTTPException, Response, Request, UploadFile, File
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from PIL import Image
import qrcode
from .store import engine, migrate, seed, put, get, all_records, for_vehicle, now, today
from .store import DATABASE, PERSISTENT
from .domain import assess, appraisal, remaining_life, POLICY
from .pricing import battery_pricing
from .forecast import fit, forecast, life_inputs
from .warranty import coverage, RULES, US_STATES
from .store import seed_warranty_examples, seed_semifinal_examples, seed_metadata
from .store import serialize_write, consume_public_request
from .store import delete as delete_record, delete_all as delete_records
from sqlalchemy.exc import OperationalError
from .security import SecurityHeaders, staff_summary
from .adapters.local_dms import LocalDMSAdapter
from .adapters import tekion
from . import calibration, core_schema, predictions, realworld, registry, signing, switches
from .ml import model_p
from .adapters.files import images, normalize as normalize_image
from .contracts import PublicReport, SourceRecord
from sqlalchemy import text
from fastapi import BackgroundTasks
from .platform import schema as platform_schema

if switches.startup_migrations():
    migrate()
    platform_schema.migrate()
else:
    platform_schema.check()
seed()
seed_warranty_examples()
seed_semifinal_examples()
seed_metadata()
app = FastAPI(title="VoltVault", version="0.1.0")
obs.configure_logging()
_REQ_LOG = logging.getLogger("voltvault.http")

PRODUCTION_URL = signing.PRODUCTION_URL
_allowed_origins = signing.allowed_origins()
_PREVIEW_ORIGIN = signing.PREVIEW_ORIGIN

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_origin_regex=_PREVIEW_ORIGIN,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
@app.exception_handler(OperationalError)
async def database_unavailable(request, error):
    # Do not expose connection strings or database exception details to clients.
    return JSONResponse(
        status_code=503,
        content={
            "detail": {
                "code": "database_busy",
                "message": "The save could not complete. Your entries are preserved; retry shortly.",
            }
        },
        headers={"Retry-After": "2"},
    )


def uid():
    return uuid.uuid4().hex


def db(request: Request):
    """One session and one transaction per request. Always use it as Depends(db, scope="function"):
    FastAPI then commits before it sends the reply, so the next request sees the write and a
    commit that fails is an error, not a lost write. The default commits after the reply."""
    with Session(engine) as s:
        path = request.url.path
        if (
            request.method not in ("GET", "HEAD")
            and not path.endswith("/extract")
            and not path.startswith("/api/extract/")
            and path != "/api/chat"
            # The appraisal agent writes in short per-step transactions, and its
            # checkpointer uses its own connection, so the request must not hold the lock.
            and "/agent-appraisals" not in path
            # Platform routes write in their own short, dealer-scoped transactions.
            and not path.startswith("/api/integrations/apc/")
            # Battery Network routes use their own dealer-bound transactions.
            and not path.startswith("/api/battery-network/")
        ):
            # Writes wait only for the same dealer's writes. No session: the route refuses
            # or touches nothing of a dealer's, and the wider lock is the safe default.
            who = _verify_session(request.cookies.get("bt_session", "")) or {}
            serialize_write(s, dealer=who.get("dealer"))
        yield s
        # Reached only when the route returned normally (a failure raises through yield).
        if s.info.get("access"):
            log_staff_read(s, path, s.info["access"])
        s.commit()


# Staff reads of VIN-level data (TECH_PLAN "Security": staff access logging). One
# access_log row per successful read, in the request's own transaction. A separate kind
# from "audit", so vehicle activity lists only changes.
_VIN_READS = re.compile(
    r"^/api/(vehicles(/[^/]+(/external/[^/]+)?)?|attachments/[^/]+|reports|service-visits/[^/]+|agent-appraisals/[^/]+)$"
)


def log_staff_read(s, path, a):
    parts = path.split("/")
    id = uid()
    put(s, "access_log", id, {"id": id, "path": path, "resource": parts[2], "entity": parts[3] if len(parts) > 3 else "list",
                              "role": a.get("role"), "action": "read", "at": now()}, a["dealer"])


def fail(code, msg, status=422):
    raise HTTPException(status, detail={"code": code, "message": msg})


# How sessions are signed, and why: signing.py (shared with the bulk ingest function).
_SESSION_SECRET = signing.SESSION_SECRET


def _sign_session(payload: dict) -> str:
    return signing.sign(payload, _SESSION_SECRET)


def _verify_session(token: str):
    return signing.verify(token, _SESSION_SECRET)


def actor(request: Request, s=Depends(db, scope="function")):
    a = _verify_session(request.cookies.get("bt_session", ""))
    if not a or a.get("expires_at", 0) <= __import__("time").time():
        fail("session_required", "Choose a demo role to continue", 401)
    origin = request.headers.get("origin", "")
    if (
        request.method not in ("GET", "HEAD")
        and origin
        and origin not in _allowed_origins
        and not re.fullmatch(_PREVIEW_ORIGIN, origin)
    ):
        fail("origin", "Untrusted request origin", 403)
    if request.method in ("GET", "HEAD") and _VIN_READS.match(request.url.path):
        s.info["access"] = a  # written by db() after the route succeeds
    return a


def permit(a, roles):
    if a["role"] not in roles:
        fail("permission", "This role cannot perform this action", 403)


def vehicle(s, id, a):
    v = LocalDMSAdapter(s, a["dealer"]).vehicle(id)
    if not v:
        fail("not_found", "Vehicle not found", 404)
    return v


def readings(s, id, a):
    return for_vehicle(s, "reading", id, a["dealer"])


def evidence_state(s, v, a):
    """Distinguish a fresh trade-in baseline from an actual service history."""
    confirmed = [
        r
        for r in readings(s, v["id"], a)
        if r["state"] == "confirmed" and r["pack"] == v["pack"]
    ]
    if not confirmed:
        return "none"
    service = [r for r in confirmed if r.get("origin", "service") != "intake"]
    return "history" if service else "baseline_only"


def assessment(s, v, a):
    return assess(readings(s, v["id"], a), v["pack"], today())


def audit(s, a, entity, action):
    id = uid()
    put(
        s,
        "audit",
        id,
        {"id": id, "entity": entity, "action": action, "actor": a["role"], "at": now()},
        a["dealer"],
    )


def current_policy(s, a):
    config = get(s, "configuration", "policy", a["dealer"])
    return get(s, "policy", config["version"], a["dealer"]) if config else POLICY


def _pricing(s, v, a, h, policy):
    events = [e for e in all_records(s, "event", a["dealer"]) if e["vehicle"] == v["id"]]
    f = fit(v, readings(s, v["id"], a), h, events, today())
    return battery_pricing(
        v, f, policy, today(), get(s, "calibration", "current", a["dealer"]), model_p_params(), model_p.status_line(model_p.load())
    )


def model_p_params():
    """Model P parameters when in use, else None (the rule applies)."""
    p = model_p.load()
    return p if model_p.in_use(p) else None


def life(s, v, a, h, reference_health=None):
    """Remaining life from the Bayesian forecast's crossing times (TECH_PLAN Model L note)."""
    from .domain import LIFE_REFERENCES

    events = [e for e in all_records(s, "event", a["dealer"]) if e["vehicle"] == v["id"]]
    f = fit(v, readings(s, v["id"], a), h, events, today())
    levels = [x for x, _ in LIFE_REFERENCES] + ([reference_health] if reference_health is not None else [])
    return remaining_life(h, reference_health, life_inputs(f, levels))


def detail(s, v, a):
    with obs.timed("voltvault_model_seconds", model="H"):
        h = assessment(s, v, a)
    p = current_policy(s, a)
    with obs.timed("voltvault_model_seconds", model="L"):
        remaining = life(s, v, a, h, p["reference_health"] if a["role"] == "manager" else None)
    with obs.timed("voltvault_model_seconds", model="P"):
        price = _pricing(s, v, a, h, p)
    return dict(
        v,
        assessment=h,
        life=remaining,
        warranty=coverage(v, today()),
        recommendation=appraisal(h, v["base"], v["included"], p, price),
        policy=p,
        readings=readings(s, v["id"], a),
        evidence_state=evidence_state(s, v, a),
        baseline=v.get("baseline"),
    )


class Login(BaseModel):
    role: Literal["manager", "technician", "sales"]


@app.post("/api/session")
def login(body: Login, response: Response, s=Depends(db, scope="function")):
    if os.getenv("DEMO_MODE", "true") != "true":
        fail("demo_disabled", "Demo sessions are disabled", 403)
    a = {"role": body.role, "dealer": "demo", "expires_at": __import__("time").time() + 28800}
    token = _sign_session(a)
    _secure = os.getenv("COOKIE_SECURE", "false").lower() == "true"
    response.set_cookie(
        "bt_session",
        token,
        httponly=True,
        samesite="lax",
        max_age=28800,
        secure=_secure,
    )
    return a


@app.get("/api/metrics", include_in_schema=False)
def metrics(request: Request):
    """Prometheus metrics for the operator's scraper. Needs METRICS_TOKEN as a bearer
    token: the per-dealer gauges carry dealer IDs, which are never public."""
    want = os.getenv("METRICS_TOKEN", "")
    given = request.headers.get("authorization", "")
    if not want or not hmac.compare_digest(given.encode(), ("Bearer " + want).encode()):
        fail("not_found", "Not found", 404)
    try:
        gauges = obs.platform_gauges()
    except OperationalError:
        gauges = []
    return Response(obs.render(gauges), media_type="text/plain; version=0.0.4")


@app.get("/api/session")
def session(a=Depends(actor)):
    return dict(a, as_of=str(today()), dealer_name="Northline Motors", timezone="America/Chicago")


@app.get("/api/health")
def health(request: Request):
    """Production self-check. Names the configuration, never a secret."""
    from .adapters import vision_ai
    from . import assistant

    commit = os.getenv("VERCEL_GIT_COMMIT_SHA") or None
    return {
        "status": "ok",
        "as_of": str(today()),
        "demo": os.getenv("DEMO_MODE", "true") == "true",
        "database": DATABASE,
        "persistent": PERSISTENT,
        "public_base_url": public_base_url(request),
        "data_mode": "live" if os.getenv("DATA_MODE", "fixture") == "live" else "fixture",
        "ai": {"vision": vision_ai.configured(), "chat": assistant.configured()},
        "commit": commit[:7] if commit else None,
    }


@app.get("/api/vehicles")
def vehicles(a=Depends(actor), s=Depends(db, scope="function"), offset: int = 0, limit: int = 50):
    if offset < 0 or not 1 <= limit <= 100:
        fail("pagination", "Invalid page range")
    vs = sorted(all_records(s, "vehicle", a["dealer"]), key=lambda v: v["stock"])
    all_records(s, "reading", a["dealer"])  # once for the list, not once per car
    return {
        "items": [staff_summary(detail(s, v, a), a["role"]) for v in vs[offset : offset + limit]],
        "total": len(vs),
    }


def _circularity_one(v, base, events):
    from . import circularity

    p = circularity.plan(v, base["readings"], base["assessment"], events, today())
    p.pop("_fit", None)
    return p


@app.get("/api/forecast/backtest")
def forecast_backtest(a=Depends(actor), s=Depends(db, scope="function")):
    """How often the forecast's 80% range contains a reading it was not shown."""
    from .forecast import backtest

    events = all_records(s, "event", a["dealer"])
    all_records(s, "reading", a["dealer"])
    cases = [
        (v, readings(s, v["id"], a), [e for e in events if e["vehicle"] == v["id"]])
        for v in sorted(all_records(s, "vehicle", a["dealer"]), key=lambda v: v["stock"])
    ]
    return backtest(cases, assess, today())


@app.get("/api/circularity")
def circularity_plan(a=Depends(actor), s=Depends(db, scope="function")):
    """Fleet-wide pack routing, measure-next queue and second-life pipeline."""
    return _fleet_plan(a, s)


def _fleet_plan(a, s):
    from . import circularity

    events = all_records(s, "event", a["dealer"])
    all_records(s, "reading", a["dealer"])  # once for the fleet, not once per car
    items = []
    for v in sorted(all_records(s, "vehicle", a["dealer"]), key=lambda v: v["stock"]):
        base = detail(s, v, a)
        mine = [e for e in events if e["vehicle"] == v["id"]]
        items.append(circularity.plan(v, base["readings"], base["assessment"], mine, today()))
    summary = circularity.fleet(items, today(), by_decision=switches.learning())
    return dict(summary, items=items)


@app.get("/api/vehicles/{id}")
def one(id: str, a=Depends(actor), s=Depends(db, scope="function")):
    v = vehicle(s, id, a)
    base = detail(s, v, a)
    events = [e for e in all_records(s, "event", a["dealer"]) if e["vehicle"] == id]
    predictions.save_shown(s, v, a["dealer"])
    result = dict(
        base,
        packs=for_vehicle(s, "pack", id, a["dealer"]),
        readings=readings(s, id, a),
        events=events,
        forecast=forecast(v, base["readings"], base["assessment"], events, today()),
        circularity=_circularity_one(v, base, events),
        decisions=[
            dict(d, newer_evidence=d["revision"] != v["revision"])
            for d in for_vehicle(s, "decision", id, a["dealer"])
        ],
        activity=for_vehicle(s, "audit", id, a["dealer"]),
    )
    return staff_summary(result, a["role"])


@app.post("/api/vehicles/{id}/intake-visit")
def intake_visit(id: str, a=Depends(actor), s=Depends(db, scope="function")):
    """Open the acquisition baseline for a vehicle that has no service history yet."""
    permit(a, ["manager", "technician"])
    v = vehicle(s, id, a)
    vid = "intake-" + id
    existing = get(s, "visit", vid, a["dealer"])
    if existing:
        return existing
    if evidence_state(s, v, a) == "history":
        fail(
            "history_exists",
            "This vehicle already has service history. Capture a service reading instead.",
            409,
        )
    visit = {
        "id": vid,
        "vehicle": id,
        "ro": "INTAKE-" + v["stock"],
        "state": "Acquisition intake",
        "kind": "intake",
    }
    put(s, "visit", vid, visit, a["dealer"])
    audit(s, a, id, "Acquisition intake opened")
    return visit


class Reading(BaseModel):
    value: float = Field(ge=0, le=100, allow_inf_nan=False)
    measurement: Literal["health", "charge", "ambiguous"]
    date: date
    odometer: float = Field(ge=0, le=2000000, allow_inf_nan=False)
    unit: Literal["mi", "km"]
    source: Literal[
        "OEM diagnostic tool", "OEM dashboard", "Independent test", "Manual transcription"
    ]
    basis: Literal["usable capacity", "unknown"] = "usable capacity"
    pack: str
    method: Literal["BMS capacity estimate", "Measured usable energy", "unknown"] = (
        "BMS capacity estimate"
    )
    reference_basis: Literal[
        "Original usable capacity", "Documented replacement reference", "unknown"
    ] = "Original usable capacity"
    temperature_c: float | None = Field(default=None, ge=-50, le=100, allow_inf_nan=False)
    soc_at_measurement: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    notes: str = Field(default="", max_length=2000)
    attachment: str | None = None


@app.post("/api/service-visits/{id}/capture-drafts")
def draft(id: str, b: Reading, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager", "technician"])
    visit = LocalDMSAdapter(s, a["dealer"]).service_visit(id)
    if not visit:
        fail("not_found", "Service visit not found", 404)
    v = vehicle(s, visit["vehicle"], a)
    pack = get(s, "pack", v["id"] + ":" + b.pack, a["dealer"])
    if pack and pack.get("start_date") and b.date < date.fromisoformat(pack["start_date"]):
        fail("pack_date", "Reading predates the documented pack segment")
    if b.date > today() or b.date < date(2000, 1, 1):
        fail("reading_date", "Reading date must be between Jan 1, 2000 and the assessment date")
    if b.pack != v["pack"]:
        fail("pack", "Select the current verified pack segment")
    if b.attachment:
        attachment = get(s, "attachment", b.attachment, a["dealer"])
        if not attachment:
            fail("attachment", "Attachment not found", 404)
        extracted_vin = attachment.get("extraction", {}).get("detected_vin")
        if extracted_vin and extracted_vin != v["vin"]:
            fail(
                "vehicle_mismatch",
                "The image identifies another VIN. Review the source before confirming.",
            )
    d = dict(
        b.model_dump(mode="json"),
        id=uid(),
        vehicle=v["id"],
        visit=id,
        state="draft",
        origin="intake" if visit.get("kind") == "intake" else "service",
    )
    put(s, "draft", d["id"], d, a["dealer"])
    return d


@app.post("/api/capture-drafts/{id}/confirm")
def confirm(id: str, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager", "technician"])
    d = get(s, "draft", id, a["dealer"])
    if not d:
        fail("not_found", "Draft not found", 404)
    if d["state"] == "confirmed":
        return {"reading": get(s, "reading", id, a["dealer"]), "status": "already confirmed"}
    if d["measurement"] != "health":
        fail(
            "not_health",
            "We could not confirm this is battery health. Charge percentage cannot be used as health.",
        )
    if d.get("reference_basis") == "unknown":
        fail("reference", "Confirm the reference capacity basis before adding this reading")
    if d.get("method") == "unknown":
        fail("method", "Confirm the measurement method before adding to the assessment")
    if d["basis"] != "usable capacity":
        fail("basis", "Confirm the measurement basis before adding to the assessment")
    v = vehicle(s, d["vehicle"], a)
    if d["pack"] != v["pack"]:
        fail("stale_pack", "The active pack changed. Review this draft before confirming.", 409)
    miles = d["odometer"] * (0.621371192237334 if d["unit"] == "km" else 1)
    rs = readings(s, v["id"], a)
    for r in rs:
        if r["state"] == "superseded":
            continue
        if (r["date"] == d["date"] and r["pack"] == d["pack"] and r["value"] == d["value"]) or (
            d["attachment"] and r.get("attachment") == d["attachment"]
        ):
            fail("duplicate", "This test is already recorded", 409)
        if (r["date"] < d["date"] and r["miles"] > miles) or (
            r["date"] > d["date"] and r["miles"] < miles
        ):
            fail(
                "odometer", "Odometer conflicts with recorded history. Review the original reading."
            )
    origin = d.get("origin", "service")
    r = dict(
        d,
        state="confirmed",
        miles=miles,
        original_odometer=d["odometer"],
        raw_value=d["value"],
        actor=a["role"],
        created_at=now(),
        provenance="Acquisition baseline test"
        if origin == "intake"
        else "Dealer-entered observation",
    )
    source = SourceRecord(
        id=id,
        vehicle=v["id"],
        title="Acquisition baseline observation"
        if origin == "intake"
        else "Confirmed capacity observation",
        provider=r["source"],
        provenance="dealer entered",
        retrieved_at=now(),
        attachment=r.get("attachment"),
    )
    put(s, "source", id, source.model_dump(), a["dealer"])
    put(s, "reading", id, r, a["dealer"])
    task = get(s, "task", "capture-" + v["id"], a["dealer"])
    if task and task.get("state") == "open":
        put(s, "task", task["id"], dict(task, state="done", done_at=now(), reading=id), a["dealer"])
    visit = get(s, "visit", d.get("visit", v["id"]), a["dealer"])
    if visit:
        visit.update(
            state="Acquisition baseline recorded" if origin == "intake" else "Battery evidence confirmed",
            latest_reading=id,
        )
        put(s, "visit", visit["id"], visit, a["dealer"])
    d["state"] = "confirmed"
    put(s, "draft", id, d, a["dealer"])
    v["miles"] = max(v["miles"], miles)
    if origin == "intake":
        v["baseline"] = {
            "reading_id": id,
            "date": d["date"],
            "value": d["value"],
            "source": d["source"],
            "method": d.get("method"),
            "reference_basis": d.get("reference_basis"),
            "attachment": d.get("attachment"),
            "recorded_at": now(),
        }
    v["revision"] += 1
    put(s, "vehicle", v["id"], v, a["dealer"])
    predictions.match(s, a["dealer"], v["id"])
    predictions.save_shown(s, v, a["dealer"])
    h = assessment(s, v, a)
    put(s, "assessment", uid(), h, a["dealer"])
    audit(
        s,
        a,
        v["id"],
        "Acquisition baseline confirmed; assessment completed"
        if origin == "intake"
        else "Reading confirmed; assessment completed",
    )
    return {"reading": r, "assessment": h, "status": "completed"}


@app.post("/api/uploads")
async def upload(file: UploadFile = File(...), a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager", "technician"])
    content = await file.read(8 * 1024 * 1024 + 1)
    if len(content) > 8 * 1024 * 1024:
        fail("size", "Image must be under 8 MB")
    try:
        im = Image.open(io.BytesIO(content))
        im.verify()
        im = Image.open(io.BytesIO(content))
        if im.format not in ("PNG", "JPEG", "WEBP") or im.width * im.height > 20000000:
            raise ValueError()
        jpeg = normalize_image(im)
    except Exception:
        fail("image", "Upload a readable PNG, JPEG or WebP image")
    # The id hashes the original bytes, so re-uploading the same photo is still detected.
    id = hashlib.sha256(content).hexdigest()
    stored = images.save(s, id, jpeg, a["dealer"])
    from .adapters.extraction import configured

    put(s, "attachment", id, {"id": id, "created_at": now(), **stored}, a["dealer"])
    return {
        "id": id,
        "url": f"/api/attachments/{id}",
        "extraction": "available" if configured() else "unavailable",
        "message": "Image stored. Extract candidate fields or enter the reading manually."
        if configured()
        else "Image stored. Automatic extraction is not configured. Review the image and enter confirmed fields manually.",
    }


@app.get("/api/attachments/{id}")
def attachment(id: str, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager", "technician"])
    if not get(s, "attachment", id, a["dealer"]):
        fail("not_found", "Attachment not found", 404)
    jpeg = images.load(s, id, a["dealer"])
    if jpeg is None:
        fail("not_found", "Attachment image not found", 404)
    return Response(
        jpeg, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"}
    )


class Decision(BaseModel):
    revision: int
    base: float = Field(ge=0, le=1000000, allow_inf_nan=False)
    included: Literal["yes", "no", "unknown"]
    amount: float | None = Field(default=None, ge=0, le=1000000, allow_inf_nan=False)
    reason: str = Field(default="", max_length=2000)
    operation_id: str = Field(min_length=8, max_length=100)
    decision_revision: int = Field(default=0, ge=0)
    policy_version: str = "demo-v2"


SNAPSHOT_VEHICLE = ("make", "model", "year", "trim", "in_service", "miles", "pack", "market", "sale_state", "transfer_verified", "warranty_start_verified")


def model_snapshot(s, v, a, h, rec):
    """Model versions, inputs and ranges behind an offer, enough to reproduce it."""
    pricing = rec.get("pricing") or {}
    return {
        "versions": registry.versions(),
        "as_of": str(today()),
        "inputs": {
            "vehicle": {k: v.get(k) for k in SNAPSHOT_VEHICLE},
            "readings": readings(s, v["id"], a),
            "events": [e for e in all_records(s, "event", a["dealer"]) if e["vehicle"] == v["id"]],
            "calibration": get(s, "calibration", "current", a["dealer"]),
            "model_p": model_p_params(),
            "price_model": pricing.get("price_model"),
        },
        "ranges": {
            "health_80": h.get("interval"),
            "health_at_horizon_90": pricing.get("health_at_horizon"),
            "adjustment": rec.get("adjustment"),
            "offer": rec.get("interval"),
        },
    }


def reproduce(d):
    """Recompute a stored decision's recommendation from its stored inputs alone."""
    m = d["models"]
    as_of = date.fromisoformat(m["as_of"])
    vehicle_inputs = dict(m["inputs"]["vehicle"], id=d["vehicle"])
    h = assess(m["inputs"]["readings"], vehicle_inputs["pack"], as_of)
    f = fit(vehicle_inputs, m["inputs"]["readings"], h, m["inputs"]["events"], as_of)
    pricing = battery_pricing(
        vehicle_inputs, f, d["policy"], as_of, m["inputs"]["calibration"], m["inputs"].get("model_p"), m["inputs"].get("price_model"),
        method=m["versions"]["P"],
    )
    return appraisal(h, d["base"], d["included"], d["policy"], pricing)


@app.post("/api/vehicles/{id}/appraisals")
def decide(id: str, b: Decision, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    v = vehicle(s, id, a)
    prior = get(s, "decision", b.operation_id, a["dealer"])
    if prior:
        if (
            prior.get("request_hash")
            and prior["request_hash"] != hashlib.sha256(b.model_dump_json().encode()).hexdigest()
        ):
            fail(
                "operation_conflict",
                "This decision request identifier was already used with different inputs",
                409,
            )
        if prior["vehicle"] != id:
            fail("operation_conflict", "This operation identifier belongs to another vehicle", 409)
        return prior
    if b.revision != v["revision"]:
        fail("stale", "New evidence arrived. Refresh before deciding.", 409)
    policy = current_policy(s, a)
    if b.policy_version != policy["version"] or b.decision_revision != v.get(
        "decision_revision", 0
    ):
        fail("stale", "The policy or appraisal decision changed. Refresh before deciding.", 409)
    if b.base != v["base"] or b.included != v["included"]:
        fail("inputs", "Save the starting appraisal inputs before accepting", 409)
    h = assessment(s, v, a)
    rec = appraisal(h, b.base, b.included, policy, _pricing(s, v, a, h, policy))
    if not rec["interval"]:
        fail("evidence", rec["reason"])
    if (h["quality"] == "limited" or b.amount is not None) and len(b.reason.strip()) < 10:
        fail("reason", "A review or override requires a reason of at least 10 characters")
    d = {
        "id": b.operation_id,
        "request_hash": hashlib.sha256(b.model_dump_json().encode()).hexdigest(),
        "vehicle": id,
        "revision": v["revision"],
        "assessment": h,
        "policy": policy,
        "base": b.base,
        "base_source": v.get("base_source", "Synthetic dealer appraisal"),
        "base_effective_date": v.get("base_effective_date", str(today())),
        "included": b.included,
        "recommendation": rec,
        "customer_note": "Your offer uses the available battery readings and warranty verification status. Ask us to walk through the evidence considered.",
        "accepted": b.amount if b.amount is not None else round(sum(rec["interval"]) / 2),
        "models": model_snapshot(s, v, a, h, rec),
        "reason": b.reason,
        "actor": a["role"],
        "at": now(),
    }
    predictions.save_shown(s, v, a["dealer"])
    v["decision_revision"] = v.get("decision_revision", 0) + 1
    put(s, "vehicle", id, v, a["dealer"])
    put(s, "decision", d["id"], d, a["dealer"])
    audit(s, a, id, "Appraisal accepted" if b.amount is None else "Appraisal overridden")
    return d


@app.get("/api/reports")
def reports(a=Depends(actor), s=Depends(db, scope="function")):
    return [
        dict(
            r,
            newer_evidence=r.get("vehicle_revision") is not None
            and r["vehicle_revision"] != get(s, "vehicle", r["vehicle"], a["dealer"])["revision"],
            status="expired" if report_expired(r) and r["status"] != "revoked" else r["status"],
        )
        for r in all_records(s, "report", a["dealer"])
        if a["role"] == "manager" or r["status"] != "draft"
    ]


class ReportOptions(BaseModel):
    operation_id: str | None = Field(default=None, min_length=8, max_length=100)
    valid_days: int = Field(default=90, ge=1, le=365)


@app.post("/api/vehicles/{id}/reports")
def report(id: str, b: ReportOptions | None = None, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    v = vehicle(s, id, a)
    b = b or ReportOptions()
    if b.operation_id:
        prior = get(s, "report_operation", b.operation_id, a["dealer"])
        if prior:
            if prior["vehicle"] != id or prior["valid_days"] != b.valid_days:
                fail(
                    "operation_conflict",
                    "Report request identifier was already used for another request",
                    409,
                )
            return get(s, "report", prior["report_id"], a["dealer"])
    r = _create_report(s, v, a, b.valid_days)
    if b.operation_id:
        put(
            s,
            "report_operation",
            b.operation_id,
            {"vehicle": id, "report_id": r["id"], "valid_days": b.valid_days},
            a["dealer"],
        )
    return r


def _create_report(s, v, a, valid_days, rid=None, token=None, generated_at=None):
    id = v["id"]
    h = assessment(s, v, a)
    segment = get(s, "pack", id + ":" + v["pack"], a["dealer"])
    token = token or secrets.token_urlsafe(32)
    rs = [
        {"date": r["date"], "value": r["value"], "source": r["source"], "miles": r["miles"]}
        for r in readings(s, id, a)
        if r["id"] in h["input_ids"]
    ]
    state = evidence_state(s, v, a)
    confirmed_current = [
        r for r in readings(s, id, a) if r["state"] == "confirmed" and r["pack"] == v["pack"]
    ]
    intake_count = sum(1 for r in confirmed_current if r.get("origin") == "intake")
    service_count = len(confirmed_current) - intake_count
    limitations = (
        "Illustrative estimate from available capacity readings. Not independent certification or a "
        "guarantee of future performance. Current pack only."
    )
    if state == "baseline_only":
        limitations += (
            " This version relies on an acquisition baseline test; no dealer service history is "
            "recorded yet."
        )
    payload = {
        "title": "Battery Health Report",
        "subtitle": "Dealer-issued evidence summary",
        "vehicle": f"{v['year']} {v['make']} {v['model']}",
        "vin": "•••••••••••" + v["vin"][-6:],
        "miles": v["miles"],
        "interval": h["interval"],
        "last": {"date": h["last"]["date"], "value": h["last"]["value"]} if h["last"] else None,
        "quality": h["quality"],
        "reason": h["reason"],
        "warnings": h["warnings"],
        "life": life(s, v, a, h),
        "readings": rs,
        "pack": v["pack"],
        "pack_context": {k: segment.get(k) for k in ["start_date", "verification"]}
        if segment
        else None,
        "warranty": warranty_summary(coverage(v, today())),
        "coverage": coverage(v, today()),
        "dealer": "Northline Motors · Demo data",
        "as_of": str(today()),
        "expires_on": str(today() + timedelta(days=valid_days)),
        "generated_at": generated_at or now(),
        "evidence_basis": {
            "state": state,
            "intake_readings": intake_count,
            "service_readings": service_count,
        },
        "limitations": limitations,
    }
    rid = rid or uid()
    version = 1 + len(for_vehicle(s, "report", id, a["dealer"]))
    payload["version"] = version
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    r = {
        "id": rid,
        "vehicle": id,
        "token": token,
        "status": "draft",
        "payload": payload,
        "integrity": digest,
        "vehicle_revision": v["revision"],
    }
    put(s, "report", rid, r, a["dealer"])
    s.execute(
        text("INSERT INTO public_tokens VALUES (:t,:d,:r)"),
        {"t": token, "d": a["dealer"], "r": rid},
    )
    audit(s, a, id, "Report preview created")
    return r


def _seed_reports():
    """Publish a few demo reports at startup. Ids, tokens and timestamps are fixed so
    every serverless instance (each with its own temporary database) serves the same
    reports and QR links."""
    a = {"role": "manager", "dealer": "demo"}
    with Session(engine) as s:
        serialize_write(s)
        if all_records(s, "report", "demo"):
            return
        ready = [
            v for v in sorted(all_records(s, "vehicle", "demo"), key=lambda v: v["stock"])
            if assessment(s, v, a).get("interval") is not None
        ]
        # One per model first, so every model has a report, then fill up to six.
        first = list({v["model"]: v for v in reversed(ready)}.values())
        chosen = (first + [v for v in ready if v not in first])[:6]
        for v in sorted(chosen, key=lambda v: v["stock"]):
            key = hashlib.sha256(("demo-report:" + v["id"]).encode()).hexdigest()
            r = _create_report(
                s, v, a, 365, rid="demo-" + key[:24], token=key[24:],
                generated_at=str(today()) + "T09:00:00+00:00",
            )
            r["status"] = "published"
            put(s, "report", r["id"], r, "demo")
        s.commit()


@app.post("/api/reports/{id}/{action}")
def report_action(id: str, action: Literal["publish", "revoke"], a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    r = get(s, "report", id, a["dealer"])
    if not r:
        fail("not_found", "Report not found", 404)
    if r["status"] == "revoked":
        if action == "revoke":
            return r
        fail("revoked", "Revoked versions cannot be republished", 409)
    if action == "publish" and report_expired(r):
        fail("expired", "Create a new report version; this snapshot has expired", 410)
    if action == "publish" and r["status"] == "published":
        return r
    r["status"] = "published" if action == "publish" else "revoked"
    put(s, "report", id, r, a["dealer"])
    audit(s, a, r["vehicle"], f"Report {r['status']}")
    return r


def report_expired(r):
    expires = r["payload"].get("expires_on")
    return bool(expires and date.fromisoformat(expires) <= today())


@app.middleware("http")
async def request_context(request, call_next):
    """Request ID on every log line and response; request time by route group."""
    rid = obs.request_id(request.headers.get("x-request-id"))
    token = obs.REQUEST_ID.set(rid)
    started = __import__("time").perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = rid
        return response
    finally:
        took = __import__("time").perf_counter() - started
        if request.url.path.startswith("/api/") and request.url.path != "/api/metrics":
            group = obs.route_group(request.url.path)
            obs.observe("voltvault_http_request_seconds", took, route=group, method=request.method, status=f"{status // 100}xx")
            _REQ_LOG.info("request", extra={"method": request.method, "path": group, "status": status, "duration_ms": round(took * 1000, 1)})
        obs.REQUEST_ID.reset(token)


@app.middleware("http")
async def public_headers(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/public/"):
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(SecurityHeaders)  # last, so it is outermost and covers CORS replies too


def public_report(token, request, s):
    import time

    key = hashlib.sha256(request.client.host.encode()).hexdigest()
    window = int(time.time()) // 60
    # Separate transaction persists the limit even when the requested token is invalid.
    count = consume_public_request(key, window)
    if count > 90:
        fail("rate_limit", "Try again shortly", 429)
    ref = s.execute(
        text("SELECT dealer,report_id FROM public_tokens WHERE token=:t"), {"t": token}
    ).first()
    r = get(s, "report", ref[1], ref[0]) if ref else None
    if not r or r["status"] == "draft":
        fail("not_found", "Report not found", 404)
    if report_expired(r):
        fail("expired", "This report has expired. Ask the dealer for a current version.", 410)
    if r["status"] == "revoked":
        fail("revoked", "This report has been revoked. Ask the dealer for an updated version.", 410)
    return r


@app.get(
    "/api/public/reports/{token}", response_model=PublicReport, response_model_exclude_none=True
)
def public(token: str, request: Request, response: Response, s=Depends(db, scope="function")):
    r = public_report(token, request, s)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Cache-Control"] = "no-store"
    return dict(r["payload"], status=r["status"], integrity=r["integrity"])


HIGHLIGHT_ROUTES = ("second_life", "disclose", "keep")


@app.get("/api/public/model-registry")
def public_model_registry(response: Response):
    """Read-only model registry for the Technology page: versions, status, training data,
    domain and held-out metrics. No internal IDs, prices, VINs or file paths."""
    response.headers["Cache-Control"] = "public, max-age=300"
    return dict(registry.public(), us_validation=us_validation())


@app.get("/api/public/demo-highlights")
def demo_highlights(request: Request, response: Response, s=Depends(db, scope="function")):
    """Live figures for the landing page, from the demo dealer's fleet plan.

    Allow-listed: route counts, up to three example packs (year, make, model, route and
    whole-percent route chances), the measure-next count and the embodied CO2e range.
    No VIN, stock number, price or internal id.
    """
    import time

    if os.getenv("DEMO_MODE", "true") != "true":
        fail("not_found", "Not found", 404)
    key = hashlib.sha256(request.client.host.encode()).hexdigest()
    if consume_public_request(key, int(time.time()) // 60) > 90:
        fail("rate_limit", "Try again shortly", 429)
    from . import circularity

    plan = _fleet_plan({"role": "manager", "dealer": "demo"}, s)
    examples = []
    for route in HIGHLIGHT_ROUTES:
        pick = next(
            (
                i
                for i in plan["items"]
                if i["status"] == "confident" and i["route"] == route
            ),
            None,
        )
        if pick:
            examples.append(
                {
                    "year": pick["year"],
                    "make": pick["make"],
                    "model": pick["model"],
                    "route": route,
                    "label": circularity.ROUTES[route],
                    "probabilities": {
                        k: round(v * 100) for k, v in pick["probabilities"].items()
                    },
                }
            )
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Cache-Control"] = "no-store"
    return {
        "as_of": plan["as_of"],
        "packs": plan["packs"],
        "horizon_years": plan["horizon_years"],
        "counts": plan["counts"],
        "examples": examples,
        "measure_next": len(plan["measure_next"]),
        "embodied_t_co2e_in_use": plan["embodied_t_co2e_in_use"],
    }


def public_base_url(request: Request):
    """Base URL printed in QR codes and PDFs, resolved per request (never stored).

    PUBLIC_BASE_URL wins. Otherwise the origin the visitor used, taken from Vercel's
    forwarded headers or the Host header, but only when it is a known origin, so a
    forged Host cannot put another site into a dealer's report. Otherwise production.
    """
    configured = os.getenv("PUBLIC_BASE_URL", "").strip()
    if configured:
        return configured.rstrip("/")
    headers = request.headers
    host = headers.get("x-forwarded-host", "").split(",")[0].strip()
    if host:
        proto = headers.get("x-forwarded-proto", "").split(",")[0].strip()
        origin = f"{proto or request.url.scheme}://{host}"
    else:
        origin = str(request.base_url).rstrip("/")
    if origin in _allowed_origins or re.fullmatch(_PREVIEW_ORIGIN, origin):
        return origin
    return PRODUCTION_URL


def link(token, request: Request):
    return public_base_url(request) + "/r/" + token


@app.get("/api/public/reports/{token}/qr")
def qr(token: str, request: Request, s=Depends(db, scope="function")):
    public_report(token, request, s)
    b = io.BytesIO()
    qrcode.make(link(token, request)).save(b, format="PNG")
    return Response(b.getvalue(), media_type="image/png", headers={"X-Robots-Tag": "noindex"})


@app.get("/api/public/reports/{token}/pdf")
def pdf(token: str, request: Request, s=Depends(db, scope="function")):
    from .report_pdf import render

    r = public_report(token, request, s)
    return Response(
        render(r["payload"], link(token, request), r["integrity"]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="battery-report-v{r["payload"]["version"]}.pdf"',
            "X-Robots-Tag": "noindex",
            "Cache-Control": "no-store",
        },
    )


def _datasets():
    """Published real-world data the models are built on or checked against."""
    from . import circularity
    from .forecast import PRIOR
    from .pricing import PACK_COST_SOURCE

    return [
        {
            "title": "Used-EV battery health tests (Czechia, Slovakia, Poland)",
            "scale": "2,742 used EVs; car-reported health and an independent Aviloo test on the same day",
            "use": "Trains the health model (age, mileage, pack size to health) and the dashboard-reading correction; 549 cars held out to test it",
            "source": realworld.SOURCE["label"],
            "url": realworld.SOURCE["url"],
        },
        {
            "title": "Geotab EV battery health study (2026)",
            "scale": "22,700+ EVs across 21 models",
            "use": "Fallback ageing rate (2.3% a year) when mileage is unknown or the pack was replaced",
            "source": PRIOR["source"],
            "url": PRIOR["url"],
        },
        {
            "title": "BloombergNEF battery price survey (2025)",
            "scale": "Global average pack price, $108/kWh",
            "use": "Values each point of battery health by pack size",
            "source": PACK_COST_SOURCE["label"],
            "url": PACK_COST_SOURCE["url"],
        },
        {
            "title": "IVL battery production footprint (2019)",
            "scale": "61-106 kg CO2e per kWh of capacity",
            "use": "Sizes the manufacturing emissions kept in use",
            "source": circularity.SOURCES[0]["label"],
            "url": circularity.SOURCES[0]["url"],
        },
        {
            "title": "NREL battery second-use analysis",
            "scale": "Packs reach second use at about 70% capacity",
            "use": "Sets the second-life window in the circularity planner",
            "source": circularity.SOURCES[1]["label"],
            "url": circularity.SOURCES[1]["url"],
        },
    ]


def model_drift(s, dealer):
    from .ml.drift import drift

    return drift(
        all_records(s, "vehicle", dealer),
        all_records(s, "reading", dealer),
    )


@app.get("/api/ml/drift")
def ml_drift(a=Depends(actor), s=Depends(db, scope="function")):
    """Model H's predictions compared with real confirmed battery tests (manager only)."""
    permit(a, ["manager"])
    return dict(model_drift(s, a["dealer"]), us_validation=us_validation())


def us_validation():
    """Locked US test progress (TECH_PLAN rules 6 and 7): counts only, no car ids."""
    from pathlib import Path

    from .ml import service_tests

    path = Path(__file__).parent / "data" / "locked_test.json"
    state = json.loads(path.read_text()) if path.exists() else {"status": "filling", "car_ids": [], "openings": []}
    try:
        live = service_tests.progress()
    except Exception:  # the clean tables are optional (no platform database configured)
        live = {"tests": 0, "needed": service_tests.LOCKED_SIZE, "label": f"US validation: 0 of {service_tests.LOCKED_SIZE} tests"}
    return dict(live, locked=state["status"] == "locked", releases_opened=len(state["openings"]),
                note="Until it is full, results are quoted on the European development test and labelled as such.")


@app.get("/api/sources")
def sources(a=Depends(actor), s=Depends(db, scope="function")):
    return {
        "datasets": _datasets(),
        "mode": os.getenv("DATA_MODE", "fixture"),
        "as_of": str(today()),
        "vehicle_count": len(all_records(s, "vehicle", a["dealer"])),
        "policy": current_policy(s, a) if a["role"] == "manager" else None,
        "sources": [
            {
                "title": "NHTSA vPIC",
                "url": "https://vpic.nhtsa.dot.gov/api/",
                "status": "Live lookups on, with saved answers as a fallback"
                if os.getenv("DATA_MODE", "fixture") == "live"
                else "Server adapter available; explicit DATA_MODE=live required",
            },
            {
                "title": "Manufacturer warranty documents",
                "url": RULES[0]["source"],
                "status": "2023 US Ford Mustang Mach-E and Chevrolet Bolt EV/EUV rules reviewed; Hyundai provisional",
            },
        ],
        "warranty_rules": RULES,
    }


@app.get("/api/vehicles/{id}/external/{provider}")
def external(id: str, provider: Literal["vin", "recalls", "epa"], a=Depends(actor), s=Depends(db, scope="function")):
    from .adapters import public_data

    v = vehicle(s, id, a)
    permit(a, ["manager", "technician"])
    result = (
        public_data.vin(s, v["vin"], v["year"])
        if provider == "vin"
        else getattr(public_data, provider)(s, v["make"], v["model"], v["year"])
    )
    result["identity"] = [v["year"], v["make"], v["model"]]
    put(s, "external_result", id + ":" + provider, result, a["dealer"])
    return result


@app.post("/api/attachments/{id}/extract")
def extract_attachment(id: str, a=Depends(actor), s=Depends(db, scope="function")):
    from .adapters.extraction import extract

    permit(a, ["manager", "technician"])
    if not get(s, "attachment", id, a["dealer"]):
        fail("not_found", "Attachment not found", 404)
    try:
        with images.local_file(s, id, a["dealer"]) as path:
            result = extract(path)
    except FileNotFoundError:
        fail("not_found", "Attachment image not found", 404)
    source = get(s, "attachment", id, a["dealer"])
    source["extraction"] = result
    put(s, "attachment", id, source, a["dealer"])
    audit(s, a, id, "OCR review requested; no reading confirmed")
    return result


# Stateless readers: the image or text travels with the request, so they work on
# any serverless instance without shared file storage.
@app.get("/api/ai/status")
def ai_status(a=Depends(actor)):
    from .adapters import vision_ai

    from . import assistant

    return {
        "vision": vision_ai.configured(),
        "model": vision_ai.model_name(),
        "chat": assistant.configured(),
        "chat_model": assistant.model_name(),
    }


class TextExtraction(BaseModel):
    text: str = Field(max_length=10000)
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


@app.post("/api/extract/text")
def extract_text(body: TextExtraction, a=Depends(actor)):
    from .adapters.extraction import candidates

    permit(a, ["manager", "technician"])
    return dict(candidates(body.text, body.confidence), engine="Tesseract.js (in browser)")


@app.post("/api/extract/ai")
def extract_ai(file: UploadFile = File(...), a=Depends(actor)):
    from .adapters import vision_ai
    from .adapters.extraction import candidates

    permit(a, ["manager", "technician"])
    if not vision_ai.configured():
        return {
            "status": "unavailable",
            "message": "AI reader is not configured. Use Read in browser or enter the reading manually.",
        }
    content = file.file.read(4 * 1024 * 1024 + 1)
    if len(content) > 4 * 1024 * 1024:
        fail("size", "Image must be under 4 MB")
    try:
        im = Image.open(io.BytesIO(content))
        im.verify()
        im = Image.open(io.BytesIO(content)).convert("RGB")
        im.thumbnail((1600, 1600))
        buffer = io.BytesIO()
        im.save(buffer, format="JPEG", quality=90)
    except Exception:
        fail("image", "Upload a readable PNG, JPEG or WebP image")
    try:
        text = vision_ai.transcribe(buffer.getvalue())
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return {
            "status": "failed",
            "message": "The AI reader did not respond. Use Read in browser or enter the reading manually.",
        }
    return dict(candidates(text), engine=vision_ai.model_name())


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatInput(BaseModel):
    messages: list[ChatTurn] = Field(min_length=1, max_length=12)
    vehicle: str | None = Field(default=None, max_length=64)
    help: list[str] = Field(default=[], max_length=4)


CHAT_PER_MINUTE = 20


@app.post("/api/chat")
def chat(body: ChatInput, request: Request, a=Depends(actor), s=Depends(db, scope="function")):
    import time

    from . import assistant

    if not assistant.configured():
        return {"status": "unavailable"}
    # Each call can hold a worker for the model's whole timeout, so cap it per client.
    who = f"chat:{a['dealer']}:{a['role']}:{request.client.host if request.client else ''}"
    key = hashlib.sha256(who.encode()).hexdigest()
    if consume_public_request(key, int(time.time()) // 60) > CHAT_PER_MINUTE:
        fail("rate_limit", "Too many questions in a minute. Try again shortly.", 429)
    # The same role-filtered payload the vehicle screen gets, so chat never reveals more.
    facts = (
        assistant.vehicle_facts(one(body.vehicle, a, s))
        if body.vehicle
        else assistant.fleet_facts(_fleet_plan(a, s))
    )
    s.commit()  # the model may take seconds to answer: hold no transaction meanwhile
    try:
        text = assistant.reply(
            [m.model_dump() for m in body.messages],
            facts,
            [h[:1500] for h in body.help],
        )
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return {"status": "failed"}
    return {
        "status": "ok",
        "reply": text,
        "model": assistant.model_name(),
        "grounded": bool(facts),
        "scope": "vehicle" if body.vehicle else "fleet",
    }


class PolicyInput(BaseModel):
    previous_version: str
    reference_health: float = Field(ge=0, le=100, allow_inf_nan=False)
    dollars_per_point: float = Field(ge=0, le=10000, allow_inf_nan=False)
    # Omit to price on the flat rate alone; set to price each point by pack size.
    pack_cost_per_kwh: float | None = Field(default=None, ge=0, le=2000, allow_inf_nan=False)
    # Optional per-model replacement cost per kWh, keyed "Make Model" (TECH_PLAN Model P).
    pack_cost_overrides: dict[str, float] = Field(default_factory=dict, max_length=50)
    # Where each override comes from, such as a dealer service quote (Turn 8). Required per override.
    pack_cost_sources: dict[str, str] = Field(default_factory=dict, max_length=50)
    cap: float = Field(ge=0, le=50000, allow_inf_nan=False)
    reserve: float = Field(ge=0, le=50000, allow_inf_nan=False)


@app.post("/api/settings/appraisal-policy")
def save_policy(b: PolicyInput, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    for name, cost in b.pack_cost_overrides.items():
        if not 3 <= len(name.strip()) <= 80 or not 0 < cost <= 2000 or cost != cost:
            fail("overrides", "Each override needs a make and model and a cost between 1 and 2,000 USD per kWh")
        if not 3 <= len((b.pack_cost_sources.get(name) or "").strip()) <= 200:
            fail("overrides", f"Say where the {name.strip()} replacement cost comes from, such as a dealer service quote")
    if set(b.pack_cost_sources) - set(b.pack_cost_overrides):
        fail("overrides", "A source was given for a model with no replacement cost")
    old = current_policy(s, a)
    if b.previous_version != old["version"]:
        fail("stale", "Policy changed. Reload before saving.", 409)
    p = dict(
        b.model_dump(exclude={"previous_version"}),
        version="dealer-" + uid()[:12],
        label=POLICY["label"],
        effective_date=str(today()),
        created_at=now(),
        actor=a["role"],
    )
    if not get(s, "policy", old["version"], a["dealer"]):
        put(s, "policy", old["version"], old, a["dealer"])
    put(s, "policy", p["version"], p, a["dealer"])
    put(s, "configuration", "policy", {"version": p["version"]}, a["dealer"])
    audit(s, a, "policy", "New appraisal policy version saved: " + p["version"])
    return p


class ValuationInput(BaseModel):
    revision: int
    base: float = Field(ge=0, le=1000000, allow_inf_nan=False)
    included: Literal["yes", "no", "unknown"]
    source: str = Field(min_length=3, max_length=200)
    effective_date: date


@app.post("/api/vehicles/{id}/valuation")
def save_valuation(id: str, b: ValuationInput, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    v = vehicle(s, id, a)
    if v["revision"] != b.revision:
        fail("stale", "Vehicle changed. Reload before saving.", 409)
    if b.effective_date > today():
        fail("date", "Effective date cannot be in the future")
    v.update(
        base=b.base,
        included=b.included,
        base_source=b.source,
        base_effective_date=str(b.effective_date),
        revision=v["revision"] + 1,
    )
    put(s, "vehicle", id, v, a["dealer"])
    audit(s, a, id, "Starting appraisal inputs saved")
    return detail(s, v, a)


class WarrantyInput(BaseModel):
    revision: int
    in_service: date | None = None
    market: Literal["US", "unknown"] = "unknown"
    sale_state: str = Field(default="", max_length=2)
    transfer_verified: bool = False
    warranty_start_verified: bool = False
    warranty_evidence: str = Field(min_length=10, max_length=1000)


@app.post("/api/vehicles/{id}/warranty")
def save_warranty(id: str, b: WarrantyInput, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    v = vehicle(s, id, a)
    if v["revision"] != b.revision:
        fail("stale", "Vehicle changed. Reload before saving.", 409)
    if b.in_service and (b.in_service > today() or b.in_service.year < v["year"] - 1):
        fail("date", "Check the actual in-service date against model year and assessment date")
    if b.warranty_start_verified and not b.in_service:
        fail("date", "Supply the documented warranty start date")
    if b.sale_state and b.sale_state not in US_STATES:
        fail("jurisdiction", "Enter a valid US state or DC code, or leave it unknown")
    v.update(b.model_dump(mode="json", exclude={"revision"}))
    v["revision"] += 1
    put(s, "vehicle", id, v, a["dealer"])
    audit(s, a, id, "Warranty application evidence saved")
    return coverage(v, today())


def warranty_summary(c):
    if c["status"] == "Needs warranty verification":
        known = []
        if c["time_remaining"] is not None:
            known.append(f"{c['time_remaining']} days to time limit")
        if c["miles_remaining"] is not None:
            known.append(f"{c['miles_remaining']:,.0f} mi to mileage limit")
        return c["status"] + ". " + ("; ".join(known) + ". " if known else "") + c["reason"]
    days = "Unknown time" if c["time_remaining"] is None else f"{c['time_remaining']} days"
    miles = "unknown mileage" if c["miles_remaining"] is None else f"{c['miles_remaining']:,.0f} mi"
    return f"{c['status']}: {days} and {miles} remaining, whichever comes first. Capacity threshold {c['rule']['capacity_threshold']}%; manufacturer determination required."


class EvidenceReview(BaseModel):
    revision: int
    reason: str = Field(min_length=10, max_length=1000)


@app.post("/api/readings/{id}/exclude")
def exclude_reading(id: str, b: EvidenceReview, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    r = get(s, "reading", id, a["dealer"])
    if not r:
        fail("not_found", "Reading not found", 404)
    v = vehicle(s, r["vehicle"], a)
    if b.revision != v["revision"]:
        fail("stale", "Evidence changed. Reload before reviewing.", 409)
    if r["state"] != "confirmed":
        fail("state", "Only confirmed readings can be excluded", 409)
    original = dict(r)
    r.update(state="excluded", exclusion_reason=b.reason, excluded_at=now(), excluded_by=a["role"])
    put(
        s,
        "reading_amendment",
        uid(),
        {"original": original, "reason": b.reason, "actor": a["role"], "at": now()},
        a["dealer"],
    )
    put(s, "reading", id, r, a["dealer"])
    v["revision"] += 1
    put(s, "vehicle", v["id"], v, a["dealer"])
    audit(s, a, v["id"], "Reading excluded from assessment: " + id)
    return assessment(s, v, a)


@app.post("/api/session/logout")
def logout(response: Response, a=Depends(actor)):
    # Sessions are signed cookies, not stored rows: signing out clears the cookie.
    response.delete_cookie("bt_session")
    return {"status": "signed out"}


class ReadingCorrection(BaseModel):
    revision: int
    reason: str = Field(min_length=10, max_length=1000)
    operation_id: str = Field(min_length=8, max_length=100)
    reading: Reading


@app.post("/api/readings/{id}/supersede")
def supersede(id: str, b: ReadingCorrection, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    r = get(s, "reading", id, a["dealer"])
    if not r:
        fail("not_found", "Reading not found", 404)
    fingerprint = hashlib.sha256(b.model_dump_json().encode()).hexdigest()
    prior = get(s, "correction_operation", b.operation_id, a["dealer"])
    if prior:
        if prior["fingerprint"] != fingerprint or prior["original"] != id:
            fail("operation_conflict", "Correction request identifier has different inputs", 409)
        return get(s, "reading", prior["replacement"], a["dealer"])
    v = vehicle(s, r["vehicle"], a)
    if b.revision != v["revision"] or r["state"] == "superseded":
        fail("stale", "Reading changed. Reload before correcting.", 409)
    if b.reading.pack != r["pack"]:
        fail("pack", "A correction cannot move evidence between battery packs")
    original = dict(r)
    d = draft(v["id"], b.reading, a, s)
    r.update(state="superseded", superseded_by=d["id"], amendment_reason=b.reason)
    put(s, "reading", id, r, a["dealer"])
    result = confirm(d["id"], a, s)["reading"]
    result["supersedes"] = id
    put(s, "reading", result["id"], result, a["dealer"])
    put(
        s,
        "reading_amendment",
        uid(),
        {
            "original": original,
            "replacement": result["id"],
            "reason": b.reason,
            "actor": a["role"],
            "at": now(),
        },
        a["dealer"],
    )
    put(
        s,
        "correction_operation",
        b.operation_id,
        {"fingerprint": fingerprint, "original": id, "replacement": result["id"]},
        a["dealer"],
    )
    audit(s, a, v["id"], "Reading corrected; original retained: " + id)
    return result


class IdentityInput(BaseModel):
    revision: int
    vin: str = Field(pattern=r"^[A-HJ-NPR-Z0-9]{17}$")
    make: str = Field(min_length=2, max_length=50)
    model: str = Field(min_length=1, max_length=80)
    year: int = Field(ge=1996, le=2030)
    trim: str = Field(default="", max_length=80)
    reason: str = Field(min_length=10, max_length=1000)


@app.post("/api/vehicles/{id}/identity")
def resolve_identity(id: str, b: IdentityInput, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    v = vehicle(s, id, a)
    if b.revision != v["revision"]:
        fail("stale", "Vehicle changed. Reload before resolving identity.", 409)
    # Schema `core` allows one car per VIN at a dealer. Without it, nothing changes here.
    if core_schema.writing(s) and any(o["vin"] == b.vin and o["id"] != id for o in all_records(s, "vehicle", a["dealer"])):
        fail("duplicate_vin", "Another vehicle in your inventory already has this VIN", 409)
    before = {k: v.get(k) for k in ["vin", "make", "model", "year", "trim"]}
    v.update(b.model_dump(exclude={"revision", "reason"}))
    v.update(
        identification_status="Dealer-entered; not externally verified",
        identity_reason=b.reason,
        epa_match=None,
        warranty_start_verified=False,
        transfer_verified=False,
        revision=v["revision"] + 1,
    )
    put(s, "vehicle", id, v, a["dealer"])
    put(
        s,
        "identity_amendment",
        uid(),
        {"vehicle": id, "before": before, "reason": b.reason, "actor": a["role"], "at": now()},
        a["dealer"],
    )
    audit(
        s,
        a,
        id,
        "Vehicle identity manually resolved; external matching and warranty require review",
    )
    return detail(s, v, a)


class EPAMatch(BaseModel):
    revision: int
    record_id: str = Field(pattern=r"^\d{1,8}$")
    confirmation: bool


@app.post("/api/vehicles/{id}/epa-match")
def match_epa(id: str, b: EPAMatch, a=Depends(actor), s=Depends(db, scope="function")):
    from .adapters import public_data

    permit(a, ["manager"])
    v = vehicle(s, id, a)
    if v["revision"] != b.revision:
        fail("stale", "Vehicle changed. Reload matching options.", 409)
    if not b.confirmation:
        fail("confirmation", "Confirm trim, drive and battery variant against the record")
    options = get(s, "external_result", id + ":epa", a["dealer"])
    identity = [v["year"], v["make"], v["model"]]
    if not options or options.get("identity") != identity or not options.get("data"):
        fail("options", "Load the current EPA options before selecting a record")
    if options["data"].get("match_status") == "incomplete":
        fail("options", "Retry EPA lookup; not all variant options were retrieved", 503)
    if b.record_id not in [str(x["value"]) for x in options["data"]["options"]]:
        fail("option", "Select a record from the supplied options")
    record = public_data.epa_record(s, b.record_id)
    if not record.get("data"):
        fail("unavailable", "EPA record unavailable; saved match remains unchanged", 503)
    data = record["data"]
    selected = next(x for x in options["data"]["options"] if str(x["value"]) == b.record_id)
    if (
        str(data.get("year")) != str(v["year"])
        or data.get("make", "").casefold() != v["make"].casefold()
        or data.get("model", "").casefold() != selected.get("epa_model", v["model"]).casefold()
        or str(data.get("id")) != b.record_id
    ):
        fail("identity", "EPA vehicle identity does not match. Review the vehicle and options.")
    v["epa_match"] = {
        "id": b.record_id,
        "status": "Dealer confirmed variant",
        "description": data,
        "source": record["source"],
        "retrieved_at": record["retrieved_at"],
        "provenance": record["status"],
    }
    v["revision"] += 1
    put(s, "vehicle", id, v, a["dealer"])
    audit(s, a, id, "EPA variant explicitly selected; range is not an SOH input")
    return v["epa_match"]


@app.get("/api/service-visits/{id}")
def service_visit(id: str, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager", "technician"])
    visit = LocalDMSAdapter(s, a["dealer"]).service_visit(id)
    if not visit:
        fail("not_found", "Service visit not found", 404)
    vehicle(s, visit["vehicle"], a)
    return visit


# ---- Real-world validation, market calibration and the Tekion connector ----


@app.get("/api/validation/real-world")
def real_world_validation(a=Depends(actor)):
    return realworld.validation()


class ExportRows(BaseModel):
    rows: list[dict[str, str | int | float | None]] = Field(max_length=5000)
    filename: str | None = Field(default=None, max_length=200)


def _calibration_state(s, a):
    return get(s, "calibration", "current", a["dealer"]) or {"status": "none", "method": calibration.METHOD, "sales": 0, "min_sales": calibration.MIN_SALES, "min_per_model": calibration.MIN_PER_MODEL}


@app.get("/api/pricing/calibration")
def pricing_calibration(a=Depends(actor), s=Depends(db, scope="function")):
    return _calibration_state(s, a)


@app.post("/api/pricing/calibration")
def save_calibration(b: ExportRows, a=Depends(actor), s=Depends(db, scope="function")):
    """Fit the value of a battery-health point from closed EV deals (normalised rows)."""
    permit(a, ["manager"])
    return _save_calibration(s, a, b.rows, b.filename)


def _save_calibration(s, a, rows, filename):
    result = calibration.calibrate(rows)
    result.update(created_at=now(), filename=filename, actor=a["role"])
    put(s, "calibration", "current", result, a["dealer"])
    audit(s, a, "calibration", f"Market calibration: {result['status']} from {result['sales']} sales")
    return result


@app.post("/api/pricing/calibration/clear")
def clear_calibration(a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    delete_record(s, "calibration", "current", a["dealer"])
    audit(s, a, "calibration", "Market calibration cleared; policy rate restored")
    return _calibration_state(s, a)


def _model_p_state():
    """Training-data progress (live, real measured trade-ins only) and the last run."""
    from .ml import trade_ins

    p = model_p.load()
    progress = trade_ins.progress()
    return {
        "progress": {k: progress[k] for k in ("label", "measured_trade_ins", "min_pooled", "min_per_model", "trade_ins", "synthetic_trade_ins", "models_with_own_effect")},
        "applied": model_p.status_line(p),
        "last_report": {k: p.get(k) for k in ("as_of", "status", "reason", "version")} if p else None,
    }


@app.get("/api/integrations/tekion")
def tekion_status(a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    vs = all_records(s, "vehicle", a["dealer"])
    outbox = sorted(all_records(s, "tekion_outbox", a["dealer"]), key=lambda r: r["created_at"], reverse=True)
    return dict(
        tekion.status(),
        imported_vehicles=sum(v.get("provenance") == "Tekion export" for v in vs),
        last_import=get(s, "configuration", "tekion_import", a["dealer"]),
        calibration=_calibration_state(s, a),
        model_p=_model_p_state(),
        outbox=[{k: r.get(k) for k in ("id", "vehicle", "stock", "created_at", "delivered", "channel", "reason", "state", "attempts", "next_attempt_at")} for r in outbox[:10]],
        outbox_count=len(outbox),
    )


def _csv_import(s, a, rows, event_type, filename, synthetic=False):
    """CSV exports take the platform path: one raw event per row, then the worker's
    mapping into clean tables and the app, inside this request's transaction."""
    from .platform import receiver, worker

    platform_schema.scope(s.connection(), a["dealer"])
    batch, at = uid(), now()
    results = []
    for i, row in enumerate(rows, start=2):
        payload = {"data": apc_strip(row), "row": i, "at": at, "filename": filename}
        if synthetic:
            payload["synthetic"] = True
        event_id = f"{filename or 'upload'}:{batch}:{i}"
        rid = receiver.ingest(s.connection(), a["dealer"], "csv_export", event_id, event_type, at, payload, status="processing")
        ev = {"id": rid, "source": "csv_export", "event_id": event_id, "type": event_type, "received_at": at, "payload": json.dumps(payload), "attempts": 1}
        outcome = worker.process(s, a["dealer"], ev)
        worker.finish(s.connection(), a["dealer"], ev, outcome)
        s.info.clear()
        results.append((i, outcome))
    return results


def apc_strip(row):
    from .platform import apc

    return apc.strip_pii(row)


@app.post("/api/integrations/tekion/inventory")
def tekion_inventory(b: ExportRows, a=Depends(actor), s=Depends(db, scope="function")):
    """Import a DMS inventory export: new VINs become vehicles with an open inspection."""
    permit(a, ["manager"])
    results = _csv_import(s, a, b.rows, "csv.inventory_row", b.filename)
    app_results = [o.get("app", "") for _, o in results]
    problems = [{"row": i, "reason": o["result"]} for i, o in results if o["status"] == "error"]
    created, updated = app_results.count("created"), app_results.count("updated")
    summary = {"created": created, "updated": updated, "skipped": len(problems), "problems": problems[:20], "filename": b.filename, "at": now()}
    put(s, "configuration", "tekion_import", summary, a["dealer"])
    audit(s, a, "tekion", f"Inventory export imported: {created} new, {updated} updated, {len(problems)} skipped")
    return summary


@app.post("/api/integrations/tekion/deals")
def tekion_deals(b: ExportRows, a=Depends(actor), s=Depends(db, scope="function")):
    """Closed EV deals from the DMS feed market calibration of the battery-health price."""
    permit(a, ["manager"])
    results = _csv_import(s, a, b.rows, "csv.deal_row", b.filename)
    return _save_calibration(s, a, [o["calibration"] for _, o in results if o.get("calibration")], b.filename)


@app.post("/api/vehicles/{id}/tekion/push")
def tekion_push(id: str, a=Depends(actor), s=Depends(db, scope="function")):
    permit(a, ["manager"])
    v = vehicle(s, id, a)
    d = detail(s, v, a)
    if d["assessment"].get("interval") is None:
        fail("evidence", "Record a battery reading before sending an appraisal")
    from .platform import outbox

    payload = tekion.appraisal_payload(v, d, a["dealer"], now(), models=registry.versions())
    rid = uid()
    outbox.enqueue(s, a["dealer"], rid, v, payload)
    audit(s, a, id, "Battery appraisal queued in Tekion outbox")
    s.commit()
    r = outbox.deliver(a["dealer"], rid)
    if r.get("state") == "sent":
        with Session(engine) as s2:
            serialize_write(s2, dealer=a["dealer"])
            audit(s2, a, id, "Battery appraisal sent to Tekion")
            s2.commit()
    return {k: r.get(k) for k in ("id", "delivered", "channel", "reason", "state", "attempts", "next_attempt_at", "payload")}


class AgentDecision(BaseModel):
    action: Literal["accept", "edit", "reject"]
    amount: float | None = Field(default=None, ge=0, le=1000000, allow_inf_nan=False)
    reason: str = Field(default="", max_length=2000)


@app.post("/api/vehicles/{id}/agent-appraisals")
def start_agent_appraisal(id: str, a=Depends(actor), s=Depends(db, scope="function")):
    """Start an AI appraisal run: H, L and P, a drafted explanation, then a pause for approval."""
    from .agent import graph

    permit(a, ["manager"])
    vehicle(s, id, a)
    s.commit()
    with obs.timed("voltvault_agent_run_seconds"):
        run = graph.start(a["dealer"], id, a["role"])
    return graph.view(a["dealer"], run)


@app.get("/api/agent-appraisals")
def agent_appraisals(status: str | None = None, vehicle_id: str | None = None, a=Depends(actor)):
    """Runs for this dealer, newest first (manager only). `status=awaiting_approval` lists drafts."""
    from .agent import trace

    permit(a, ["manager"])
    keys = ("id", "vehicle", "stock", "status", "created_at", "updated_at", "offer", "price", "result", "task")
    return {"items": [{k: r.get(k) for k in keys} for r in trace.list_runs(a["dealer"], status=status, vehicle=vehicle_id)]}


@app.get("/api/agent-appraisals/{run}")
def agent_appraisal(run: str, a=Depends(actor)):
    from .agent import graph

    permit(a, ["manager"])
    v = graph.view(a["dealer"], run)
    if not v:
        fail("not_found", "AI appraisal not found", 404)
    return v


@app.post("/api/agent-appraisals/{run}/decision")
def agent_decision(run: str, b: AgentDecision, a=Depends(actor), s=Depends(db, scope="function")):
    """Accept, edit or reject a drafted offer. Only an accept writes the decision and the outbox."""
    from .agent import graph

    permit(a, ["manager"])
    current = graph.view(a["dealer"], run)
    if not current:
        fail("not_found", "AI appraisal not found", 404)
    if b.action in ("edit", "reject") and len(b.reason.strip()) < 10:
        fail("reason", "An edit or rejection requires a reason of at least 10 characters")
    if b.action == "edit" and b.amount is None:
        fail("amount", "Enter the edited offer amount")
    if current["status"] == "awaiting_approval":
        v = vehicle(s, current["vehicle"], a)
        if v["revision"] != current["gathered"]["vehicle"]["revision"]:
            fail("stale", "New evidence arrived after this draft. Start a new AI appraisal.", 409)
        quality = (current.get("health") or {}).get("quality")
        if b.action == "accept" and quality == "limited" and len(b.reason.strip()) < 10:
            fail("reason", "Evidence is limited. Accepting requires a reason of at least 10 characters")
    s.commit()
    amount = None if b.amount is None else int(b.amount) if b.amount.is_integer() else round(b.amount, 2)
    decision = {"action": b.action, "amount": amount, "reason": b.reason.strip(), "actor": a["role"], "at": now()}
    try:
        graph.decide(a["dealer"], run, decision)
    except graph.Conflict as e:
        fail("state", str(e), 409)
    return graph.view(a["dealer"], run)


@app.get("/api/tasks")
def tasks(a=Depends(actor)):
    """Open capture tasks on the work queue (for example, requested by an AI appraisal)."""
    from .agent import graph

    permit(a, ["manager", "technician"])
    return {"items": graph.open_tasks(a["dealer"])}


# --- Tekion data platform (Turn 6) ---------------------------------------------------------


@app.post("/api/integrations/apc/webhooks/{dealer}")
async def apc_webhook(dealer: str, request: Request, background: BackgroundTasks):
    """APC webhook receiver: verify, store one raw event, acknowledge. Mapping happens in
    the worker; a bounded drain runs after the response is sent."""
    from .platform import receiver, worker

    body = await request.body()
    status, result = receiver.receive(dealer, request.headers, body)
    # WEBHOOK_DRAIN=off leaves the work to separate workers (docs/scale.md).
    if status == 200 and result.get("status") == "stored" and os.getenv("WEBHOOK_DRAIN", "on").strip().lower() != "off":
        background.add_task(worker.drain, dealer, 25, 5)
    if status != 200:
        return JSONResponse(status_code=status, content={"detail": result})
    return result


class APCConnect(BaseModel):
    mode: Literal["sandbox", "shadow", "write_back", "pilot"] = "sandbox"
    timezone: str = Field(default="America/Chicago", max_length=60)


class APCMode(BaseModel):
    mode: Literal["sandbox", "shadow", "write_back", "pilot"]


class APCEnabled(BaseModel):
    enabled: bool


class APCConsent(BaseModel):
    scope: Literal["own_use", "pooled_training"]
    granted: bool
    signed_date: date | None = None


class APCDeletion(BaseModel):
    confirm: str = Field(max_length=40)


def _platform_view(dealer):
    from .platform import dealers, governance, projection, shadow, status

    st = status.dealer_status(dealer)
    with Session(engine) as s:
        known = (get(s, "dealer", dealer, dealer) or {}).get("name") or dealer
    if not st:
        return {"connected": False, "dealer": dealer, "name": known, "apc": tekion.status()["apc"]}
    if st["name"] == dealer:  # connected without a name: show the dealer's own
        st["name"] = known
    with Session(engine) as s:
        candidates = projection.ro_candidates(s, dealer)
        outbox_items = sorted(all_records(s, "tekion_outbox", dealer), key=lambda r: r["created_at"], reverse=True)
    report = shadow.report(dealer)
    return dict(
        st,
        connected=True,
        apc=tekion.status()["apc"],
        modes=list(dealers.MODES),
        consent=governance.scopes(dealer),
        candidates=[{k: c.get(k) for k in ("id", "vehicle", "value", "date", "source", "notes", "created_at")} for c in candidates[:20]],
        outbox_items=[{k: r.get(k) for k in ("id", "vehicle", "stock", "created_at", "state", "attempts", "next_attempt_at", "reason", "delivered")} for r in outbox_items[:20]],
        shadow={k: report[k] for k in ("summary", "synthetic", "label", "evaluated")},
    )


@app.get("/api/integrations/apc/status")
def apc_status(a=Depends(actor)):
    """The Tekion sync view for the signed-in dealer (manager only)."""
    permit(a, ["manager"])
    return _platform_view(a["dealer"])


@app.post("/api/integrations/apc/connect")
def apc_connect(b: APCConnect, a=Depends(actor)):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    from .platform import dealers

    permit(a, ["manager"])
    try:
        ZoneInfo(b.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        fail("timezone", "Unknown time zone")
    dealers.connect(a["dealer"], mode=b.mode, timezone=b.timezone)
    return _platform_view(a["dealer"])


@app.post("/api/integrations/apc/mode")
def apc_mode(b: APCMode, a=Depends(actor)):
    from .platform import dealers

    permit(a, ["manager"])
    if not dealers.get(a["dealer"]):
        fail("not_connected", "Connect the dealer first", 409)
    dealers.update(a["dealer"], mode=b.mode)
    return _platform_view(a["dealer"])


@app.post("/api/integrations/apc/enabled")
def apc_enabled(b: APCEnabled, a=Depends(actor)):
    """Local kill switch: off stops reads and writes for this dealer at once."""
    from .platform import dealers

    permit(a, ["manager"])
    if not dealers.get(a["dealer"]):
        fail("not_connected", "Connect the dealer first", 409)
    dealers.set_enabled(a["dealer"], b.enabled)
    return _platform_view(a["dealer"])


@app.post("/api/integrations/apc/process")
def apc_process(a=Depends(actor)):
    """"Process now": drain pending events, retry due write-backs, refresh shadow results."""
    from .platform import dealers, outbox, shadow, worker

    permit(a, ["manager"])
    d = dealers.get(a["dealer"])
    if not d:
        fail("not_connected", "Connect the dealer first", 409)
    events = worker.drain(a["dealer"], limit=500, seconds=40)
    sent = outbox.run(a["dealer"])
    if d["mode"] == "shadow":
        shadow.refresh(a["dealer"])
    return dict(_platform_view(a["dealer"]), processed=events, outbox_run=sent)


@app.post("/api/integrations/apc/outbox/{id}/retry")
def apc_retry(id: str, a=Depends(actor)):
    from .platform import outbox

    permit(a, ["manager"])
    if not outbox.deliver(a["dealer"], id, force=True):
        fail("not_found", "Outbox entry not found", 404)
    return _platform_view(a["dealer"])


@app.get("/api/integrations/apc/shadow-report")
def apc_shadow_report(download: bool = False, a=Depends(actor)):
    from .platform import shadow

    permit(a, ["manager"])
    report = shadow.report(a["dealer"])
    if download:
        return JSONResponse(report, headers={"Content-Disposition": f'attachment; filename="shadow-report-{a["dealer"]}.json"'})
    return report


@app.post("/api/integrations/apc/consent")
def apc_consent(b: APCConsent, a=Depends(actor)):
    from .platform import dealers, governance

    permit(a, ["manager"])
    if not dealers.get(a["dealer"]):
        fail("not_connected", "Connect the dealer first", 409)
    if b.granted:
        governance.grant(a["dealer"], b.scope, str(b.signed_date or today()))
    else:
        governance.revoke(a["dealer"], b.scope)
    return _platform_view(a["dealer"])


@app.post("/api/integrations/apc/delete-dealer-data")
def apc_delete(b: APCDeletion, a=Depends(actor)):
    """Deletion request: a leaving dealer's platform rows and Tekion-sourced records go."""
    from .platform import governance

    permit(a, ["manager"])
    if b.confirm != a["dealer"]:
        fail("confirm", "Type the dealer ID to confirm deletion")
    return governance.delete_dealer(a["dealer"], a["role"])


class SampleFeed(BaseModel):
    extras: bool = False  # also send two duplicates and one record the checks must reject


@app.get("/api/integrations/apc/sandbox")
def apc_sandbox_view(a=Depends(actor)):
    """The synthetic sandbox dealer: last run, clean cars, readings, notes and rejections."""
    from .platform import sample_feed

    permit(a, ["manager"])
    return sample_feed.view()


@app.post("/api/integrations/apc/sample-feed")
def apc_sample_feed(b: SampleFeed, a=Depends(actor)):
    """Send the synthetic sample feed through the real pipeline, into the sandbox dealer only."""
    from .platform import sample_feed

    permit(a, ["manager"])
    run = sample_feed.send(a["role"], b.extras)
    return dict(sample_feed.view(), run=run)


@app.get("/api/integrations/apc/sandbox/sample.csv")
def apc_sandbox_csv():
    from .platform import sample_feed

    return Response(sample_feed.sample_csv(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="tekion_export_sample.csv"'})


@app.post("/api/integrations/apc/sandbox/csv")
def apc_sandbox_upload(b: ExportRows, a=Depends(actor)):
    """A DMS inventory export, imported for the sandbox dealer only."""
    from .platform import sample_feed

    permit(a, ["manager"])
    if not 1 <= len(b.rows) <= sample_feed.MAX_CSV_ROWS:
        fail("rows", f"Upload a CSV with 1 to {sample_feed.MAX_CSV_ROWS} rows")
    run = sample_feed.upload(a["role"], b.rows, b.filename)
    return dict(sample_feed.view(), run=run)


@app.post("/api/integrations/apc/sandbox/notes/{id}/confirm")
def apc_sandbox_confirm(id: str, a=Depends(actor)):
    from .platform import sample_feed

    permit(a, ["manager"])
    sample_feed.confirm(a["role"], id)
    return sample_feed.view()


@app.post("/api/integrations/apc/sandbox/learn")
def apc_sandbox_learn(a=Depends(actor)):
    """Refit a small challenger on the synthetic outcomes and compare it. Nothing goes live."""
    from .platform import learn, sample_feed

    permit(a, ["manager"])
    if not learn.enabled():
        fail("off", "This step is not switched on", 404)
    if learn.train() is None:
        fail("no_outcomes", "Send a sample Tekion feed first")
    return sample_feed.view()


@app.post("/api/integrations/apc/sandbox/clear")
def apc_sandbox_clear(a=Depends(actor)):
    from .platform import sample_feed

    permit(a, ["manager"])
    sample_feed.clear()
    return sample_feed.view()


def reseed_demo():
    """Delete dealer `demo` and seed it again. Seeded report ids and tokens are derived
    from vehicle ids, so printed QR codes keep working after a reset."""
    from .agent import checkpoint

    with engine.connect() as c:
        runs = [r[0] for r in c.execute(text("SELECT id FROM agent_runs WHERE dealer='demo'"))]
    checkpoint.forget(runs)
    platform_schema.purge("demo")
    with engine.begin() as c:
        serialize_write(c, "60s")
        delete_records(c, "demo")
        c.execute(text("DELETE FROM public_tokens WHERE dealer='demo'"))
        c.execute(text("DELETE FROM agent_steps WHERE dealer='demo'"))
        c.execute(text("DELETE FROM agent_runs WHERE dealer='demo'"))
        # Rate-limit rows are keyed by hashed client address, not by dealer.
        c.execute(text("DELETE FROM rate_limits"))
    seed()
    seed_warranty_examples()
    seed_semifinal_examples()
    seed_metadata()
    _seed_reports()


@app.post("/api/admin/reset-demo")
def reset_demo(request: Request):
    """Rehearsal reset. Exists only while ADMIN_TOKEN is set and demo mode is on."""
    expected = os.getenv("ADMIN_TOKEN", "")
    if not expected or os.getenv("DEMO_MODE", "true") != "true":
        fail("not_found", "Not found", 404)
    given = request.headers.get("x-admin-token", "")
    if not hmac.compare_digest(given.encode(), expected.encode()):
        fail("permission", "Admin token required", 403)
    reseed_demo()
    network_demo.reset()
    with Session(engine) as s:
        return {
            "status": "reset",
            "vehicles": len(all_records(s, "vehicle", "demo")),
            "reports": len(all_records(s, "report", "demo")),
            "as_of": str(today()),
        }


_seed_reports()

from . import predict  # noqa: E402,F401  (adds POST /api/predict)

# Tekion Battery Network (docs/finals/BATTERY_NETWORK.md). Off by default: every route below
# answers 404 until its flag is on. The bulk load itself needs DuckDB and runs in its own
# service (deploy/ingest/); it is served here only where DuckDB is installed, as on a laptop.
from .network import api as network_api  # noqa: E402
from .network import demo as network_demo  # noqa: E402

network_demo.seed()
app.include_router(network_api.router(actor, db, permit, vehicle, detail))
if importlib.util.find_spec("duckdb"):
    from .network import ingest_api

    app.include_router(ingest_api.router)
