"""The ingest worker: raw events -> clean tables -> the app's records.

Claiming (TECH_PLAN "Layers and tools": the raw events table is the queue):
- PostgreSQL: `SELECT ... FOR UPDATE SKIP LOCKED` inside the claiming UPDATE, so any
  number of workers take disjoint batches without waiting on each other.
- SQLite: the same UPDATE under BEGIN IMMEDIATE. SQLite has one writer at a time, so a
  claim is atomic and two workers can never take the same event.
A claim older than CLAIM_TIMEOUT (a worker died mid-batch) goes back to pending.

Per event: drop non-EV records, map fields (platform/apc.py), apply each row only when
its modified time is newer than the stored one, extract repair-order notes, project into
the app, and record the outcome. Unmappable records go to the dealer's error list.

Run it with `python -m scripts.platform.worker`; the webhook route also drains a bounded
batch after each acknowledgement, and managers have a "Process now" button.
"""

import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..store import now
from ..measurement import TOOL_REPORT_METHOD, first_swaps, pack_on
from . import apc, contracts, dealers, projection, ro_extract
from .. import core_schema
from .schema import CLEAN, KEYS, as_iso, as_json, scoped

log = logging.getLogger("voltvault.platform.worker")
CLAIM_TIMEOUT = timedelta(minutes=10)
MAX_ATTEMPTS = 5
COLUMNS = {}


def _columns(c, table):
    if table not in COLUMNS:
        if c.dialect.name == "postgresql":
            rows = c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = :t"), {"t": table})
            COLUMNS[table] = {r[0] for r in rows}
        else:
            COLUMNS[table] = {r[1] for r in c.execute(text(f"PRAGMA table_info({table})"))}
        if not COLUMNS[table]:  # PostgreSQL hides a table's columns from a role with no rights on it
            del COLUMNS[table]
            raise RuntimeError(f"{table} is missing, or this database role may not use it")
    return COLUMNS[table]


def upsert(c, table, dealer, row, meta):
    """Insert or update one clean row. Returns False (and writes nothing) when the stored
    row has the same or a newer modified time: duplicates and out-of-order events lose."""
    assert table in CLEAN
    cols = _columns(c, table)
    values = {k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in row.items() if k in cols}
    values.update({k: v for k, v in meta.items() if k in cols}, dealer_id=dealer)
    keys = KEYS[table]
    where = " AND ".join(f"{k}=:{k}" for k in ("dealer_id",) + keys)
    current = c.execute(text(f"SELECT modified_at FROM {table} WHERE {where}"), values).first()
    if current is not None:
        stored, incoming = current[0], values.get("modified_at")
        if stored and incoming and stored >= incoming:
            return False
        sets = ", ".join(f"{k}=:{k}" for k in values if k not in keys and k != "dealer_id")
        c.execute(text(f"UPDATE {table} SET {sets} WHERE {where}"), values)
        core_schema.mirror(c, table, values[keys[0]], dealer)
        return True
    names = list(values)
    c.execute(text(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join(':' + n for n in names)})"), values)
    core_schema.mirror(c, table, values[keys[0]], dealer)
    return True


def record_error(c, dealer, raw_id, event_type, ref, reason):
    c.execute(
        text("INSERT INTO platform_errors (id, dealer_id, raw_event_id, event_type, record_ref, reason, created_at) VALUES (:i, :d, :r, :t, :ref, :reason, :at)"),
        {"i": uuid.uuid4().hex, "d": dealer, "r": raw_id, "t": event_type, "ref": ref, "reason": reason, "at": now()},
    )


# --- mapping per event type ----------------------------------------------------------------


def _csv_inventory(payload):
    from ..adapters import tekion

    vehicles, problems = tekion.inventory_rows([payload["data"]])
    if problems:
        raise apc.Unmappable(problems[0]["reason"])
    v = vehicles[0]
    vehicle = {
        "vin": v["vin"], "stock": v["stock"], "year": v["year"], "make": v["make"], "model": v["model"],
        "in_service": v["in_service"], "odometer_km": round(v["miles"] * apc.KM_PER_MILE, 1), "acv": v["base"],
        "modified_at": payload["at"],
    }
    rows = {
        "vehicles": [vehicle],
        "odometer_events": [{"id": f"{v['vin']}:{payload['at'][:10]}:csv", "vin": v["vin"], "date": payload["at"][:10], "km": vehicle["odometer_km"], "modified_at": payload["at"]}],
    }
    return {"vin": v["vin"], "record_id": v["vin"], "modified_at": payload["at"], "rows": rows, "ro": v.get("ro"), "miles": v["miles"]}


