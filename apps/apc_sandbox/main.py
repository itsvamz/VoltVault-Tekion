"""APC sandbox: a local stand-in for Tekion's Automotive Partner Cloud, with synthetic data.

Tekion's real endpoints are partner-gated. This sandbox implements the contract shape in
apps/api/app/platform/apc.py so the whole pipeline runs end to end without them. It is not
Tekion software and is not endorsed by Tekion. All data is synthetic.

    .venv/bin/uvicorn apps.apc_sandbox.main:app --port 8100

Provides:
- POST /oauth/token                               client-credentials token
- GET  /apc/v1/dealers/{dealer}/{resource}        inventory, repair-orders, deals; paged,
                                                  modified_since cursor, 429 + Retry-After
- POST /apc/v1/dealers/{dealer}/appraisals        appraisal write-back (Idempotency-Key)
- POST /sandbox/dealers/{dealer}/deliver          webhook delivery: HMAC-signed, retried,
                                                  with optional duplicates and reordering
- POST /sandbox/dealers/{dealer}/enabled          per-dealer switch (also sent as a webhook)
- GET  /sandbox/dealers/{dealer}/appraisals       what VoltVault wrote back

Settings (environment):
  SANDBOX_CLIENT_ID / SANDBOX_CLIENT_SECRET   token credentials (defaults for local use)
  SANDBOX_WEBHOOK_SECRET                      HMAC key; must equal the API's APC_WEBHOOK_SECRET
  SANDBOX_WEBHOOK_URL                         target, with {dealer}; default the local API
  SANDBOX_RATE_LIMIT                          requests per second per token (default 5)
  SANDBOX_DUPLICATE_RATE / SANDBOX_REORDER    default webhook behaviour (0.1 / true)
  SANDBOX_DATA                                generated data file (default data/sandbox/apc_sandbox.json)
"""

import base64
import hashlib
import hmac
import json
import math
import os
import random
import secrets
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, Form, Header, HTTPException, Request
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
RESOURCES = {"inventory": ("inventory", "vehicleId"), "repair-orders": ("repair_orders", "repairOrderId"), "deals": ("deals", "dealId")}
SCHEMA = "voltvault.battery-appraisal.v1"


def _env(name, default):
    return os.getenv(name, "").strip() or default


class Sandbox:
    """All sandbox state, in memory. Tests swap `clock`, `sleep` and `http`."""

    def __init__(self, data=None):
        self.clock = time.monotonic
        self.wall = time.time
        self.sleep = time.sleep
        self.http = None
        self.reset(data)

    def reset(self, data=None):
        if data is None:
            path = Path(_env("SANDBOX_DATA", str(ROOT / "data" / "sandbox" / "apc_sandbox.json")))
            data = json.loads(path.read_text())
        self.data = {d["id"]: d for d in data["dealers"]}
        self.enabled = {d: True for d in self.data}
        self.tokens = {}
        self.windows = {}
        self.appraisals = {d: [] for d in self.data}
        self.idempotency = {}
        self.cursor = {d: 0 for d in self.data}
        self.deliveries = []
        self.rng = random.Random(7)
        self.rate_limit = int(_env("SANDBOX_RATE_LIMIT", "5"))
        self.client_id = _env("SANDBOX_CLIENT_ID", "voltvault-sandbox")
        self.client_secret = _env("SANDBOX_CLIENT_SECRET", "sandbox-secret")
        self.webhook_secret = _env("SANDBOX_WEBHOOK_SECRET", "")
        self.webhook_url = _env("SANDBOX_WEBHOOK_URL", "http://127.0.0.1:8000/api/integrations/apc/webhooks/{dealer}")


state = Sandbox()
app = FastAPI(title="APC sandbox (synthetic, not Tekion)", version="0.1.0")


def _fail(status, code, message, headers=None):
    raise HTTPException(status, detail={"code": code, "message": message}, headers=headers)


