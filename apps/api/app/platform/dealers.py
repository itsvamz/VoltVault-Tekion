"""Dealers on the platform: connection, rollout mode and the kill switch.

Modes (TECH_PLAN "Rollout"): sandbox -> shadow -> write_back -> pilot.
  sandbox     connected to the APC sandbox; appraisals post to it after approval
  shadow      read-only: appraisals are computed and compared, nothing is posted
  write_back  approved appraisals post to Tekion; a manager approves every one
  pilot       as write_back, for the 5-20 dealer pilot
The kill switch (`enabled`) stops reads and writes for the dealer at once: the receiver
refuses its events, the worker and puller skip it, and the outbox holds its appraisals.
"""

import json

from sqlalchemy import text

from .. import core_schema
from ..store import engine, now
from .schema import scoped

MODES = ("sandbox", "shadow", "write_back", "pilot")
POSTING_MODES = ("sandbox", "write_back", "pilot")
DEFAULT_TIMEZONE = "America/Chicago"
# Holds the synthetic records that the "Tekion data integration" page sends (sample_feed.py).
SANDBOX_DEALER = "tekion-sandbox"
FIELDS = (
    "dealer_id", "name", "mode", "enabled", "timezone", "cursors", "created_at", "updated_at",
    "disabled_at", "last_event_at", "last_processed_at", "last_reconcile_at", "last_delivery_at",
    "last_archived_day", "rejected_signatures",
)


def _row(r):
    d = dict(zip(FIELDS, r))
    d["enabled"] = bool(d["enabled"])
    d["cursors"] = json.loads(d["cursors"] or "{}")
    return d


def get(dealer, c=None):
    sql = text(f"SELECT {', '.join(FIELDS)} FROM platform_dealers WHERE dealer_id=:d")
    if c is not None:
        r = c.execute(sql, {"d": dealer}).first()
    else:
        with engine.connect() as conn:
            r = conn.execute(sql, {"d": dealer}).first()
    return _row(r) if r else None


def all_dealers():
    with engine.connect() as c:
        return [_row(r) for r in c.execute(text(f"SELECT {', '.join(FIELDS)} FROM platform_dealers ORDER BY dealer_id"))]


def connect(dealer, name=None, mode="sandbox", timezone=DEFAULT_TIMEZONE):
    """Register a dealer (idempotent). A new dealer starts enabled in the given mode."""
    if mode not in MODES:
        raise ValueError("Unknown mode")
    with scoped(dealer) as c:
        if not get(dealer, c):
            t = now()
            c.execute(
                text(
                    "INSERT INTO platform_dealers (dealer_id, name, mode, enabled, timezone, cursors, created_at, updated_at, rejected_signatures) "
                    "VALUES (:d, :n, :m, 1, :tz, '{}', :t, :t, 0)"
                ),
                {"d": dealer, "n": name or dealer, "m": mode, "tz": timezone, "t": t},
            )
            _copy_switches(dealer, c)
    return get(dealer)


def _copy_switches(dealer, c):
    """Mode and the kill switch are also on core.dealer while the app writes both."""
    if core_schema.writing(c):
        with core_schema.scoped(c, dealer) as t:
            core_schema.dealer_switches(c, t)


def update(dealer, c=None, **fields):
    allowed = {"name", "mode", "enabled", "timezone", "cursors", "disabled_at", "last_event_at", "last_processed_at", "last_reconcile_at", "last_delivery_at", "last_archived_day"}
    assert set(fields) <= allowed, set(fields) - allowed
    if "mode" in fields and fields["mode"] not in MODES:
        raise ValueError("Unknown mode")
    values = {k: (json.dumps(v) if k == "cursors" else int(v) if k == "enabled" else v) for k, v in fields.items()}
    values.update(d=dealer, updated_at=now())
    sql = text(f"UPDATE platform_dealers SET {', '.join(f'{k}=:{k}' for k in fields)}, updated_at=:updated_at WHERE dealer_id=:d")
    if c is not None:
        _apply(dealer, c, sql, values, fields)
        return
    with scoped(dealer) as conn:
        _apply(dealer, conn, sql, values, fields)


def _apply(dealer, c, sql, values, fields):
    c.execute(sql, values)
    if {"mode", "enabled"} & set(fields):
        _copy_switches(dealer, c)


def set_enabled(dealer, enabled, c=None):
    update(dealer, c, enabled=enabled, disabled_at=None if enabled else now())


def active(dealer, c=None):
    """Connected and switched on."""
    d = get(dealer, c)
    return bool(d and d["enabled"])


def may_post(dealer, c=None):
    d = get(dealer, c)
    return bool(d and d["enabled"] and d["mode"] in POSTING_MODES)


def bump_rejections(dealer):
    with engine.begin() as c:
        c.execute(text("UPDATE platform_dealers SET rejected_signatures = rejected_signatures + 1 WHERE dealer_id=:d"), {"d": dealer})