def _csv_deal(payload, deal_id):
    from ..adapters import tekion

    d = tekion.deal_rows([payload["data"]])[0]
    f = apc.csv_fields(payload["data"], apc.CSV_DEALS)
    vin = f.get("vin")
    kind = apc.DEAL_TYPES.get(str(f.get("deal_type") or "RETAIL").upper().replace("-", "_").replace(" ", "_"), "retail")
    trade_odo = apc._number(f.get("trade_odometer"))
    row = {
        "trade_fuel_type": f["trade_fuel_type"].upper() if f.get("trade_fuel_type") else None,
        "deal_id": deal_id, "vin": vin.upper() if vin else None, "date": d["sale_date"], "deal_type": kind,
        "trade_vin": f["trade_vin"].upper() if f.get("trade_vin") else None,
        "trade_acv": apc._number(f.get("trade_acv")), "trade_allowance": apc._number(f.get("trade_allowance")),
        "recon_cost": apc._number(f.get("recon_cost")),
        "trade_odometer_km": None if trade_odo is None else round(trade_odo * apc.KM_PER_MILE, 1),
        "sale_price": d["sale_price"], "disposal_price": d["sale_price"] if kind in ("retail", "wholesale") else None,
        "year": d["year"], "make": d["make"],
        "model": d["model"], "odometer_km": None if d["odometer"] is None else round(d["odometer"] * apc.KM_PER_MILE, 1),
        "battery_health": d["battery_health"], "modified_at": payload["at"],
    }
    return {"vin": row["vin"], "record_id": deal_id, "modified_at": payload["at"], "rows": {"deals": [row]}, "calibration": d}


PRIMARY = {"inventory": "vehicles", "repair_order": "service_visits", "deal": "deals", "csv_inventory": "vehicles", "csv_deal": "deals"}


def read_note(ev):
    """What a repair order's note says, or None. Run before the transaction: an AI model may take
    seconds to answer, and a write lock held that long stops sign-in and every other write."""
    data = as_json(ev["payload"]).get("data") or {}
    if apc.EVENT_TYPES.get(ev["type"]) != "repair_order" or not apc.keeps("repair_order", data):
        return None
    try:
        note = apc.MAPPERS["repair_order"](data)["notes"].strip()
    except apc.Unmappable:
        return None  # process() records why
    return ro_extract.extract(note) if note else None


def process(s, dealer, ev, read=None):
    """Process one claimed raw event inside the caller's transaction (Session `s`, already
    scoped to the dealer). `read` is read_note(ev): no AI model is called from here.
    Returns the outcome dict stored on the raw event."""
    c = s.connection()
    payload = as_json(ev["payload"])
    synthetic = bool(payload.get("synthetic"))
    if ev["type"] == "csv.inventory_row":
        kind = "csv_inventory"
    elif ev["type"] == "csv.deal_row":
        kind = "csv_deal"
    else:
        kind = apc.EVENT_TYPES.get(ev["type"])
    try:
        if kind is None:
            raise apc.Unmappable(f"Unknown event type {ev['type']}")
        if kind == "control":
            return {"status": "done", "result": "control"}
        if kind in apc.MAPPERS:
            data = payload.get("data") or {}
            keep = apc.keeps(kind, data)
            if keep is False:
                return {"status": "dropped", "result": "not an EV"}
            if keep is None:
                raise apc.Unmappable("Fuel type is not given, so the record cannot be kept as EV-only data")
            mapped = apc.MAPPERS[kind](data)
        elif kind == "csv_inventory":
            mapped = _csv_inventory(payload)
        else:
            mapped = _csv_deal(payload, ev["event_id"])
        for table, items in mapped["rows"].items():
            for row in items:
                if problem := contracts.problem(table, row):
                    raise apc.Unmappable(problem)
    except apc.Unmappable as e:
        record_error(c, dealer, ev["id"], ev["type"], _ref(payload), str(e))
        return {"status": "error", "result": str(e)}

    meta = {"source": ev["source"], "received_at": ev["received_at"], "raw_event_id": ev["id"], "synthetic": int(synthetic)}
    rows = mapped["rows"]
    primary = PRIMARY[kind]
    if not upsert(c, primary, dealer, rows[primary][0], meta):
        return {"status": "stale", "result": "A newer version is already applied"}
    for table, items in rows.items():
        for i, row in enumerate(items):
            if table == primary and i == 0:
                continue
            upsert(c, table, dealer, row, meta)

    result = {"status": "done", "record": mapped["record_id"]}
    if kind in ("inventory", "csv_inventory"):
        ro = mapped.get("ro")
        result["app"] = projection.vehicle(s, dealer, rows["vehicles"][0], ev["source"], synthetic, ro)
    elif kind == "repair_order":
        result.update(_repair_order(s, dealer, mapped, meta, synthetic, read))
    elif kind == "csv_deal":
        result["calibration"] = mapped["calibration"]
    return result