@app.get("/sandbox/health")
def health():
    return {"status": "ok", "synthetic": True, "dealers": sorted(state.data)}


@app.post("/oauth/token")
def token(grant_type: str = Form(...), client_id: str = Form(...), client_secret: str = Form(...)):
    if grant_type != "client_credentials":
        _fail(400, "unsupported_grant_type", "Only client_credentials is supported")
    if not (hmac.compare_digest(client_id, state.client_id) and hmac.compare_digest(client_secret, state.client_secret)):
        _fail(401, "invalid_client", "Unknown client")
    t = secrets.token_urlsafe(24)
    state.tokens[t] = state.wall() + 3600
    return {"access_token": t, "token_type": "Bearer", "expires_in": 3600}


def _authorize(authorization, dealer):
    t = (authorization or "").removeprefix("Bearer ").strip()
    if state.tokens.get(t, 0) < state.wall():
        _fail(401, "invalid_token", "Token missing or expired")
    if dealer not in state.data:
        _fail(404, "unknown_dealer", "Unknown dealer")
    if not state.enabled[dealer]:
        _fail(403, "dealer_disabled", "This dealer has disabled the app")
    # Fixed one-second windows per token: over the limit gets 429 with Retry-After.
    now = state.clock()
    window = math.floor(now)
    start, count = state.windows.get(t, (window, 0))
    if start != window:
        start, count = window, 0
    if count >= state.rate_limit:
        retry = max(1, math.ceil(start + 1 - now))
        _fail(429, "rate_limited", "Too many requests", {"Retry-After": str(retry)})
    state.windows[t] = (start, count + 1)


def _cursor(offset):
    return base64.urlsafe_b64encode(json.dumps({"o": offset}).encode()).decode()


@app.get("/apc/v1/dealers/{dealer}/{resource}")
def list_records(dealer: str, resource: str, modified_since: str | None = None, cursor: str | None = None, limit: int = 50, authorization: str | None = Header(default=None)):
    if resource not in RESOURCES:
        _fail(404, "unknown_resource", "Unknown resource")
    _authorize(authorization, dealer)
    key, id_field = RESOURCES[resource]
    items = sorted(state.data[dealer][key], key=lambda r: (r["modifiedTime"], r[id_field]))
    if modified_since:
        items = [r for r in items if r["modifiedTime"] >= modified_since.replace("+00:00", "Z")]
    try:
        offset = json.loads(base64.urlsafe_b64decode(cursor))["o"] if cursor else 0
    except (ValueError, KeyError):
        _fail(400, "bad_cursor", "Cursor is not valid")
    limit = max(1, min(limit, 100))
    page = items[offset : offset + limit]
    more = offset + limit < len(items)
    return {"items": page, "next_cursor": _cursor(offset + limit) if more else None, "synthetic": True}


@app.post("/apc/v1/dealers/{dealer}/appraisals", status_code=201)
async def write_back(dealer: str, request: Request, authorization: str | None = Header(default=None), idempotency_key: str | None = Header(default=None)):
    _authorize(authorization, dealer)
    if not idempotency_key:
        _fail(400, "idempotency_key_required", "Send an Idempotency-Key header")
    payload = await request.json()
    if payload.get("schema") != SCHEMA:
        _fail(422, "schema", "Unsupported appraisal schema")
    prior = state.idempotency.get((dealer, idempotency_key))
    if prior:
        return {"appraisalId": prior, "duplicate": True}
    aid = f"sbx-appr-{len(state.appraisals[dealer]) + 1:05d}"
    state.idempotency[(dealer, idempotency_key)] = aid
    state.appraisals[dealer].append({"appraisalId": aid, "idempotencyKey": idempotency_key, "payload": payload, "receivedAt": state.wall()})
    return {"appraisalId": aid, "duplicate": False}


@app.get("/sandbox/dealers/{dealer}/appraisals")
def received(dealer: str):
    if dealer not in state.data:
        _fail(404, "unknown_dealer", "Unknown dealer")
    return {"items": state.appraisals[dealer]}


