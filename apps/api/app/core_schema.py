"""Schema `core`: the main facts as real tables, written beside `records` (FULL_PLAN step 7).

`records` stays the system of record: every read still comes from it. With CORE_WRITES=on,
store.put also writes the matching `core` row in the same transaction, so both commit or
neither does. PostgreSQL only, and only after `alembic upgrade head` and
`python -m scripts.platform.core_backfill`.

Nothing is dropped on the way. A value with its own column is stored there; anything else, and
any value its column cannot hold exactly, is kept in `extra` (`snapshot` for an appraisal).
`rebuild` turns a row back into the record, and `compare` checks every record both ways.
"""

import json
import logging
import os
import uuid
from contextlib import contextmanager
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from weakref import WeakKeyDictionary

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from .measurement import app_method

log = logging.getLogger("voltvault.core")

ROLE = "voltvault_dealer"
KM_PER_MILE = 1.609344
# Parents first: the order a copy must follow.
KINDS = ("dealer", "vehicle", "pack", "reading", "prediction", "prediction_outcome", "decision")
TABLE = {"dealer": "dealer", "vehicle": "vehicle", "pack": "battery_pack", "reading": "battery_reading", "prediction": "prediction", "prediction_outcome": "prediction_outcome", "decision": "appraisal"}
JSON_COLUMNS = ("extra", "inputs", "snapshot")
_found = WeakKeyDictionary()


def _connection(s):
    return s.connection() if isinstance(s, Session) else s


def name(c):
    """`core`, or `<schema>_core` when the app's tables are not in public. None if missing."""
    if c.engine not in _found:
        current = c.execute(text("SELECT current_schema()")).scalar()
        wanted = "core" if current == "public" else f"{current}_core"
        there = c.execute(text("SELECT to_regclass(:t)"), {"t": f'"{wanted}".appraisal_prediction'}).scalar()
        if not there:
            return None  # not remembered: Alembic may still create it
        _found[c.engine] = wanted
    return _found[c.engine]


def writing(s):
    """Is this session's database double writing?"""
    if os.getenv("CORE_WRITES", "off").lower() != "on":
        return False
    c = _connection(s)
    if c.dialect.name != "postgresql":
        return False
    if name(c) is None:
        log.error("CORE_WRITES is on but the core schema is missing: run `alembic upgrade head`, then the backfill")
        return False
    return True


@contextmanager
def scoped(s, dealer):
    """Bind row-level security to one dealer, then put the session back as it was: the same
    transaction goes on to use `records`."""
    c = _connection(s)
    role, before = c.execute(
        text("SELECT current_setting('role'), coalesce(current_setting('app.dealer', true), ''), set_config('role', :r, true), set_config('app.dealer', :d, true)"),
        {"r": ROLE, "d": dealer},
    ).one()[:2]
    yield _Tables(c, name(c), dealer)
    # Not in a finally: after an error the transaction is rolled back, which undoes both.
    c.execute(text("SELECT set_config('role', :r, true), set_config('app.dealer', :d, true)"), {"r": role, "d": before})


class _Tables:
    """Statements against one dealer's `core` rows."""

    def __init__(self, c, schema, dealer):
        self.c, self.schema, self.dealer = c, schema, dealer

    def run(self, sql, **values):
        statement = text(sql.replace("{core}", f'"{self.schema}"'))
        json_values = [k for k in values if k in JSON_COLUMNS]
        if json_values:
            statement = statement.bindparams(*(bindparam(k, type_=JSONB) for k in json_values))
        return self.c.execute(statement, {"dealer_id": self.dealer, **values})

    def insert(self, table, row, conflict="DO NOTHING"):
        """`conflict="update"` overwrites the row with the same id."""
        if conflict == "update":
            keep = ("id", "created_at")
            conflict = "(id) DO UPDATE SET " + ", ".join(f"{k}=excluded.{k}" for k in row if k not in keep) + ", updated_at=now()"
        columns = ["dealer_id", *row]
        self.run(f"INSERT INTO {{core}}.{table} ({', '.join(columns)}) VALUES ({', '.join(':' + k for k in columns)}) ON CONFLICT {conflict}", **row)


# --- values ---------------------------------------------------------------------------------


