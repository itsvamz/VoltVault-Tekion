"""The shared battery ledger: a car's readings follow its VIN between consenting dealers.

A VIN is stored only as a keyed SHA-256 hash (HMAC with LEDGER_SALT), and so is the dealer that
gave the reading. There is no column for a customer, a price or a dealer's name. A dealer reads the
ledger only while its own consent is active; on PostgreSQL the database enforces that."""

import hashlib
import hmac
import os

from sqlalchemy import text

from ..store import now
from .contracts import GRADE, LedgerEntry
from .tables import reader, rows, writer

CONSENT_VERSION = "battery-ledger-2026-12"
COLUMNS = tuple(LedgerEntry.model_fields)
BATCH = 2000


def salt():
    return os.getenv("LEDGER_SALT", "").strip()


def _hash(kind, value):
    key = salt()
    if len(key) < 16:
        raise RuntimeError("LEDGER_SALT is not set (at least 16 characters)")
    return hmac.new(key.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()


def vin_hash(vin):
    return _hash("vin", vin.strip().upper())


def dealer_hash(dealer):
    return _hash("dealer", dealer)


def consent(dealer):
    with reader(dealer) as c:
        found = rows(c, "SELECT consent_version, granted_at, granted_by, revoked_at FROM ledger_consent WHERE dealer_id=:d", d=dealer)
    row = found[0] if found else None
    return {"active": bool(row and not row["revoked_at"]), "version": CONSENT_VERSION, "record": row}


def grant(dealer, by, version=CONSENT_VERSION):
    """Turn sharing on, and share the readings this dealer already has from its exports."""
    with writer(dealer) as c:
        c.execute(
            text("INSERT INTO ledger_consent (dealer_id, consent_version, granted_at, granted_by, revoked_at) VALUES (:d, :v, :t, :b, NULL) "
                 "ON CONFLICT (dealer_id) DO UPDATE SET consent_version=excluded.consent_version, granted_at=excluded.granted_at, granted_by=excluded.granted_by, revoked_at=NULL"),
            {"d": dealer, "v": version, "t": now(), "b": by},
        )
        known = rows(c, "SELECT vin, date, value, kind, synthetic FROM battery_readings WHERE dealer_id=:d AND source='bulk_export' AND state='confirmed'", d=dealer)
        return _insert(c, entries(dealer, version, [(r["vin"], r["date"], r["value"], r["kind"], r["synthetic"]) for r in known]))


def revoke(dealer):
    """Turn sharing off: the dealer stops seeing the ledger and everything it gave is deleted."""
    with writer(dealer) as c:
        c.execute(text("UPDATE ledger_consent SET revoked_at=:t WHERE dealer_id=:d"), {"t": now(), "d": dealer})
        return c.execute(text("DELETE FROM ledger_entry WHERE contributing_dealer_hash=:h"), {"h": dealer_hash(dealer)}).rowcount


def entries(dealer, version, readings):
    """(vin, date, health, source, synthetic) -> ledger rows, each checked against the contract."""
    giver = dealer_hash(dealer)
    out = []
    for vin, date, health, source, synthetic in readings:
        car = vin_hash(vin)
        out.append(LedgerEntry(
            entry_id=_hash("entry", f"{giver}|{car}|{date}|{source}"), vin_hash=car, measured_at=date, health_pct=round(health, 1),
            source=source, evidence_grade=GRADE[source], contributing_dealer_hash=giver, consent_version=version, synthetic=int(bool(synthetic)),
        ).model_dump())
    return out


def _insert(c, items):
    items = sorted(items, key=lambda e: e["entry_id"])  # one order, so two loads never deadlock
    sql = text(f"INSERT INTO ledger_entry ({', '.join(COLUMNS)}) VALUES ({', '.join(':' + x for x in COLUMNS)}) ON CONFLICT (entry_id) DO NOTHING")
    for i in range(0, len(items), BATCH):
        c.execute(sql, items[i : i + BATCH])
    return len(items)


def add(c, dealer, readings):
    """Share new readings inside a writer's transaction, if this dealer has consented."""
    found = rows(c, "SELECT consent_version FROM ledger_consent WHERE dealer_id=:d AND revoked_at IS NULL", d=dealer)
    return _insert(c, entries(dealer, found[0]["consent_version"], readings)) if found else 0


def timeline(dealer, vin):
    """Readings of this car from other consenting dealers. The other dealer is never identified."""
    if not consent(dealer)["active"]:
        return []
    with reader(dealer) as c:
        found = rows(c, "SELECT measured_at, health_pct, source, evidence_grade, synthetic FROM ledger_entry WHERE vin_hash=:v AND contributing_dealer_hash<>:me ORDER BY measured_at DESC",
                     v=vin_hash(vin), me=dealer_hash(dealer))
    return [{"date": r["measured_at"][:10], "health": r["health_pct"], "source": r["source"], "grade": r["evidence_grade"], "synthetic": bool(r["synthetic"])} for r in found]


def coverage(dealer, vins):
    """How many of these cars have a reading in the ledger from another dealer."""
    if not consent(dealer)["active"]:
        return None
    wanted = {vin_hash(v) for v in vins}
    with reader(dealer) as c:
        seen = {r["vin_hash"] for r in rows(c, "SELECT DISTINCT vin_hash FROM ledger_entry WHERE contributing_dealer_hash<>:me", me=dealer_hash(dealer))}
    return len(wanted & seen)
