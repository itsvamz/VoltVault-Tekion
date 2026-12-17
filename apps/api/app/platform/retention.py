"""How long data is kept (FULL_PLAN step 12). Off unless RETENTION=on; dealers must agree first.

    RAW_EVENT_DAYS   90    raw events stay in the database this long, then only in the archive
    ACCESS_LOG_DAYS  365   then access-log rows are deleted

A day of raw events is deleted only after the archive file for that day has been written, read back
and found to hold every row. A day with an event still waiting is left for the next run, whole: the
file for a day is always complete, so a later run can never replace it with a shorter one.
"""

import json
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from .. import switches
from ..store import all_records, delete, dealers as record_dealers, engine, serialize_write
from . import archive, dealers
from .schema import as_iso, scoped


def _days(name, default):
    n = int(os.getenv(name, "").strip() or default)
    if n < 1:
        raise ValueError(f"{name} must be at least 1")
    return n


def run(at=None):
    """Returns {"raw_events": {dealer: n}, "access_log": {dealer: n}}, or None when off."""
    if not switches.on("RETENTION"):
        return None
    if not os.getenv("OBJECT_STORE_URL", "").strip():
        raise RuntimeError("Set OBJECT_STORE_URL first: raw events are deleted only after they are archived")
    at = at or datetime.now(timezone.utc)
    events = {d["dealer_id"]: raw_events(d["dealer_id"], at - timedelta(days=_days("RAW_EVENT_DAYS", 90))) for d in dealers.all_dealers()}
    with engine.connect() as c:
        everyone = record_dealers(c)
    logs = {d: access_log(d, at - timedelta(days=_days("ACCESS_LOG_DAYS", 365))) for d in everyone}
    return {"raw_events": {d: n for d, n in events.items() if n}, "access_log": {d: n for d, n in logs.items() if n}}


def raw_events(dealer, before):
    """Archive, check and delete whole days before the day of `before`."""
    with scoped(dealer, write=False) as c:
        rows = c.execute(text("SELECT id, received_at, status FROM raw_events WHERE dealer_id=:d AND received_at < :b"), {"d": dealer, "b": str(before.date()) + archive.UTC}).all()
    by_day = {}
    for id, received, status in rows:
        day = datetime.fromisoformat(as_iso(received)).astimezone(timezone.utc).date()
        by_day.setdefault(str(day), {})[id] = status
    gone = 0
    for day, events in sorted(by_day.items()):
        if {"pending", "processing"} & set(events.values()):
            continue
        archive.copy_day(dealer, day)
        body = archive._read(f"{archive._folder(dealer)}date={day}.jsonl") or ""
        if {json.loads(x)["id"] for x in body.splitlines()} != set(events):
            raise RuntimeError(f"The archive of {day} does not hold every event. Nothing was deleted for that day")
        with scoped(dealer) as c:
            n = c.execute(text("DELETE FROM raw_events WHERE dealer_id=:d AND received_at >= :a AND received_at < :b AND status NOT IN ('pending', 'processing')"),
                          {"d": dealer, "a": day + archive.UTC, "b": str(datetime.fromisoformat(day).date() + timedelta(days=1)) + archive.UTC}).rowcount
            if n != len(events):
                raise RuntimeError(f"The events of {day} changed while they were archived")  # rolls back
        gone += n
    return gone


def access_log(dealer, before):
    limit = before.isoformat()
    with engine.begin() as c:
        serialize_write(c, "60s", dealer)
        from sqlalchemy.orm import Session

        with Session(bind=c) as s:
            old = [r["id"] for r in all_records(s, "access_log", dealer) if r["at"] < limit]
            for id in old:
                delete(s, "access_log", id, dealer)
            s.flush()
    return len(old)
