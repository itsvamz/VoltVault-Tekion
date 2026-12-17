"""A dealer leaves: one job removes everything the dealer has here (FULL_PLAN step 12).

    records and `core`, public report links, agent runs with their steps and checkpoints, the
    Tekion tables, photos (database, bucket, old files), the raw-event archive, the Iceberg copy and
    the Battery Network: loads, shared readings and export files (network/forget.py)

Run by hand: scripts/platform/delete_dealer.py. governance.delete_dealer, behind the API, stays as
it was: it removes the Tekion data and the records that came from it.

Order: the dealer is switched off, then storage, then the database in one transaction, then storage
again for anything that arrived in between. If storage cannot be reached, nothing is deleted from
the database and the job can run again. At the end every place is counted again; a receipt with
counts is written only if nothing is left. Models that may have learned from the dealer are marked
for retraining. Encrypted backups cannot be edited: they go when they expire (BACKUP_KEEP_DAYS), so
the receipt says when the last one does.
"""

import json
import uuid

from sqlalchemy import inspect, text

from .. import core_schema
from ..adapters import files, objects
from ..store import delete_all, engine, now, serialize_write
from . import archive, dealers, governance, schema

APP_TABLES = {"records": "dealer", "public_tokens": "dealer", "agent_steps": "dealer", "agent_runs": "dealer"}


class NotDone(Exception):
    """Something could not be deleted, or was still there afterwards. There is no receipt."""


def _core_counts(c, dealer):
    """Rows in every `core` table, whether or not CORE_WRITES is on now."""
    if c.dialect.name != "postgresql" or not core_schema.name(c):
        return {}
    with core_schema.scoped(c, dealer) as t:
        tables = t.c.execute(text("SELECT table_name FROM information_schema.columns WHERE table_schema=:s AND column_name='dealer_id' ORDER BY table_name"), {"s": t.schema}).scalars().all()
        return {f"core.{n}": t.run(f"SELECT COUNT(*) FROM {{core}}.{n} WHERE dealer_id=:dealer_id").scalar_one() for n in tables}


def _runs(c, dealer):
    return c.execute(text("SELECT id FROM agent_runs WHERE dealer=:d"), {"d": dealer}).scalars().all()


def _checkpoints(c, runs):
    """LangGraph's own rows for these runs. Its tables exist only after a first agent run."""
    have = set(inspect(c).get_table_names())
    tables = [t for t in ("checkpoints", "checkpoint_writes", "checkpoint_blobs", "writes") if t in have]
    return sum(c.execute(text(f"SELECT COUNT(*) FROM {t} WHERE thread_id=:r"), {"r": r}).scalar_one() for t in tables for r in runs)


def count(dealer, runs=None, lakehouse=None):
    """What there is of a dealer, place by place."""
    with engine.connect() as c:
        out = {t: c.execute(text(f"SELECT COUNT(*) FROM {t} WHERE {k}=:d"), {"d": dealer}).scalar_one() for t, k in APP_TABLES.items()}
        out["agent_checkpoints"] = _checkpoints(c, _runs(c, dealer) if runs is None else runs)
        out["platform_dealers"] = c.execute(text("SELECT COUNT(*) FROM platform_dealers WHERE dealer_id=:d"), {"d": dealer}).scalar_one()
    with engine.begin() as c:
        out |= _core_counts(c, dealer)
    with schema.scoped(dealer, write=False) as c:
        out |= {t: c.execute(text(f"SELECT COUNT(*) FROM {t} WHERE dealer_id=:d"), {"d": dealer}).scalar_one() for t in schema.TABLES}
    from ..network import forget

    out |= forget.count(dealer)
    out["network_files"] = forget.files(dealer)
    out["photos_in_bucket"] = len({k for k, _, _ in objects.versions(files.object_prefix(dealer))}) if objects.configured() else 0
    out["archive_files"] = archive.files(dealer)
    if lakehouse:
        out["iceberg_rows"] = lakehouse.count_dealer(dealer)
    return out


def _photo_ids(c, dealer):
    """Attachment records: (ids, how many of them are only in the bucket)."""
    rows = c.execute(text("SELECT id, payload FROM records WHERE kind='attachment' AND dealer=:d"), {"d": dealer}).all()
    others = set(c.execute(text("SELECT id FROM records WHERE kind='attachment' AND dealer<>:d"), {"d": dealer}).scalars())
    return [i for i, _ in rows if i not in others], sum("object_key" in json.loads(p) for _, p in rows)