def first_swap(c, dealer, vin):
    rows = c.execute(
        text("SELECT vin, date, pack_replaced FROM service_visits WHERE dealer_id=:d AND vin=:v AND pack_replaced=1"), {"d": dealer, "v": vin}
    )
    return first_swaps([dict(r._mapping) for r in rows]).get(vin)


def set_packs(c, dealer, vin, swap):
    """Say which pack each of the car's readings belongs to. Run after every repair order,
    because a replacement can arrive after the readings it affects."""
    rows = c.execute(text("SELECT id, date, pack FROM battery_readings WHERE dealer_id=:d AND vin=:v"), {"d": dealer, "v": vin}).all()
    for id, when, pack in rows:
        now_on = pack_on(when, swap)
        if now_on != pack:
            c.execute(text("UPDATE battery_readings SET pack=:p WHERE dealer_id=:d AND id=:i"), {"p": now_on, "d": dealer, "i": id})


def _repair_order(s, dealer, mapped, meta, synthetic, read):
    swap = first_swap(s.connection(), dealer, mapped["vin"])
    out = _project_repair_order(s, dealer, mapped, meta, synthetic, swap, read)
    set_packs(s.connection(), dealer, mapped["vin"], swap)
    return out


def _project_repair_order(s, dealer, mapped, meta, synthetic, swap, read):
    c = s.connection()
    visit = mapped["rows"]["service_visits"][0]
    tools = mapped["rows"]["battery_readings"]
    projection.pack(s, dealer, visit["vin"], swap)
    out = {"readings": [projection.reading(s, dealer, r, visit["odometer_km"], synthetic, swap) for r in tools]}
    if mapped["rejected_reports"]:
        out["rejected_reports"] = mapped["rejected_reports"]
    note = mapped["notes"].strip()
    if not note:
        return out
    x = read or ro_extract.by_rules(note)
    cand = {
        "id": f"{visit['ro_id']}:note",
        "vin": visit["vin"],
        "date": x.get("date") or visit["date"],
        "value": x.get("value"),
        "unit": x.get("unit"),
        "kind": "ro_note",
        "measurement": x.get("measurement_type"),
        "tool": x.get("tool"),
        "method": TOOL_REPORT_METHOD if x.get("tool") else "unknown",
        "repair_order_id": visit["ro_id"],
        "extractor": x["extractor"],
        "modified_at": visit["modified_at"],
    }
    if x["decision"] == "none":
        out["note"] = "no battery measurement"
        return out
    if x["decision"] == "rejected":
        cand["state"] = "rejected"
        upsert(c, "battery_readings", dealer, cand, meta)
        out["note"] = x["reason"]
        return out
    match = ro_extract.matches_tool(dict(cand, date=x.get("date")), tools)
    if match:
        # Same value as the tool report on this RO: the tool report is the reading.
        cand.update(state="matched_tool_report", confirmed_by="tool report " + match["id"])
        upsert(c, "battery_readings", dealer, cand, meta)
        out["note"] = "matches the tool report"
        return out
    cand["state"] = "candidate"
    upsert(c, "battery_readings", dealer, cand, meta)
    out["note"] = projection.draft(s, dealer, dict(cand, ro_date=visit["date"]), visit["ro_id"], note, visit["odometer_km"], synthetic, swap)
    return out


def _ref(payload):
    data = payload.get("data") or {}
    for k in ("vehicleId", "repairOrderId", "dealId", "vin", "VIN", "Stock"):
        if data.get(k):
            return f"{k} {data[k]}"
    return f"row {payload['row']}" if "row" in payload else None


# --- claiming and draining ------------------------------------------------------------------

FIELDS = ("id", "source", "event_id", "type", "occurred_at", "received_at", "payload", "attempts")


def claim(dealer, worker_id, limit=10):
    """Take up to `limit` pending events for one dealer. Returns their rows."""
    pg = None
    with scoped(dealer, write=False) as c:
        pg = c.dialect.name == "postgresql"
    t = now()
    stale = (datetime.now(timezone.utc) - CLAIM_TIMEOUT).isoformat()
    # On PostgreSQL no global lock: SKIP LOCKED is what keeps workers apart.
    with scoped(dealer, write=not pg) as c:
        c.execute(
            text("UPDATE raw_events SET status='pending', claimed_by=NULL WHERE dealer_id=:d AND status='processing' AND claimed_at < :stale"),
            {"d": dealer, "stale": stale},
        )
        inner = "SELECT id FROM raw_events WHERE dealer_id=:d AND status='pending' ORDER BY received_at, id LIMIT :n"
        if pg:
            inner += " FOR UPDATE SKIP LOCKED"
        ids = [
            r[0]
            for r in c.execute(
                text(f"UPDATE raw_events SET status='processing', claimed_by=:w, claimed_at=:t, attempts=attempts+1 WHERE id IN ({inner}) RETURNING id"),
                {"d": dealer, "n": limit, "w": worker_id, "t": t},
            )
        ]
        if not ids:
            return []
        rows = c.execute(
            text(f"SELECT {', '.join(FIELDS)} FROM raw_events WHERE dealer_id=:d AND claimed_by=:w AND status='processing' ORDER BY received_at, id"),
            {"d": dealer, "w": worker_id},
        )
        return [dict(zip(FIELDS, (as_iso(x) for x in r))) for r in rows]


