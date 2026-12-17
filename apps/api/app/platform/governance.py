"""Consent, training reads and deletion requests (TECH_PLAN "Multi-dealer rules").

Consent decides training: a dealer's clean rows feed a pooled model only with an active
`pooled_training` consent, and the dealer's own calibration only with `own_use`.
Training scripts read clean rows through `training_rows()` and nothing else. With
LEARNING_LOOP=on those rows include measured tests that staff entered in the app
(platform/staff_tests.py), under the same consent.

A dealer leaving has every platform row deleted (raw events, clean tables, errors,
alerts, shadow comparisons, consent, the connection, Battery Network rows) plus the app records that came from
Tekion. Models that may have learned from the dealer's data are marked for retraining at
the next scheduled cycle; a deletion receipt keeps only counts.
"""

import json
import uuid

from sqlalchemy import text

from ..store import delete, engine, now, serialize_write
from .. import core_schema, switches
from ..network import forget
from . import roles, staff_tests
from .schema import CLEAN, TABLES, scoped

SCOPES = ("own_use", "pooled_training")
POOLED_MODELS = ("H", "L", "P")


def grant(dealer, scope, signed_date):
    if scope not in SCOPES:
        raise ValueError("Unknown consent scope")
    with scoped(dealer) as c:
        values = {"d": dealer, "s": scope, "sd": signed_date, "t": now()}
        if c.execute(text("SELECT 1 FROM data_consent WHERE dealer_id=:d AND scope=:s"), values).first():
            c.execute(text("UPDATE data_consent SET signed_date=:sd, revoked_at=NULL, received_at=:t, modified_at=:t WHERE dealer_id=:d AND scope=:s"), values)
        else:
            c.execute(
                text("INSERT INTO data_consent (dealer_id, scope, signed_date, source, received_at, modified_at, synthetic) VALUES (:d, :s, :sd, 'dealer agreement', :t, :t, 0)"),
                values,
            )
        core_schema.mirror(c, "data_consent", scope, dealer)


def revoke(dealer, scope):
    with scoped(dealer) as c:
        c.execute(text("UPDATE data_consent SET revoked_at=:t, modified_at=:t WHERE dealer_id=:d AND scope=:s"), {"d": dealer, "s": scope, "t": now()})
        core_schema.mirror(c, "data_consent", scope, dealer)


def scopes(dealer, include_revoked=False):
    with scoped(dealer, write=False) as c:
        rows = _rows(c, "data_consent", dealer)
    return {r["scope"]: {"signed_date": r["signed_date"], "revoked_at": r["revoked_at"]} for r in rows if include_revoked or not r["revoked_at"]}


def _rows(c, table, dealer):
    """A clean table's rows, from `core` when CORE_READS names that kind."""
    kind = core_schema.MIRRORED.get(table)
    if kind and core_schema.reading(c, kind):
        return core_schema.all_records(c, kind, dealer)
    return [dict(r._mapping) for r in c.execute(text(f"SELECT * FROM {table} WHERE dealer_id=:d"), {"d": dealer})]


def _dealer_ids():
    with engine.connect() as c:
        return [r[0] for r in c.execute(text("SELECT dealer_id FROM platform_dealers ORDER BY dealer_id"))]


def training_rows(table, scope="pooled_training", dealer=None):
    """Clean rows a training script may read. Pooled: every dealer with an active pooled
    consent. Own use: only `dealer`, and only with its own-use consent."""
    if table not in CLEAN or table == "data_consent":
        raise ValueError("Training reads clean data tables only")
    if scope not in SCOPES:
        raise ValueError("Unknown consent scope")
    if scope == "own_use" and not dealer:
        raise ValueError("Own-use reads name their dealer")
    if switches.on("TRAINING_VIEWS"):  # the training user: it can read the consented views only
        return _from_views(table, scope, dealer)
    out = []
    for d in [dealer] if dealer else _dealer_ids():
        if scope not in scopes(d):
            continue
        rows = dealer_rows(table, d)
        out += rows + (staff_tests.rows(table, d, rows) if switches.learning() else [])
    return out


