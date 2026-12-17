"""Dealer status view and alerts (TECH_PLAN "Observability").

Per dealer: event delay, the unmapped records list, outbox backlog, last successful
sync, the model versions in use, and the rollout mode with its write-back status.

Thresholds raise in-app alerts (one open alert per kind, cleared when the condition
clears). When ALERT_EMAIL and SMTP_HOST are set, each new alert is also emailed once.
docs/runbook.md says what to do for each.
"""

import logging
import os
import smtplib
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage

from sqlalchemy import text

from .. import registry
from ..store import now
from . import dealers, outbox
from .schema import as_iso, scoped

log = logging.getLogger("voltvault.platform.alerts")

THRESHOLDS = {
    "event_delay_seconds": 300,  # TECH_PLAN: event-to-app delay under 5 minutes
    "outbox_waiting_seconds": 300,  # write-back target is 1 minute; alert at 5
    "outbox_backlog": 10,
}
WRITE_BACK = {
    "sandbox": "Posts approved appraisals to the APC sandbox",
    "shadow": "Shadow: computes and compares, posts nothing",
    "write_back": "Posts each appraisal a manager approves",
    "pilot": "Pilot: posts each appraisal a manager approves",
}


def _age(iso, at):
    iso = as_iso(iso)
    if not iso:
        return None
    return max(0, round((at - datetime.fromisoformat(iso)).total_seconds()))


def dealer_status(dealer, at=None):
    at = at or datetime.now(timezone.utc)
    d = dealers.get(dealer)
    if not d:
        return None
    with scoped(dealer, write=False) as c:
        counts = dict(c.execute(text("SELECT status, COUNT(*) FROM raw_events WHERE dealer_id=:d GROUP BY status"), {"d": dealer}).all())
        oldest = c.execute(text("SELECT MIN(received_at) FROM raw_events WHERE dealer_id=:d AND status IN ('pending', 'processing')"), {"d": dealer}).scalar()
        errors = [
            dict(zip(("id", "event_type", "record_ref", "reason", "created_at"), r))
            for r in c.execute(
                text("SELECT id, event_type, record_ref, reason, created_at FROM platform_errors WHERE dealer_id=:d AND resolved_at IS NULL ORDER BY created_at DESC LIMIT 50"),
                {"d": dealer},
            )
        ]
        error_count = c.execute(text("SELECT COUNT(*) FROM platform_errors WHERE dealer_id=:d AND resolved_at IS NULL"), {"d": dealer}).scalar()
        clean = {t: c.execute(text(f"SELECT COUNT(*) FROM {t} WHERE dealer_id=:d"), {"d": dealer}).scalar() for t in ("vehicles", "service_visits", "battery_readings", "deals", "appraisals")}
    backlog = outbox.backlog(dealer)
    last_sync = max(filter(None, [d["last_processed_at"], d["last_reconcile_at"], d["last_delivery_at"]]), default=None)
    st = {
        "dealer": dealer,
        "name": d["name"],
        "mode": d["mode"],
        "enabled": d["enabled"],
        "timezone": d["timezone"],
        "write_back": WRITE_BACK[d["mode"]] if d["enabled"] else "Off: the dealer disabled VoltVault",
        "event_delay_seconds": _age(oldest, at) or 0,
        "events": {k: counts.get(k, 0) for k in ("pending", "processing", "done", "dropped", "stale", "error")},
        "unmapped": errors,
        "unmapped_count": error_count,
        "outbox": dict(backlog, oldest_waiting_seconds=_age(backlog["oldest_waiting_at"], at)),
        "last_event_at": d["last_event_at"],
        "last_successful_sync": last_sync,
        "last_reconcile_at": d["last_reconcile_at"],
        "rejected_signatures": d["rejected_signatures"],
        "clean_rows": clean,
        "model_versions": registry.versions(),
        "thresholds": THRESHOLDS,
    }
    st["alerts"] = evaluate(dealer, st)
    return st