def release(dealer, events):
    """Hand back claimed events this run has no time for. They were not tried, so it does not count."""
    with scoped(dealer) as c:
        for ev in events:
            c.execute(
                text("UPDATE raw_events SET status='pending', claimed_by=NULL, attempts=attempts-1 WHERE id=:i AND dealer_id=:d AND status='processing'"),
                {"i": ev["id"], "d": dealer},
            )


def finish(c, dealer, ev, outcome):
    c.execute(
        text("UPDATE raw_events SET status=:s, processed_at=:t, outcome=:o, claimed_by=NULL WHERE id=:i AND dealer_id=:d"),
        {"s": outcome["status"], "t": now(), "o": json.dumps(outcome), "i": ev["id"], "d": dealer},
    )


def handle(dealer, ev):
    """Process one claimed event in its own transaction. A crash leaves it pending (or in
    the error list after MAX_ATTEMPTS), never half-applied."""
    try:
        read = read_note(ev)
        with scoped(dealer) as c:
            with Session(bind=c) as s:
                outcome = process(s, dealer, ev, read)
                finish(c, dealer, ev, outcome)
        return outcome
    except Exception as e:  # noqa: BLE001 - one bad event must not stop the batch
        log.exception("Processing raw event %s failed", ev["id"])
        reason = f"Processing failed: {type(e).__name__}"
        with scoped(dealer) as c:
            if ev["attempts"] >= MAX_ATTEMPTS:
                record_error(c, dealer, ev["id"], ev["type"], None, reason)
                finish(c, dealer, ev, {"status": "error", "result": reason})
            else:
                c.execute(text("UPDATE raw_events SET status='pending', claimed_by=NULL WHERE id=:i AND dealer_id=:d"), {"i": ev["id"], "d": dealer})
        return {"status": "retry", "result": reason}


_LAST_FULL = [0.0]


def drain_queue(q=None, limit=1000, clock=time.monotonic):
    """One worker pass through the configured queue. Postgres: drain every dealer. Kafka:
    drain the dealers that were signalled, plus every dealer once per FALLBACK_SECONDS;
    offsets are committed only after the drain (at-least-once; processing is idempotent)."""
    from . import queue as Q

    q = q or Q.backend()
    signalled = q.signalled_dealers()
    full = signalled is None or clock() - _LAST_FULL[0] >= Q.FALLBACK_SECONDS
    if full:
        _LAST_FULL[0] = clock()
        result = drain(limit=limit)
    else:
        result = {"processed": 0, "outcomes": {}}
        for d in signalled:
            r = drain(d, limit=limit - result["processed"])
            result["processed"] += r["processed"]
            for k, v in r["outcomes"].items():
                result["outcomes"][k] = result["outcomes"].get(k, 0) + v
    q.commit()
    return dict(result, queue=q.name, signalled=signalled, fallback=full)


def drain(dealer=None, limit=200, seconds=None, batch=10, worker_id=None):
    """Process pending events for one dealer (or every enabled dealer). Bounded by
    `limit` events and, optionally, `seconds`. Returns counts by outcome."""
    worker_id = worker_id or uuid.uuid4().hex
    deadline = time.monotonic() + seconds if seconds else None
    counts, done = {}, 0
    targets = [dealer] if dealer else [d["dealer_id"] for d in dealers.all_dealers()]
    for d in targets:
        if not dealers.active(d):
            continue
        processed_any = False
        while done < limit and (deadline is None or time.monotonic() < deadline):
            events = claim(d, worker_id, min(batch, limit - done))
            if not events:
                break
            for n, ev in enumerate(events):
                if n and deadline is not None and time.monotonic() >= deadline:
                    release(d, events[n:])
                    break
                outcome = handle(d, ev)
                counts[outcome["status"]] = counts.get(outcome["status"], 0) + 1
                done += 1
                processed_any = True
        if processed_any:
            dealers.update(d, last_processed_at=now())
            from . import shadow

            if (dealers.get(d) or {}).get("mode") == "shadow":
                shadow.refresh(d)
    return {"processed": done, "outcomes": counts}