def key(dealer, kind, id):
    """The same record always gets the same UUID, so a copy can run twice."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"voltvault:{json.dumps([dealer, kind, id])}")


def _day(x):
    return date.fromisoformat(x)


def _midnight(x):
    return datetime.combine(date.fromisoformat(x), time(), timezone.utc)


def _instant(x):
    at = datetime.fromisoformat(x)
    if at.tzinfo is None:
        raise ValueError("a time needs a zone")
    return at.astimezone(timezone.utc)


def _money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"))


def _number(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise TypeError("not a number")
    return float(x)


def _whole(x):
    if isinstance(x, bool) or not isinstance(x, int):
        raise TypeError("not a whole number")
    return x


def _text(x):
    if not isinstance(x, str):
        raise TypeError("not text")
    return x


def _same(x):
    return x


def _iso_day(x):
    return x.astimezone(timezone.utc).date().isoformat()


def _iso(x):
    return x.astimezone(timezone.utc).isoformat()


TEXT, DAY, WHOLE = (_text, _same), (_day, date.isoformat), (_whole, _same)
NUMBER, MONEY = (_number, _same), (_money, float)
MIDNIGHT, INSTANT = (_midnight, _iso_day), (_instant, _iso)

# kind -> record field -> (column, to the column, back to the record)
FIELDS = {
    "dealer": {"name": ("name", *TEXT), "timezone": ("timezone", *TEXT), "country": ("country", *TEXT), "currency": ("currency", *TEXT)},
    "vehicle": {
        "vin": ("vin", *TEXT), "stock": ("stock", *TEXT), "make": ("make", *TEXT), "model": ("model", *TEXT), "trim": ("trim", *TEXT),
        "year": ("year", *WHOLE), "in_service": ("in_service", *DAY), "power_kw": ("power_kw", *NUMBER), "market": ("market", *TEXT),
        "revision": ("revision", *WHOLE), "provenance": ("source", *TEXT),
    },
    "pack": {"identifier": ("name", *TEXT), "start_date": ("installed_on", *DAY), "replacement_evidence": ("evidence", *TEXT)},
    "reading": {
        "date": ("measured_at", *MIDNIGHT), "value": ("health", *NUMBER), "tool": ("tool", *TEXT), "state": ("state", *TEXT),
        "attachment": ("attachment", *TEXT), "visit": ("visit", *TEXT), "provenance": ("source", *TEXT), "created_at": ("created_at", *INSTANT),
    },
    "prediction": {
        "model": ("model", *TEXT), "model_version": ("model_version", *TEXT), "dataset_version": ("dataset_version", *TEXT),
        "inputs": ("inputs", _same, _same), "estimate": ("estimate", *NUMBER), "low": ("low", *NUMBER), "high": ("high", *NUMBER),
        "coverage": ("coverage", *NUMBER), "predicted_at": ("predicted_at", *INSTANT),
    },
    "prediction_outcome": {"actual": ("actual", *NUMBER), "method": ("method", *TEXT), "observed_at": ("observed_at", *MIDNIGHT)},
    "decision": {"base": ("base", *MONEY), "accepted": ("accepted", *MONEY), "reason": ("reason", *TEXT), "actor": ("approver", *TEXT), "at": ("decided_at", *INSTANT)},
}
# Facts kept in another table, or as a link, rather than in the row's own columns.
ELSEWHERE = {"dealer": ("id",), "vehicle": ("id", "base", "pack"), "pack": ("id", "vehicle"), "reading": ("id", "vehicle", "pack"), "prediction": ("id", "vehicle"), "prediction_outcome": ("id", "vehicle", "prediction"), "decision": ("id", "vehicle")}


def split(kind, record):
    """(columns, rest): the record's own columns, and what has no exact column."""
    columns, rest = {}, {k: v for k, v in record.items() if k not in FIELDS[kind] and k not in ELSEWHERE[kind]}
    for field, (column, to, back) in FIELDS[kind].items():
        value = None
        if field in record:
            try:
                value = None if record[field] is None else to(record[field])
                exact = value is not None and back(value) == record[field]
            except (TypeError, ValueError, InvalidOperation):
                value, exact = None, False
            if not exact:
                rest[field] = record[field]
        columns[column] = value
    return columns, rest