# --- webhooks -----------------------------------------------------------------------------


def sign(body, timestamp):
    mac = hmac.new(state.webhook_secret.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def send(dealer, event, retries=3):
    """POST one event; retry non-2xx with backoff (0.5 s, 1 s, 2 s). Returns the log entry."""
    body = json.dumps(event, separators=(",", ":")).encode()
    url = state.webhook_url.replace("{dealer}", dealer)
    attempts = []
    for i in range(retries + 1):
        stamp = int(state.wall())
        headers = {"Content-Type": "application/json", "X-APC-Signature": sign(body, stamp), "X-APC-Timestamp": str(stamp), "X-APC-Event-Id": event["eventId"]}
        try:
            r = (state.http or httpx).post(url, content=body, headers=headers, timeout=10)
            attempts.append(r.status_code)
            if r.status_code < 300 or r.status_code in (401, 403, 404):
                break  # done, or a client error a retry would not fix
        except httpx.HTTPError as e:
            attempts.append(type(e).__name__)
        if i < retries:
            state.sleep(0.5 * 2**i)
    entry = {"dealer": dealer, "event_id": event["eventId"], "type": event["eventType"], "attempts": attempts}
    state.deliveries.append(entry)
    return entry


class Deliver(BaseModel):
    limit: int = Field(default=500, ge=1, le=5000)
    duplicate_rate: float | None = Field(default=None, ge=0, le=1)
    reorder: bool | None = None


@app.post("/sandbox/dealers/{dealer}/deliver")
def deliver(dealer: str, b: Deliver | None = None):
    """Send the dealer's next events. Reordering shuffles them in windows of three;
    duplicates resend some events a second time."""
    b = b or Deliver()
    if dealer not in state.data:
        _fail(404, "unknown_dealer", "Unknown dealer")
    if not state.webhook_secret:
        _fail(409, "not_configured", "Set SANDBOX_WEBHOOK_SECRET")
    if not state.enabled[dealer]:
        return {"sent": 0, "reason": "dealer disabled"}
    dup = float(_env("SANDBOX_DUPLICATE_RATE", "0.1")) if b.duplicate_rate is None else b.duplicate_rate
    reorder = (_env("SANDBOX_REORDER", "true") == "true") if b.reorder is None else b.reorder
    start = state.cursor[dealer]
    batch = state.data[dealer]["events"][start : start + b.limit]
    state.cursor[dealer] = start + len(batch)
    order = list(batch)
    if reorder:
        order = [e for i in range(0, len(order), 3) for e in state.rng.sample(order[i : i + 3], len(order[i : i + 3]))]
    log = []
    for event in order:
        log.append(send(dealer, event))
        if state.rng.random() < dup:
            log.append(dict(send(dealer, event), duplicate=True))
    return {"sent": len(log), "remaining": len(state.data[dealer]["events"]) - state.cursor[dealer], "log": log}


class Enabled(BaseModel):
    enabled: bool


@app.post("/sandbox/dealers/{dealer}/enabled")
def set_enabled(dealer: str, b: Enabled):
    """The dealer's switch in APC. Turning it off stops API access at once and sends an
    app.disabled event, so VoltVault stops reads and writes too."""
    if dealer not in state.data:
        _fail(404, "unknown_dealer", "Unknown dealer")
    state.enabled[dealer] = b.enabled
    event = {"eventId": f"ctl-{dealer}-{secrets.token_hex(6)}", "eventType": "app.enabled" if b.enabled else "app.disabled", "dealerId": dealer, "occurredAt": None, "data": {}, "synthetic": True}
    sent = send(dealer, event) if state.webhook_secret else None
    return {"dealer": dealer, "enabled": b.enabled, "webhook": sent}


@app.post("/sandbox/reset")
def reset():
    state.reset()
    return {"status": "reset"}
