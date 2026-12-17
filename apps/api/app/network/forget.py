"""A dealer leaves: what the Battery Network holds of it, counted and deleted.

Used by platform/deletion.py (everything) and platform/governance.py (the rows). Nothing here
needs the feature flags: the data goes even if the features were switched off again."""

from sqlalchemy import inspect, text

from ..adapters import objects
from ..store import engine
from . import ledger, storage, tables

OWN = ("ingest_run", "quarantine_row", "car_score", "ledger_consent")


class NoSalt(RuntimeError):
    """The dealer shared readings, and without LEDGER_SALT they cannot be found."""


def _ready():
    with engine.connect() as c:
        return set(tables.TABLES) <= set(inspect(c).get_table_names())


def _giver(c, dealer):
    """The dealer's name in the ledger, or None if it does not share. Turning sharing off already
    deleted everything it gave (ledger.revoke)."""
    if not tables.rows(c, "SELECT 1 AS x FROM ledger_consent WHERE dealer_id=:d AND revoked_at IS NULL", d=dealer):
        return None
    if len(ledger.salt()) < 16:
        raise NoSalt("This dealer shared battery readings, but LEDGER_SALT is missing")
    return ledger.dealer_hash(dealer)


def count(dealer):
    if not _ready():
        return {}
    with tables.writer(dealer) as c:
        out = {t: c.execute(text(f"SELECT COUNT(*) FROM {t} WHERE dealer_id=:d"), {"d": dealer}).scalar_one() for t in OWN}
        giver = _giver(c, dealer)
        out["ledger_entry"] = c.execute(text("SELECT COUNT(*) FROM ledger_entry WHERE contributing_dealer_hash=:h"), {"h": giver}).scalar_one() if giver else 0
    return out


def rows(dealer):
    """Delete the dealer's rows and every reading it shared. Returns the counts."""
    if not _ready():
        return {}
    out = {}
    with tables.writer(dealer) as c:
        giver = _giver(c, dealer)
        out["ledger_entry"] = c.execute(text("DELETE FROM ledger_entry WHERE contributing_dealer_hash=:h"), {"h": giver}).rowcount if giver else 0
        for t in OWN:
            out[t] = c.execute(text(f"DELETE FROM {t} WHERE dealer_id=:d"), {"d": dealer}).rowcount
    return out


def _prefixes(dealer):
    """Uploads, clean files, and the rejected rows of the dealer's own loads."""
    out = [f"uploads/{dealer}/", f"clean/repair_orders/dealer={dealer}/", f"clean/battery_readings/dealer={dealer}/"]
    if _ready():
        with tables.writer(dealer) as c:
            found = tables.rows(c, "SELECT DISTINCT file_sha256 FROM ingest_run WHERE dealer_id=:d AND file_sha256 IS NOT NULL", d=dealer)
        out += [f"clean/rejected/{r['file_sha256'][:16]}.parquet" for r in found]
    return out


def _local(prefix):
    local = storage.Local()
    return [prefix] if local.exists(prefix) else local.keys(prefix)


def files(dealer):
    """Files still stored for the dealer, in the bucket or the local folder."""
    if objects.configured():
        return len({k for p in _prefixes(dealer) for k, _, _ in objects.versions(storage.PREFIX + p)})
    return sum(len(_local(p)) for p in _prefixes(dealer))


def delete_files(dealer):
    """Every version goes: Backblaze keeps old ones after a plain delete."""
    if objects.configured():
        return sum(objects.delete(storage.PREFIX + p) for p in _prefixes(dealer))
    found = [k for p in _prefixes(dealer) for k in _local(p)]
    for k in found:
        storage.Local().delete(k)
    return len(found)