def _synthetic(record, vehicle_is=False):
    from .ml.drift import is_real  # it imports the health model; only needed when writing

    return vehicle_is or not is_real(record, record)


def _km(miles):
    return None if miles is None else miles * KM_PER_MILE


def derived(kind, record, vehicle_synthetic=False):
    """Columns worked out from the record rather than copied from one field."""
    if kind == "vehicle":
        return {"synthetic": _synthetic(record)}
    if kind == "pack":
        return {"is_original": record["identifier"] == "original", "synthetic": vehicle_synthetic}
    if kind == "reading":
        return {"method": app_method(record), "odometer_km": _km(record.get("miles")), "synthetic": _synthetic(record, vehicle_synthetic)}
    if kind == "prediction_outcome":
        return {"synthetic": bool(record.get("synthetic"))}
    if kind == "decision":
        low, high = (record.get("recommendation") or {}).get("interval") or (None, None)
        money = [None if x is None else _money(x) for x in (low, high)]
        return {"policy_version": (record.get("policy") or {}).get("version"), "offer_low": money[0], "offer_high": money[1], "synthetic": vehicle_synthetic}
    return {"synthetic": vehicle_synthetic}


# --- writes ---------------------------------------------------------------------------------


def put(s, kind, id, record, dealer):
    """Write one record's `core` rows. Anything that does not fit raises, so the request fails
    and neither copy changes."""
    if kind not in KINDS:
        return
    with scoped(s, dealer) as t:
        if kind == "dealer":
            _put_dealer(t, s, id, record)
        elif kind == "vehicle":
            _put_vehicle(t, s, id, record)
        else:
            WRITERS[kind](t, id, record, _vehicle_is_synthetic(t, s, record["vehicle"]))


def _row(t, kind, id, record, vehicle_synthetic=False):
    columns, rest = split(kind, record)
    row = {"id": key(t.dealer, kind, id), "record_id": id, **columns, **derived(kind, record, vehicle_synthetic)}
    row["snapshot" if kind == "decision" else "extra"] = rest
    if kind == "reading" and row["created_at"] is None:
        del row["created_at"]
    return row


def _put_dealer(t, s, id, record):
    row = _row(t, "dealer", id, record)
    row["currency"] = row["currency"] or "USD"
    t.insert("dealer", row, conflict="update")
    dealer_switches(s, t)


def dealer_switches(s, t):
    """Mode and the kill switch are set on the platform's dealer row (platform/dealers.py)."""
    t.run("UPDATE {core}.dealer d SET mode=p.mode, enabled=(p.enabled=1), updated_at=now() FROM platform_dealers p WHERE p.dealer_id=d.dealer_id AND d.dealer_id=:dealer_id")


def _ensure_dealer(t):
    """A dealer can have cars before it has a dealer record."""
    t.insert("dealer", {"id": key(t.dealer, "dealer", t.dealer), "name": t.dealer})


def _currency(t):
    return t.run("SELECT currency FROM {core}.dealer WHERE dealer_id=:dealer_id").scalar_one()


def _put_vehicle(t, s, id, record):
    _ensure_dealer(t)
    row = _row(t, "vehicle", id, record)
    t.insert("vehicle", row, conflict="update")
    _put_valuation(t, row, record)
    pack = record.get("pack")
    t.run("UPDATE {core}.battery_pack SET active=false, updated_at=now() WHERE dealer_id=:dealer_id AND vehicle_id=:v AND active AND name IS DISTINCT FROM :n", v=row["id"], n=pack)
    if pack is not None:
        pack_id = _ensure_pack(t, id, pack, row["synthetic"])
        t.run("UPDATE {core}.battery_pack SET active=true, updated_at=now() WHERE dealer_id=:dealer_id AND id=:i AND NOT active", i=pack_id)


