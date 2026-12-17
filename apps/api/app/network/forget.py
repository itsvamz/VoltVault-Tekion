"""What a leaving dealer has in the Battery Network, and how to remove all of it.

Used by platform/deletion.py and governance.delete_dealer. Works with the flags off: a dealer's
rows do not stop existing when a page is hidden. Never creates a table."""

from sqlalchemy import inspect, text

from ..adapters import objects
from ..store import engine
from . import ledger, storage, tables

OWN = ("ingest_run", "quarantine_row", "car_score", "ledger_consent")


class NeedsSalt(RuntimeError):
    """Shared readings carry only a hash of the dealer, made with LEDGER_SALT."""


def _there():
    with engine.connect() as c:
        return set(tables.TABLES) <= set(inspect(c).get_table_names())


def _sharing(c, dealer):
    """Is consent active? Turning it off already deleted what was shared."""
    return bool(tables.rows(c, "SELECT 1 AS x FROM ledger_consent WHERE dealer_id=:d AND revoked_at IS NULL", d=dealer))


def count(dealer):
    """Rows by table. Empty when migration 004 was never applied."""
    if not _there():
        return {}
    with tables.writer(dealer) as c:
        out = {t: c.execute(text(f"SELECT COUNT(*) FROM {t} WHERE dealer_id=:d"), {"d": dealer}).scalar_one() for t in OWN}  # noqa: S608
        if not ledger.salt() and _sharing(c, dealer):
            raise NeedsSalt("This dealer shared readings. Set LEDGER_SALT to find and delete them")
        out["ledger_entry"] = c.execute(text("SELECT COUNT(*) FROM ledger_entry WHERE contributing_dealer_hash=:h"), {"h": ledger.dealer_hash(dealer)}).scalar_one() if ledger.salt() else 0
    return out


def rows(dealer):
    """Delete every row, the shared readings first (their consent row says there may be some)."""
    counts = count(dealer)
    if any(counts.values()):
        with tables.writer(dealer) as c:
            if counts["ledger_entry"]:
                c.execute(text("DELETE FROM ledger_entry WHERE contributing_dealer_hash=:h"), {"h": ledger.dealer_hash(dealer)})
            for t in OWN:
                c.execute(text(f"DELETE FROM {t} WHERE dealer_id=:d"), {"d": dealer})  # noqa: S608
    return counts


def _places(dealer):
    """Object prefixes that hold this dealer's files: uploads, clean rows, rejected rows."""
    out = [f"uploads/{dealer}/", f"clean/repair_orders/dealer={dealer}/", f"clean/battery_readings/dealer={dealer}/"]
    if _there():
        with tables.reader(dealer) as c:
            found = tables.rows(c, "SELECT DISTINCT file_sha256 FROM ingest_run WHERE dealer_id=:d AND file_sha256 IS NOT NULL", d=dealer)
        out += [f"clean/rejected/{r['file_sha256'][:16]}.parquet" for r in found]
    return out


def files(dealer, delete=False):
    """How many files there are, deleting them if asked. Run before rows(): the runs name the
    rejected files. Uses the app's own bucket client, so boto3 is not needed here."""
    if objects.configured():
        if delete:
            return sum(objects.delete(storage.PREFIX + p) for p in _places(dealer))
        return sum(len({k for k, _, _ in objects.versions(storage.PREFIX + p)}) for p in _places(dealer))
    b, n = storage.Local(), 0
    for p in _places(dealer):
        found = [p] if b.exists(p) else b.keys(p) if b.path(p).is_dir() else []
        n += len(found)
        for key in found if delete else ():
            b.delete(key)
    return n
