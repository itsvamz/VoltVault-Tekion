"""The sample Tekion feed behind the "Tekion data integration" page.

A deployed site has no APC sandbox server to send it events, so a manager can send a small
synthetic feed from the page. Each record is wrapped and signed as an APC webhook event, then goes
through the real path: the signature check, the receiver's rules (receiver.accept), the raw events
table and worker.drain.

Everything is written to one synthetic dealer, SANDBOX_DEALER, and never to the signed-in dealer, so
the demo's cars and figures cannot change. Appraisals for sandbox cars are prepared and held: they
are never posted, and each says that nobody approved it.
"""

import json
import secrets
import time
import uuid
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import measurement
from ..adapters import tekion
from ..store import all_records, delete_all, engine, get, now, put, serialize_write
from . import apc, dealers, learn, outbox, projection, receiver, schema, worker
from .dealers import SANDBOX_DEALER as DEALER

NAME = "Tekion sandbox dealer"
DATA = Path(__file__).resolve().parents[1] / "data"
MAX_EVENTS = 60
DRAIN_SECONDS = 35  # the Vercel function stops at 60
APPRAISALS = 5
MAX_CSV_ROWS = 50
COUNTED = ("vehicles", "service_visits", "battery_readings", "odometer_events", "deals")
EVENT_OF = {"inventory": "inventory.updated", "repair_orders": "repairOrder.closed", "deals": "deal.closed"}


def sample_csv():
    return (DATA / "tekion_export_sample.csv").read_text()


def _event(event_id, event_type, data):
    return {"eventId": event_id, "eventType": event_type, "dealerId": DEALER, "occurredAt": data.get("modifiedTime"), "synthetic": True, "data": data}


def events(extras=False):
    """The feed as APC webhook events. Event ids are fixed, so a second run is all duplicates.
    `extras` adds two repeats and one repair order with an impossible odometer (new id each time,
    so the rejection can be shown again)."""
    records = json.loads((DATA / "tekion_sample_feed.json").read_text())
    out = [_event(f"sample-{r[apc.RECORD_ID[kind]]}", EVENT_OF[kind], r) for kind in EVENT_OF for r in records[kind]]
    out = out[: MAX_EVENTS - 3]
    if extras:
        bad = dict(records["repair_orders"][0], repairOrderId="sample-bad-" + uuid.uuid4().hex[:8], odometer={"value": -120, "unit": "MI"})
        out += out[:2] + [_event(bad["repairOrderId"], "repairOrder.closed", bad)]
    return out


def _receive(feed):
    """Sign, check and store every event, in one transaction."""
    key = secrets.token_hex(32)  # this run's own signing key; the dealer's real secret is not used
    counts = {"stored": 0, "duplicate": 0, "dropped": 0, "bad_signature": 0}
    with schema.scoped(DEALER) as c:
        for event in feed:
            body, stamp = json.dumps(event).encode(), str(int(time.time()))
            headers = {apc.SIGNATURE_HEADER: receiver.sign(key, stamp, body), apc.TIMESTAMP_HEADER: stamp}
            if not receiver.verify(headers, body, key):
                counts["bad_signature"] += 1
                continue
            event_id, event_type, _, occurred_at, data = apc.envelope(json.loads(body))
            outcome, _ = receiver.accept(c, DEALER, apc.EVENT_TYPES[event_type], event, event_id, event_type, occurred_at, data)
            counts[outcome] += 1
        dealers.update(DEALER, c, last_event_at=now())
    return counts


def _totals():
    """What the sandbox dealer holds now."""
    with schema.scoped(DEALER, write=False) as c:
        def one(sql):
            return c.execute(text(sql), {"d": DEALER}).scalar()

        clean = {t: one(f"SELECT COUNT(*) FROM {t} WHERE dealer_id=:d") for t in COUNTED}
        clean["battery_readings"] = one("SELECT COUNT(*) FROM battery_readings WHERE dealer_id=:d AND state<>'rejected'")
        states = dict(c.execute(text("SELECT status, COUNT(*) FROM raw_events WHERE dealer_id=:d GROUP BY status"), {"d": DEALER}).all())
        methods = dict(c.execute(text("SELECT method, COUNT(*) FROM battery_readings WHERE dealer_id=:d AND state='confirmed' GROUP BY method"), {"d": DEALER}).all())
        appraisals = one("SELECT COUNT(*) FROM appraisals WHERE dealer_id=:d")
    return {
        "raw_events": sum(states.values()),
        "passed": states.get("done", 0) + states.get("stale", 0),
        "rejected": states.get("error", 0),
        "waiting": states.get("pending", 0) + states.get("processing", 0),
        "clean_rows": clean,
        "readings_by_method": methods,
        "appraisals": appraisals,
    }