def _storage(dealer):
    """Delete from the bucket and the archive. Returns how many files went."""
    from ..network import forget

    photos = objects.delete(files.object_prefix(dealer)) if objects.configured() else 0
    return photos, archive.forget(dealer), forget.delete_files(dealer)


def _old_files(ids):
    """Photos from before they were kept in the database."""
    n = 0
    for id in ids:
        path = files.images._legacy(id)
        if path:
            path.unlink()
            n += 1
    return n


def run(dealer, requested_by, lakehouse=None):
    """Delete the dealer. `lakehouse` is scripts/platform/lakehouse_export.py when the Iceberg copy
    is in use. Returns the receipt."""
    from ..agent import checkpoint
    from ..network import forget

    with engine.connect() as c:
        runs, (photo_ids, in_bucket) = _runs(c, dealer), _photo_ids(c, dealer)
    if in_bucket and not objects.configured():
        raise NotDone("Some photos are in the bucket, but the B2_ settings are missing. Nothing was deleted")
    try:
        counts = count(dealer, runs, lakehouse)
    except forget.NoSalt as e:
        raise NotDone(f"{e}. Nothing was deleted") from e
    if not any(counts.values()):
        raise NotDone(f"Nothing is stored for dealer {dealer}")
    pooled = "pooled_training" in governance.scopes(dealer, include_revoked=True)
    if dealers.get(dealer):
        dealers.set_enabled(dealer, False)
    try:
        photos, archived, exports = _storage(dealer)
        if lakehouse:
            lakehouse.delete_dealer(dealer)
    except Exception as e:
        raise NotDone(f"Storage could not be cleared ({type(e).__name__}: {e}). The database was not touched. Run it again") from e
    old_files = _old_files(photo_ids)
    checkpoint.forget(runs)
    forget.rows(dealer)
    _database(dealer)
    more_photos, more_archived, more_exports = _storage(dealer)
    if lakehouse and lakehouse.count_dealer(dealer):
        lakehouse.delete_dealer(dealer)
    left = {k: n for k, n in count(dealer, runs, lakehouse).items() if n}
    if left:
        raise NotDone(f"Still there: {left}. Run it again")
    counts |= {"photos_in_bucket": photos + more_photos, "archive_files": archived + more_archived, "network_files": exports + more_exports, "old_photo_files": old_files}
    return _receipt(dealer, requested_by, counts, pooled, bool(lakehouse))


def _database(dealer):
    with engine.begin() as c:
        serialize_write(c, "60s", dealer)
        for table, column in APP_TABLES.items():
            if table != "records":
                c.execute(text(f"DELETE FROM {table} WHERE {column}=:d"), {"d": dealer})
        delete_all(c, dealer)
        if c.dialect.name == "postgresql" and core_schema.name(c) and not core_schema.writing(c):
            core_schema.delete_all(c, dealer)  # rows from when double writing was on
        c.execute(text("DELETE FROM platform_dealers WHERE dealer_id=:d"), {"d": dealer})
        schema.scope(c, dealer)
        for table in schema.TABLES:
            c.execute(text(f"DELETE FROM {table} WHERE dealer_id=:d"), {"d": dealer})


def _receipt(dealer, requested_by, counts, pooled, lakehouse):
    marks = [(m, f"Dealer {dealer} left; its data was in pooled training. Retrain at the next scheduled cycle.") for m in governance.POOLED_MODELS if pooled]
    marks.append(("calibration", f"Dealer {dealer} left; its own-use calibration was deleted."))
    about = {"job": "everything", "counts": {k: n for k, n in counts.items() if n}, "iceberg": "deleted" if lakehouse else "not in use", "backups_expire": _last_backup_expires()}
    receipt = {"id": uuid.uuid4().hex, "dealer_id": dealer, "requested_by": requested_by, "at": now(), "retrain": [m for m, _ in marks], **about}
    with engine.begin() as c:
        for model, reason in marks:
            c.execute(text("INSERT INTO retrain_marks (id, model, reason, dealer_id, marked_at) VALUES (:i, :m, :r, :d, :t)"), {"i": uuid.uuid4().hex, "m": model, "r": reason, "d": dealer, "t": receipt["at"]})
        c.execute(text("INSERT INTO platform_deletions (id, dealer_id, requested_by, at, counts) VALUES (:i, :d, :r, :t, :c)"), {"i": receipt["id"], "d": dealer, "r": requested_by, "t": receipt["at"], "c": json.dumps(about)})
    return receipt


def _last_backup_expires():
    from . import backup

    return backup.last_expires() if objects.configured() else None
