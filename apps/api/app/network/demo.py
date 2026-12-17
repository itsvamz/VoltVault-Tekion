"""Demo data for the ledger: synthetic readings of a few demo cars from synthetic partner dealers.
The demo dealer itself starts with sharing off, so the switch is a real choice. With the ledger
flag off, or outside demo mode, nothing here runs."""

import os
from datetime import timedelta

from sqlalchemy import text

from ..store import Session, engine, get, today
from . import ledger, on, tables

# car -> [(partner, days ago, health, source)]. Synthetic, and stored with synthetic=1.
VISITS = {
    "sf-05": [("synth-d1", 610, 86.0, "scan_tool"), ("synth-d3", 240, 84.5, "scan_tool")],
    "sf-06": [("synth-d2", 300, 85.5, "scan_tool")],
}
NOT_SHARING = {"synth-d6", "synth-test"}  # sample dealers that did not agree to share
SAMPLE_DEALERS = [f"synth-d{i}" for i in range(1, 9)]


def _ready():
    return os.getenv("DEMO_MODE", "true") == "true" and on("battery_ledger") and bool(ledger.salt()) and tables.ready()


def seed():
    if not _ready():
        return
    with Session(engine) as s:
        cars = {id: get(s, "vehicle", id, "demo") for id in VISITS}
    by = {}
    for id, visits in VISITS.items():
        for dealer, ago, health, source in visits:
            if cars[id]:
                by.setdefault(dealer, []).append((cars[id]["vin"], str(today() - timedelta(days=ago)), health, source, 1))
    for dealer, readings in by.items():
        if not ledger.consent(dealer)["active"]:
            ledger.grant(dealer, "synthetic")
        with tables.writer(dealer) as c:
            ledger.add(c, dealer, readings)


def reset():
    """Back to the start: no runs, sharing off, and nothing left of the sample exports."""
    if os.getenv("DEMO_MODE", "true") != "true" or not (on("bulk_connector") or on("battery_ledger")) or not tables.ready():
        return
    for d in ["demo", *SAMPLE_DEALERS]:
        tables.purge(d)
        with tables.writer(d) as c:
            for t in ("battery_readings", "vehicles"):
                c.execute(text(f"DELETE FROM {t} WHERE dealer_id=:d AND source='bulk_export' AND synthetic=1"), {"d": d})
        if ledger.salt():
            ledger.revoke(d)
            if d != "demo" and d not in NOT_SHARING:  # sample dealers share again on the next load
                ledger.grant(d, "synthetic network", "synthetic-network-v1")
    seed()