def _appraise(role):
    """Prepare appraisals for a few sandbox cars that have a battery reading. Held, not posted."""
    from .. import main

    actor = {"dealer": DEALER, "role": role}
    made = 0
    with Session(engine) as s:
        serialize_write(s, dealer=DEALER)
        read = {r["vehicle"] for r in all_records(s, "reading", DEALER) if r["state"] == "confirmed"}
        have = {r["vehicle"] for r in all_records(s, "tekion_outbox", DEALER)}
        for v in all_records(s, "vehicle", DEALER):
            if len(have) >= APPRAISALS:
                break
            if v["id"] not in read or v["id"] in have:
                continue
            d = main.detail(s, v, actor)
            if d["assessment"].get("interval") is None:
                continue
            payload = tekion.appraisal_payload(v, d, DEALER, now(), models=main.registry.versions())
            payload.update(synthetic=True, decision={"accepted": None, "approved_by": "nobody (sandbox)"})
            record = outbox.enqueue(s, DEALER, "sandbox-" + v["id"], v, payload)
            record.pop("next_attempt_at", None)
            record.update(state="held", reason="Sandbox car: prepared, never posted")
            put(s, "tekion_outbox", record["id"], record, DEALER)
            have.add(v["id"])
            made += 1
        s.commit()
    return made


def _save_run(run):
    with Session(engine) as s:
        serialize_write(s, dealer=DEALER)
        if run["kind"] == "feed":
            learn.remember(s)  # past trade-ins with a later test, for step 7
        put(s, "sandbox_run", "last", run, DEALER)
        s.commit()


def _new(before, after):
    rows = {t: n - before["clean_rows"].get(t, 0) for t, n in after["clean_rows"].items()}
    return {"clean_rows": rows, "checked": after["passed"] - before["passed"], "rejected": after["rejected"] - before["rejected"]}


def send(role, extras=False):
    """Send the feed. Returns this run's count at each stage."""
    dealers.connect(DEALER, name=NAME)
    before, feed = _totals(), events(extras)
    got = _receive(feed)
    worker.drain(DEALER, limit=200, seconds=DRAIN_SECONDS, batch=25)
    made = _appraise(role)
    after = _totals()
    run = {
        "id": "last", "kind": "feed", "at": now(), "synthetic": True,
        "received": len(feed), "verified": len(feed) - got["bad_signature"], "duplicates": got["duplicate"],
        "not_ev": got["dropped"], "stored": got["stored"], "waiting": after["waiting"], "appraisals": made,
        **_new(before, after),
    }
    _save_run(run)
    return run


def upload(role, rows, filename):
    """A DMS inventory export for the sandbox dealer, through the same CSV import as a real one."""
    from .. import main

    dealers.connect(DEALER, name=NAME)
    before = _totals()
    with Session(engine) as s:
        serialize_write(s, dealer=DEALER)
        results = main._csv_import(s, {"dealer": DEALER, "role": role}, rows, "csv.inventory_row", filename, synthetic=True)
        s.commit()
    run = {
        "id": "last", "kind": "csv", "at": now(), "synthetic": True, "filename": filename,
        "received": len(rows), "verified": None, "duplicates": 0, "not_ev": 0, "stored": len(results), "waiting": 0, "appraisals": 0,
        **_new(before, _totals()),
    }
    _save_run(run)
    return run


def confirm(role, draft_id):
    """A person confirms a reading found in a technician's note, under the app's own rules."""
    from .. import main

    with Session(engine) as s:
        serialize_write(s, dealer=DEALER)
        main.confirm(draft_id, {"dealer": DEALER, "role": role}, s)
        s.commit()


def clear():
    """Delete the sandbox dealer's rows and nothing else."""
    schema.purge(DEALER)
    with engine.begin() as c:
        serialize_write(c, dealer=DEALER)
        delete_all(c, DEALER)


