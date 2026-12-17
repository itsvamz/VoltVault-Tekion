"""Webhook receiver: verify the signature, write one durable raw event, acknowledge.

    POST /api/integrations/apc/webhooks/{dealer}

The signature is an HMAC-SHA256 of "<timestamp>.<raw body>" with APC_WEBHOOK_SECRET,
sent as `X-APC-Signature: sha256=<hex>` with `X-APC-Timestamp` (TECH_PLAN "Security":
webhook signatures verified; failures rejected and logged). Timestamps older than five
minutes are refused, so a captured request cannot be replayed later.

The event id is stored once per dealer and source; a repeat is acknowledged and dropped.
Non-EV records are dropped here and never stored. Customer contact fields are removed
before the write. Mapping happens later, in the worker.
"""

import hashlib
import hmac
import json
import logging
import os
import time
import uuid

from sqlalchemy import text

from ..store import now
from . import apc, dealers
from .schema import scoped

log = logging.getLogger("voltvault.platform.webhooks")
TOLERANCE_SECONDS = 300


def secret():
    return os.getenv("APC_WEBHOOK_SECRET", "").strip()


def sign(key, timestamp, body):
    mac = hmac.new(key.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def verify(headers, body, key, clock=time.time):
    given = headers.get(apc.SIGNATURE_HEADER.lower()) or headers.get(apc.SIGNATURE_HEADER) or ""
    stamp = headers.get(apc.TIMESTAMP_HEADER.lower()) or headers.get(apc.TIMESTAMP_HEADER) or ""
    try:
        age = abs(clock() - int(stamp))
    except ValueError:
        return False
    if age > TOLERANCE_SECONDS:
        return False
    return hmac.compare_digest(given.encode(), sign(key, stamp, body).encode())


def ingest(c, dealer, source, event_id, event_type, occurred_at, payload, status="pending"):
    """Store one raw event. Returns its id, or None when the event id is already stored."""
    rid = uuid.uuid4().hex
    row = c.execute(
        text(
            "INSERT INTO raw_events (id, dealer_id, source, event_id, type, occurred_at, received_at, payload, status, attempts) "
            "VALUES (:id, :d, :s, :e, :t, :o, :r, :p, :st, 0) "
            "ON CONFLICT (dealer_id, source, event_id) DO NOTHING RETURNING id"
        ),
        {"id": rid, "d": dealer, "s": source, "e": event_id, "t": event_type, "o": occurred_at if apc._timestamp(occurred_at) else None, "r": now(), "p": json.dumps(payload), "st": status},
    ).first()
    return row[0] if row else None


def accept(c, dealer, kind, event, event_id, event_type, occurred_at, data):
    """The receiver's rules for one verified event: drop non-EV records, take out contact
    details, store it once. Returns ("dropped" | "duplicate" | "stored", id)."""
    if kind and apc.keeps(kind, data) is False:
        return "dropped", None
    payload = {"data": apc.strip_pii(data), "synthetic": bool(event.get("synthetic") or data.get("synthetic"))}
    rid = ingest(c, dealer, "apc", event_id, event_type, occurred_at, payload)
    return ("stored", rid) if rid else ("duplicate", None)


def receive(dealer, headers, body):
    """Returns (http_status, response body). Never raises for a bad request."""
    key = secret()
    if not key:
        return 503, {"code": "not_configured", "message": "Webhooks are not configured"}
    if not verify(headers, body, key):
        log.warning("APC webhook rejected: bad signature or timestamp (dealer %s)", dealer)
        dealers.bump_rejections(dealer)
        return 401, {"code": "signature", "message": "Signature verification failed"}
    try:
        event = json.loads(body)
        event_id, event_type, event_dealer, occurred_at, data = apc.envelope(event)
    except (ValueError, AttributeError):
        return 400, {"code": "body", "message": "Body is not an APC event"}
    if event_dealer != dealer or not event_id:
        return 400, {"code": "body", "message": "Event dealer or id does not match"}
    d = dealers.get(dealer)
    if not d:
        return 404, {"code": "not_connected", "message": "Dealer is not connected"}
    kind = apc.EVENT_TYPES.get(event_type)
    with scoped(dealer, write=False) as c:
        if kind == "control":
            # The dealer switched VoltVault off (or on) in APC: applies immediately.
            dealers.set_enabled(dealer, event_type == "app.enabled", c)
            ingest(c, dealer, "apc", event_id, event_type, occurred_at, {"synthetic": bool(event.get("synthetic"))}, status="done")
            return 200, {"status": "applied", "enabled": event_type == "app.enabled"}
        if not d["enabled"]:
            return 403, {"code": apc.DISABLED_CODE, "message": "Dealer has disabled VoltVault"}
        outcome, rid = accept(c, dealer, kind, event, event_id, event_type, occurred_at, data)
        if outcome == "dropped":
            return 200, {"status": "dropped", "reason": "not an EV"}
        dealers.update(dealer, c, last_event_at=now())
    if outcome == "duplicate":
        return 200, {"status": "duplicate"}
    from . import queue

    queue.backend().publish(dealer, rid)  # after the commit: the event is already durable
    return 200, {"status": "stored", "id": rid}