def _from_views(table, scope, dealer):
    if scope != "pooled_training":
        raise ValueError("The training views hold pooled-training rows only")
    with engine.connect() as c:
        rows = roles.training_rows(c, table, dealer)
        if not switches.learning():
            return rows
        columns = c.execute(text(f'SELECT * FROM "{roles.training_schema(c)}".{table} LIMIT 0')).keys()
        staff = {}
        for r in roles.training_rows(c, "staff_records", dealer):
            staff.setdefault(r["dealer_id"], {"vehicle": [], "reading": []})[r["kind"]].append(r["payload"])
    for d, records in sorted(staff.items()):
        rows += staff_tests.build(table, d, [r for r in rows if r["dealer_id"] == d], columns, records["vehicle"], records["reading"])
    return rows


def dealer_rows(table, dealer):
    """One dealer's clean rows, for the app's own use. Training goes through training_rows."""
    if table not in CLEAN:
        raise ValueError("Not a clean data table")
    with scoped(dealer, write=False) as c:
        return _rows(c, table, dealer)


def delete_dealer(dealer, requested_by):
    """Delete a leaving dealer's data. Returns the receipt (counts only)."""
    had_pooled = "pooled_training" in scopes(dealer, include_revoked=True)
    counts = {k: n for k, n in forget.rows(dealer).items() if n}  # first: it stops here if it cannot find them all
    with scoped(dealer) as c:
        for table in TABLES:
            counts[table] = c.execute(text(f"DELETE FROM {table} WHERE dealer_id=:d"), {"d": dealer}).rowcount
        c.execute(text("DELETE FROM platform_dealers WHERE dealer_id=:d"), {"d": dealer})
        core_schema.mirror_deleted(c, dealer)
    with engine.begin() as c:
        serialize_write(c, "60s", dealer)
        rows = [(k, i, json.loads(p)) for k, i, p in c.execute(text("SELECT kind, id, payload FROM records WHERE dealer=:d"), {"d": dealer})]
        tekion_vehicles = {i for k, i, p in rows if k == "vehicle" and str(p.get("provenance", "")).lower().startswith("tekion")}
        from_tekion = [
            (k, i)
            for k, i, p in rows
            if str(p.get("provenance", "")).lower().startswith("tekion")
            or p.get("origin") == "ro_extraction"
            or i in tekion_vehicles
            or p.get("vehicle") in tekion_vehicles
            or k in ("tekion_outbox", "calibration")
            or (k, i) == ("configuration", "tekion_import")
        ]
        for kind, id in from_tekion:
            delete(c, kind, id, dealer)
        counts["app_records_from_tekion"] = len(from_tekion)
        marks = []
        if had_pooled:
            for model in POOLED_MODELS:
                marks.append((model, f"Dealer {dealer} left; its data was in pooled training. Retrain at the next scheduled cycle."))
        marks.append(("calibration", f"Dealer {dealer} left; its own-use calibration was deleted."))
        for model, reason in marks:
            c.execute(
                text("INSERT INTO retrain_marks (id, model, reason, dealer_id, marked_at) VALUES (:i, :m, :r, :d, :t)"),
                {"i": uuid.uuid4().hex, "m": model, "r": reason, "d": dealer, "t": now()},
            )
        receipt = {"id": uuid.uuid4().hex, "dealer_id": dealer, "requested_by": requested_by, "at": now(), "counts": counts, "retrain": [m for m, _ in marks]}
        c.execute(
            text("INSERT INTO platform_deletions (id, dealer_id, requested_by, at, counts) VALUES (:i, :d, :r, :t, :c)"),
            {"i": receipt["id"], "d": dealer, "r": requested_by, "t": receipt["at"], "c": json.dumps(counts)},
        )
    return receipt


def retrain_marks(open_only=True):
    with engine.connect() as c:
        sql = "SELECT model, reason, dealer_id, marked_at, done_at FROM retrain_marks"
        if open_only:
            sql += " WHERE done_at IS NULL"
        return [dict(zip(("model", "reason", "dealer_id", "marked_at", "done_at"), r)) for r in c.execute(text(sql + " ORDER BY marked_at"))]