def _put_valuation(t, vehicle, record):
    """A new row whenever the starting value, its source or its date changes."""
    if record.get("base") is None:
        return
    about = {k: record[k] for k in ("base_source", "base_effective_date") if k in record}
    amount = _money(record["base"])
    if float(amount) != record["base"]:
        about["base"] = record["base"]
    last = t.run("SELECT amount, extra FROM {core}.vehicle_valuation WHERE dealer_id=:dealer_id AND vehicle_id=:v ORDER BY seq DESC LIMIT 1", v=vehicle["id"]).first()
    if last and last.amount == amount and last.extra == about:
        return
    try:
        effective = _midnight(record["base_effective_date"])
    except (KeyError, TypeError, ValueError):
        effective = datetime.now(timezone.utc)
    t.insert("vehicle_valuation", {
        "id": uuid.uuid4(), "vehicle_id": vehicle["id"], "amount": amount, "currency": _currency(t), "kind": "starting_value",
        "effective_at": effective, "source": record.get("base_source") or record.get("provenance"), "synthetic": vehicle["synthetic"], "extra": about,
    })


def _vehicle_is_synthetic(t, s, vehicle):
    """Also makes sure the car is there: one saved while double writing was off is copied now."""
    sql = "SELECT synthetic FROM {core}.vehicle WHERE dealer_id=:dealer_id AND record_id=:r"
    found = t.run(sql, r=vehicle).scalar()
    if found is None:
        payload = t.run("SELECT payload FROM records WHERE kind='vehicle' AND id=:r AND dealer=:dealer_id", r=vehicle).scalar()
        if payload is None:
            raise LookupError("This row belongs to a vehicle that is not on file")
        _put_vehicle(t, s, vehicle, json.loads(payload))
        found = t.run(sql, r=vehicle).scalar_one()
    return found


def _pack_key(dealer, vehicle, name):
    return key(dealer, "pack", [vehicle, name])


def _ensure_pack(t, vehicle, pack, synthetic):
    """Cars and readings name a pack before its own record exists."""
    id = _pack_key(t.dealer, vehicle, pack)
    t.insert("battery_pack", {"id": id, "vehicle_id": key(t.dealer, "vehicle", vehicle), "name": pack, "is_original": pack == "original", "synthetic": synthetic})
    return id


def _put_pack(t, id, record, synthetic):
    vehicle = key(t.dealer, "vehicle", record["vehicle"])
    row = dict(_row(t, "pack", id, record, synthetic), id=_pack_key(t.dealer, record["vehicle"], record["identifier"]), vehicle_id=vehicle)
    t.insert("battery_pack", row, conflict="update")
    if record.get("preceding_segment") and row["installed_on"]:
        t.run("UPDATE {core}.battery_pack SET removed_on=:on, updated_at=now() WHERE dealer_id=:dealer_id AND vehicle_id=:v AND name=:n AND removed_on IS DISTINCT FROM :on",
              on=row["installed_on"], v=vehicle, n=record["preceding_segment"])


def _put_reading(t, id, record, synthetic):
    vehicle = key(t.dealer, "vehicle", record["vehicle"])
    newer = record.get("superseded_by")
    row = dict(_row(t, "reading", id, record, synthetic), vehicle_id=vehicle, pack_id=_ensure_pack(t, record["vehicle"], record["pack"], synthetic),
               superseded_by=key(t.dealer, "reading", newer) if newer else None)
    t.insert("battery_reading", row, conflict="update")
    event = key(t.dealer, "odometer", id)
    if row["odometer_km"] is None or newer:  # the corrected reading carries the right mileage
        t.run("DELETE FROM {core}.odometer_event WHERE dealer_id=:dealer_id AND id=:i", i=event)
    else:
        t.insert("odometer_event", {"id": event, "vehicle_id": vehicle, "read_at": row["measured_at"], "km": row["odometer_km"], "source": "Battery reading",
                                    "synthetic": row["synthetic"], "extra": {"reading": id}}, conflict="update")


def _put_prediction(t, id, record, synthetic):
    t.insert("prediction", dict(_row(t, "prediction", id, record, synthetic), vehicle_id=key(t.dealer, "vehicle", record["vehicle"])))


def _put_outcome(t, id, record, synthetic):
    prediction = key(t.dealer, "prediction", record["prediction"])
    if t.run("SELECT 1 FROM {core}.prediction WHERE dealer_id=:dealer_id AND id=:i", i=prediction).first() is None:
        # Saved while double writing was off: copy it now, as a car is.
        payload = t.run("SELECT payload FROM records WHERE kind='prediction' AND id=:r AND dealer=:dealer_id", r=record["prediction"]).scalar()
        if payload is None:
            raise LookupError("This outcome belongs to a prediction that is not on file")
        _put_prediction(t, record["prediction"], json.loads(payload), synthetic)
    t.insert("prediction_outcome", dict(_row(t, "prediction_outcome", id, record, synthetic), prediction_id=prediction))