def conditions(st):
    """kind -> message for every threshold crossed."""
    out = {}
    if st["event_delay_seconds"] > THRESHOLDS["event_delay_seconds"]:
        out["event_delay"] = f"Events are waiting {st['event_delay_seconds'] // 60} min to be processed (target under 5 min)."
    waiting = st["outbox"]["oldest_waiting_seconds"]
    if waiting is not None and waiting > THRESHOLDS["outbox_waiting_seconds"]:
        out["outbox_delay"] = f"An approved appraisal has waited {waiting // 60} min to sync to Tekion."
    if st["outbox"]["waiting"] + st["outbox"]["failed"] > THRESHOLDS["outbox_backlog"]:
        out["outbox_backlog"] = f"{st['outbox']['waiting'] + st['outbox']['failed']} appraisals are waiting to sync."
    if st["outbox"]["failed"]:
        out["outbox_failed"] = f"{st['outbox']['failed']} appraisals stopped retrying. Retry them after checking Tekion."
    if st["unmapped_count"]:
        out["unmapped"] = f"{st['unmapped_count']} records could not be mapped. See the list."
    if not st["enabled"]:
        out["disabled"] = "The dealer has disabled VoltVault. Nothing is read or written."
    if st["rejected_signatures"]:
        out["signatures"] = f"{st['rejected_signatures']} webhook requests failed signature checks."
    return out


def evaluate(dealer, st):
    """Open new alerts, clear resolved ones, email new ones. Returns open alerts."""
    current = conditions(st)
    new = []
    with scoped(dealer) as c:
        open_rows = {r[1]: r[0] for r in c.execute(text("SELECT id, kind FROM platform_alerts WHERE dealer_id=:d AND cleared_at IS NULL"), {"d": dealer})}
        for kind, alert_id in open_rows.items():
            if kind not in current:
                c.execute(text("UPDATE platform_alerts SET cleared_at=:t WHERE id=:i AND dealer_id=:d"), {"t": now(), "i": alert_id, "d": dealer})
        for kind, message in current.items():
            if kind not in open_rows:
                aid = uuid.uuid4().hex
                c.execute(
                    text("INSERT INTO platform_alerts (id, dealer_id, kind, message, created_at, emailed) VALUES (:i, :d, :k, :m, :t, 0)"),
                    {"i": aid, "d": dealer, "k": kind, "m": message, "t": now()},
                )
                new.append({"id": aid, "kind": kind, "message": message})
    for alert in new:
        if send_email(dealer, alert):
            with scoped(dealer) as c:
                c.execute(text("UPDATE platform_alerts SET emailed=1 WHERE id=:i AND dealer_id=:d"), {"i": alert["id"], "d": dealer})
    with scoped(dealer, write=False) as c:
        return [
            dict(zip(("id", "kind", "message", "created_at", "emailed"), r))
            for r in c.execute(text("SELECT id, kind, message, created_at, emailed FROM platform_alerts WHERE dealer_id=:d AND cleared_at IS NULL ORDER BY created_at"), {"d": dealer})
        ]


def email_configured():
    return bool(os.getenv("ALERT_EMAIL", "").strip() and os.getenv("SMTP_HOST", "").strip())


def send_email(dealer, alert, smtp=None):
    if not email_configured():
        return False
    smtp = smtp or smtplib.SMTP
    msg = EmailMessage()
    msg["Subject"] = f"VoltVault alert ({dealer}): {alert['kind'].replace('_', ' ')}"
    msg["From"] = os.getenv("SMTP_FROM", "").strip() or os.environ["ALERT_EMAIL"]
    msg["To"] = os.environ["ALERT_EMAIL"]
    msg.set_content(f"{alert['message']}\n\nSee the Tekion data integration page and docs/runbook.md.")
    try:
        with smtp(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=10) as server:
            if os.getenv("SMTP_STARTTLS", "true") != "false":
                server.starttls()
            if os.getenv("SMTP_USER", "").strip():
                server.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
            server.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException) as e:
        log.warning("Alert email failed: %s", type(e).__name__)
        return False
