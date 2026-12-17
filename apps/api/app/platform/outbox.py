"""Write-back outbox: approved appraisals -> Tekion, with retries.

Each approved appraisal is one outbox record (records kind `tekion_outbox`), written in
the same transaction as the decision. Delivery happens afterwards, outside any write
lock, so a slow or failing Tekion never holds up the app:

    held      APC is not configured: the payload waits in the outbox (exports mode)
    waiting   due for (another) attempt at next_attempt_at: "Waiting to sync" in the UI
    shadow    the dealer is in shadow mode: nothing is posted
    sent      Tekion acknowledged it
    failed    MAX_ATTEMPTS reached; an alert is raised and a manager can retry

Retries back off exponentially (30 s, 1 min, 2 min ... capped at 1 h). Every attempt for
one appraisal version sends the same Idempotency-Key, so a retry after a lost response
never creates a second appraisal in Tekion. A disabled dealer's appraisals stay waiting
and are not sent; they go when the dealer turns VoltVault back on.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..adapters import tekion
from ..store import all_records, engine, get, now, put, serialize_write
from . import dealers

BASE_DELAY = 30
MAX_DELAY = 3600
MAX_ATTEMPTS = 10
BACKLOG_STATES = ("waiting", "failed")
# HTTP client for deliveries; None means a new httpx client per attempt. Tests and the
# local runner point it at the sandbox app.
CLIENT = None


def backoff(attempts):
    """Seconds before attempt `attempts + 1`."""
    return min(BASE_DELAY * 2 ** max(0, attempts - 1), MAX_DELAY)


def _now():
    return datetime.now(timezone.utc)


def idempotency_key(dealer, outbox_id, version):
    return f"voltvault:{dealer}:{outbox_id}:v{version}"


def enqueue(s, dealer, outbox_id, vehicle, payload, version=1):
    """Write the outbox record inside the caller's transaction. Returns the record.
    Call deliver(dealer, outbox_id) after the transaction commits."""
    record = {
        "id": outbox_id,
        "vehicle": vehicle["id"],
        "stock": vehicle["stock"],
        "created_at": payload["created_at"],
        "payload": payload,
        "version": version,
        "idempotency_key": idempotency_key(dealer, outbox_id, version),
        "attempts": 0,
        "delivered": False,
        "channel": "outbox",
    }
    if not tekion.apc_configured():
        record.update(state="held", reason="APC not configured")
    else:
        record.update(state="waiting", reason="Waiting to sync", next_attempt_at=now())
    put(s, "tekion_outbox", outbox_id, record, dealer)
    _record_appraisal(s, dealer, outbox_id, vehicle, payload)
    return record


def _record_appraisal(s, dealer, outbox_id, vehicle, payload):
    """The `appraisals` clean table (data contract): one row per approved appraisal, the
    label source for Model P once the traded car sells."""
    from .schema import scope
    from .worker import upsert

    c = s.connection()
    scope(c, dealer)
    a = payload.get("appraisal") or {}
    low, high = (a.get("suggested_range") or [None, None])[:2]
    decision = payload.get("decision") or {}
    upsert(
        c,
        "appraisals",
        dealer,
        {
            "appraisal_id": outbox_id,
            "vin": vehicle["vin"],
            "model_versions": payload.get("models") or {},
            "inputs": {"starting_value": a.get("starting_value"), "health_range": (payload.get("battery") or {}).get("health_range"), "policy_version": a.get("policy_version")},
            "offer_low": low,
            "offer_high": high,
            "accepted": decision.get("accepted"),
            "approver": decision.get("approved_by") or "manager",
            "modified_at": payload["created_at"],
        },
        {"source": "voltvault", "received_at": now(), "raw_event_id": None, "synthetic": int(bool(vehicle.get("synthetic")))},
    )


def _gate(dealer):
    """None when posting is allowed; else (state, reason). A dealer not on the platform
    keeps the original behaviour: post when APC is configured."""
    d = dealers.get(dealer)
    if d is None:
        return None
    if not d["enabled"]:
        return "waiting", "Dealer has disabled VoltVault; not sent"
    if d["mode"] == "shadow":
        return "shadow", "Shadow mode: nothing is posted"
    return None


def deliver(dealer, outbox_id, client=None, force=False):
    """One delivery attempt, if the record is due. Returns the updated record."""
    with Session(engine) as s:
        r = get(s, "tekion_outbox", outbox_id, dealer)
    if not r or r.get("state") not in ("waiting", "failed") or not tekion.apc_configured():
        return r
    if not force and r.get("state") == "failed":
        return r
    if not force and r.get("next_attempt_at") and r["next_attempt_at"] > now():
        return r
    gate = _gate(dealer)
    if gate:
        update = {"state": gate[0], "reason": gate[1]}
    else:
        result = tekion.push(r["payload"], client=client or CLIENT, idempotency_key=r["idempotency_key"], dealer=dealer)
        attempts = r.get("attempts", 0) + 1
        update = {"attempts": attempts, "last_attempt_at": now(), "channel": result["channel"]}
        if result["delivered"]:
            update.update(state="sent", delivered=True, delivered_at=now(), reason=None, next_attempt_at=None)
        elif result.get("disabled"):
            dealers.set_enabled(dealer, False) if dealers.get(dealer) else None
            update.update(state="waiting", attempts=attempts - 1, reason=result["reason"])
        else:
            failed = attempts >= MAX_ATTEMPTS
            update.update(
                state="failed" if failed else "waiting",
                reason=result.get("reason"),
                next_attempt_at=None if failed else (_now() + timedelta(seconds=backoff(attempts))).isoformat(),
            )
    with Session(engine) as s:
        serialize_write(s, dealer=dealer)
        current = get(s, "tekion_outbox", outbox_id, dealer)
        if current.get("state") == "sent":  # another worker got there first
            return current
        current.update(update)
        put(s, "tekion_outbox", outbox_id, current, dealer)
        s.commit()
    if update.get("state") == "sent" and dealers.get(dealer):
        dealers.update(dealer, last_delivery_at=now())
    return current


def due(dealer):
    with Session(engine) as s:
        items = all_records(s, "tekion_outbox", dealer)
    t = now()
    return [r["id"] for r in items if r.get("state") == "waiting" and (r.get("next_attempt_at") or "") <= t]


def run(dealer=None, client=None):
    """Attempt every due record (one dealer, or every dealer on the platform)."""
    targets = [dealer] if dealer else [d["dealer_id"] for d in dealers.all_dealers()]
    counts = {}
    for d in targets:
        for oid in due(d):
            r = deliver(d, oid, client=client)
            counts[r["state"]] = counts.get(r["state"], 0) + 1
    return counts


def backlog(dealer):
    with Session(engine) as s:
        items = all_records(s, "tekion_outbox", dealer)
    waiting = [r for r in items if r.get("state") in BACKLOG_STATES]
    oldest = min((r["created_at"] for r in waiting), default=None)
    return {
        "waiting": sum(r.get("state") == "waiting" for r in items),
        "failed": sum(r.get("state") == "failed" for r in items),
        "held": sum(r.get("state", "held") == "held" for r in items),
        "shadow": sum(r.get("state") == "shadow" for r in items),
        "sent": sum(r.get("state") == "sent" or bool(r.get("delivered")) for r in items),
        "oldest_waiting_at": oldest,
    }