def _put_decision(t, id, record, synthetic):
    vehicle = key(t.dealer, "vehicle", record["vehicle"])
    row = dict(_row(t, "decision", id, record, synthetic), vehicle_id=vehicle, currency=_currency(t), source="voltvault")
    t.insert("appraisal", row)
    for p in behind(record):
        prediction = key(t.dealer, "decision-prediction", [id, p["model"]])
        t.insert("prediction", {"id": prediction, "vehicle_id": vehicle, "predicted_at": row["decided_at"], "source": "appraisal", "synthetic": synthetic, **p})
        t.insert("appraisal_prediction", {"id": key(t.dealer, "appraisal-prediction", [id, p["model"]]), "appraisal_id": row["id"], "prediction_id": prediction, "synthetic": synthetic})


WRITERS = {"pack": _put_pack, "reading": _put_reading, "prediction": _put_prediction, "prediction_outcome": _put_outcome, "decision": _put_decision}


def behind(decision):
    """The predictions an offer was made from, as the decision stored them. A decision from
    before model versions were kept has none. No value is worked out again here."""
    models = decision.get("models") or {}
    versions, ranges = models.get("versions") or {}, models.get("ranges") or {}
    pricing = (decision.get("recommendation") or {}).get("pricing") or {}
    inputs = {"as_of": models.get("as_of"), "readings": [r.get("id") for r in (models.get("inputs") or {}).get("readings") or []]}
    found = (
        ("H", ranges.get("health_80"), None, 0.8, "% of original capacity"),
        ("L", ranges.get("health_at_horizon_90"), pricing.get("expected_at_horizon"), pricing.get("coverage"), "% of original capacity at the pricing horizon"),
        ("P", ranges.get("offer"), None, pricing.get("coverage"), "trade-in offer"),
    )
    return [
        {"model": m, "model_version": versions[m], "inputs": inputs, "estimate": estimate, "low": span[0], "high": span[1], "coverage": coverage,
         "extra": {"unit": unit, "horizon_years": pricing.get("horizon_years")} if m == "L" else {"unit": unit}}
        for m, span, estimate, coverage, unit in found
        if span and m in versions
    ]


def delete(s, kind, id, dealer):
    """Remove one record's row. A vehicle takes everything about that car with it."""
    if kind not in KINDS:
        return
    with scoped(s, dealer) as t:
        if kind == "decision":
            t.run("DELETE FROM {core}.prediction p USING {core}.appraisal_prediction l, {core}.appraisal a WHERE p.dealer_id=:dealer_id AND p.id=l.prediction_id AND l.appraisal_id=a.id AND a.record_id=:r", r=id)
        if kind == "reading":
            t.run("DELETE FROM {core}.odometer_event WHERE dealer_id=:dealer_id AND id=:i", i=key(dealer, "odometer", id))
        t.run(f"DELETE FROM {{core}}.{TABLE[kind]} WHERE dealer_id=:dealer_id AND record_id=:r", r=id)


def delete_all(s, dealer):
    with scoped(s, dealer) as t:
        t.run("DELETE FROM {core}.dealer WHERE dealer_id=:dealer_id")


# --- reading back and comparing ------------------------------------------------------------------

READ = {
    "vehicle": (
        "SELECT x.*, w.amount AS base_amount, w.extra AS base_extra, p.name AS pack_name FROM {core}.vehicle x "
        "LEFT JOIN LATERAL (SELECT amount, extra FROM {core}.vehicle_valuation w WHERE w.dealer_id=x.dealer_id AND w.vehicle_id=x.id ORDER BY seq DESC LIMIT 1) w ON true "
        "LEFT JOIN {core}.battery_pack p ON p.dealer_id=x.dealer_id AND p.vehicle_id=x.id AND p.active"
    ),
    "reading": "SELECT x.*, v.record_id AS vehicle_record, p.name AS pack_name FROM {core}.battery_reading x JOIN {core}.vehicle v ON v.id=x.vehicle_id JOIN {core}.battery_pack p ON p.id=x.pack_id",
    "prediction_outcome": "SELECT x.*, v.record_id AS vehicle_record, p.record_id AS prediction_record FROM {core}.prediction_outcome x JOIN {core}.prediction p ON p.id=x.prediction_id JOIN {core}.vehicle v ON v.id=p.vehicle_id",
}


