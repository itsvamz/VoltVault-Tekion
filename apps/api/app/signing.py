"""Signed staff sessions, shared by the API and the bulk ingest function.

Sessions are signed rather than stored: serverless instances do not share a filesystem, so a
database-backed token would not survive the next request. The built-in key is public (it is in
this repository), so it is only acceptable while anyone may pick a demo role anyway. Outside demo
mode, no secret means no sessions."""

import base64
import hashlib
import hmac
import json
import os

SESSION_SECRET = os.getenv("SESSION_SECRET", "").encode() or (
    b"voltvault-demo-session-key" if os.getenv("DEMO_MODE", "true") == "true" else b""
)
PRODUCTION_URL = "https://volt-vault-tekion.vercel.app"
PREVIEW_ORIGIN = r"https://.*-vamika-mendirattas-projects\.vercel\.app"


def allowed_origins():
    extra = os.getenv("PUBLIC_BASE_URL")
    return ["http://localhost:5173", "http://127.0.0.1:5173", PRODUCTION_URL] + ([extra] if extra else [])


def _b64(raw: bytes) -> bytes:
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


def sign(payload: dict, secret: bytes) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    sig = _b64(hmac.new(secret, body, hashlib.sha256).digest())
    return (body + b"." + sig).decode()


def verify(token: str, secret: bytes):
    if not secret:
        return None
    try:
        body, sig = token.encode().split(b".", 1)
    except ValueError:
        return None
    expected = _b64(hmac.new(secret, body, hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(body + b"=" * (-len(body) % 4)))
    except Exception:
        return None