def _plain(reason):
    """"service_visits: odometer_km: Input should be ..." -> "Service visits, odometer km: input should be ..." """
    parts = [p.strip().replace("_", " ") for p in str(reason).split(": ")]
    if len(parts) < 3:
        return str(reason)
    return f"{parts[0].capitalize()}, {parts[1]}: {parts[2][:1].lower()}{parts[2][1:]}"


def view():
    """What the page shows for the sandbox dealer."""
    if not dealers.get(DEALER):
        return {"dealer": DEALER, "name": NAME, "synthetic": True, "last_run": None, "totals": None, "cars": [], "readings": [], "notes": [], "rejected": [], "appraisals": [], "learn": learn.view()}
    with schema.scoped(DEALER, write=False) as c:
        def rows(sql):
            return [dict(r._mapping) for r in c.execute(text(sql), {"d": DEALER})]

        cars = rows("SELECT vin, stock, year, make, model, odometer_km, acv, source FROM vehicles WHERE dealer_id=:d ORDER BY received_at DESC, stock LIMIT 20")
        tools = rows("SELECT vin, value, date, method, tool, repair_order_id FROM battery_readings WHERE dealer_id=:d AND state='confirmed' ORDER BY date DESC LIMIT 30")
        errors = rows("SELECT event_type, record_ref, reason, created_at FROM platform_errors WHERE dealer_id=:d AND resolved_at IS NULL ORDER BY created_at DESC LIMIT 10")
    with Session(engine) as s:
        last = get(s, "sandbox_run", "last", DEALER)
        learned = learn.view(s)
        app = {v["id"]: v for v in all_records(s, "vehicle", DEALER)}
        notes = projection.ro_candidates(s, DEALER)
        prepared = sorted(all_records(s, "tekion_outbox", DEALER), key=lambda r: r["payload"]["vehicle"]["stock"])
        confirmed = [r for r in all_records(s, "reading", DEALER) if r.get("origin") == "ro_extraction" and r["state"] == "confirmed"]
    name = {c["vin"]: f"{c['year']} {c['make']} {c['model']}" for c in cars}
    stock = {c["vin"]: c["stock"] for c in cars}

    def reading(vin, value, date, method, order, how):
        return {"stock": stock.get(vin, ""), "car": name.get(vin, ""), "value": value, "date": date, "method": method, "true_test": measurement.is_label(method), "repair_order": order, "from": how}

    readings = [reading(r["vin"], r["value"], r["date"], r["method"], r["repair_order_id"], r["tool"] or "Tool report") for r in tools]
    for r in confirmed:
        vin = (app.get(r["vehicle"]) or {}).get("vin")
        readings.append(reading(vin, r["value"], r["date"], measurement.app_method(r), _order(r), "Technician note, confirmed"))
    per_car = {}
    for r in readings:
        per_car[r["stock"]] = per_car.get(r["stock"], 0) + 1
    return {
        "dealer": DEALER,
        "name": NAME,
        "synthetic": True,
        "last_run": last,
        "learn": learned,
        "appraisals": [_prepared(r["payload"], r["state"]) for r in prepared],
        "totals": _totals(),
        "cars": [
            {"stock": c["stock"], "car": name[c["vin"]], "miles": projection.miles(c["odometer_km"]), "starting_value": c["acv"], "from": "CSV export" if c["source"] == "csv_export" else "APC event", "readings": per_car.get(c["stock"], 0)}
            for c in cars
        ],
        "readings": sorted(readings, key=lambda r: r["date"], reverse=True),
        "notes": [{"id": d["id"], "stock": (app.get(d["vehicle"]) or {}).get("stock"), "value": d["value"], "date": d["date"], "repair_order": _order(d), "note": d["notes"].split("Note: ", 1)[-1]} for d in notes[:10]],
        "notes_waiting": len(notes),
        "rejected": [{"record": e["record_ref"], "type": e["event_type"], "reason": _plain(e["reason"]), "at": e["created_at"]} for e in errors],
    }


def _prepared(p, state):
    car = p["vehicle"]
    return {"stock": car["stock"], "car": f"{car['year']} {car['make']} {car['model']}", "health": p["battery"]["health_range"], "starting_value": p["appraisal"]["starting_value"], "offer": p["appraisal"]["suggested_range"], "state": state}


def _order(r):
    """The repair order a note candidate came from: "Extracted from repair order <id> (...)"."""
    return r["notes"].split("repair order ", 1)[-1].split(" ", 1)[0] if "repair order " in (r.get("notes") or "") else None