def rows(t, kind):
    linked = f"SELECT x.*, v.record_id AS vehicle_record FROM {{core}}.{TABLE[kind]} x JOIN {{core}}.vehicle v ON v.id=x.vehicle_id"
    sql = READ.get(kind) or ("SELECT x.* FROM {core}.dealer x" if kind == "dealer" else linked)
    return {r["record_id"]: dict(r) for r in t.run(sql + " WHERE x.dealer_id=:dealer_id AND x.record_id IS NOT NULL").mappings()}


def rebuild(kind, row):
    """The record as the app wrote it, from its `core` row."""
    out = {"id": row["record_id"]}
    if kind in ("pack", "reading", "prediction", "prediction_outcome", "decision"):
        out["vehicle"] = row["vehicle_record"]
    if kind == "prediction_outcome":
        out["prediction"] = row["prediction_record"]
    if kind in ("vehicle", "reading") and row["pack_name"] is not None:
        out["pack"] = row["pack_name"]
    if kind == "vehicle" and row["base_amount"] is not None:
        out["base"] = row["base_extra"].get("base", float(row["base_amount"]))
    for field, (column, _, back) in FIELDS[kind].items():
        if row[column] is not None:
            out[field] = back(row[column])
    return out | row["snapshot" if kind == "decision" else "extra"]


def _records(c, kind, dealer):
    return {i: json.loads(p) for i, p in c.execute(text("SELECT id, payload FROM records WHERE kind=:k AND dealer=:d"), {"k": kind, "d": dealer})}


def _differences(kind, record, row, vehicle_synthetic):
    rebuilt = rebuild(kind, row)
    wrong = [f for f in sorted(record.keys() | rebuilt.keys()) if (f in record, record.get(f)) != (f in rebuilt, rebuilt.get(f))]
    columns, _ = split(kind, record)
    if kind == "dealer":
        columns["currency"] = columns["currency"] or "USD"
    for column, value in {**columns, **derived(kind, record, vehicle_synthetic)}.items():
        if row[column] != value and not (kind == "reading" and column == "created_at" and value is None):
            wrong.append("column " + column)
    return wrong


def compare(s, dealer):
    """Every record against its `core` row: {"checked": {kind: n}, "differences": [...]}."""
    c = _connection(s)
    old = {kind: _records(c, kind, dealer) for kind in KINDS}
    checked, differences = {}, []
    with scoped(c, dealer) as t:
        synthetic = {}
        for kind in KINDS:
            new = rows(t, kind)
            checked[kind] = len(old[kind])
            for id in sorted(old[kind].keys() | new.keys()):
                if id not in new or id not in old[kind]:
                    wrong = ["missing in core" if id not in new else "not in records"]
                else:
                    record = old[kind][id]
                    wrong = _differences(kind, record, new[id], synthetic.get(record.get("vehicle"), False))
                if wrong:
                    differences.append({"kind": kind, "id": id, "fields": wrong})
            if kind == "vehicle":
                synthetic = {i: r["synthetic"] for i, r in new.items()}
    return {"checked": checked, "differences": differences}


def copy(s, dealer):
    """Copy a dealer's records into `core` and remove rows whose record is gone. Safe to run
    again. A record that does not fit is listed and skipped, never changed to fit."""
    c = _connection(s)
    copied, failed = {}, []
    for kind in KINDS:
        records = _records(c, kind, dealer)
        with scoped(c, dealer) as t:
            gone = sorted(rows(t, kind).keys() - records.keys())
        for id in gone:
            delete(c, kind, id, dealer)
        copied[kind] = 0
        for id, record in records.items():
            point = c.begin_nested()
            try:
                put(c, kind, id, record, dealer)
                point.commit()
                copied[kind] += 1
            except Exception as e:  # noqa: BLE001 - reported to the operator, by type only
                point.rollback()
                failed.append({"kind": kind, "id": id, "reason": type(getattr(e, "orig", e)).__name__})
    return {"copied": copied, "failed": failed}
