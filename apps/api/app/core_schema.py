"""Schema `core`: the main facts as real tables, written beside `records` (FULL_PLAN steps 7, 9).

With CORE_WRITES=on, store.put also writes the matching `core` row in the same transaction, so
both commit or neither does. Deals, repair orders and consent come from the Tekion platform's
clean tables instead of `records`, and are mirrored the same way (`mirror`). PostgreSQL only,
and only after `alembic upgrade head` and `python -m scripts.platform.core_backfill`.

Reads come from the old copies unless CORE_READS names the kind (`vehicle,reading` or `all`).
The old copies are always written too, so taking a kind out of CORE_READS switches it back.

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
KINDS = ("dealer", "vehicle", "pack", "visit", "repair_order", "attachment", "reading", "prediction", "prediction_outcome", "decision", "report", "deal", "consent", "audit", "access_log")
# Kinds whose old copy is a clean table, not `records`: (table, its key).
CLEAN = {"repair_order": ("service_visits", "ro_id"), "deal": ("deals", "deal_id"), "consent": ("data_consent", "scope")}
MIRRORED = {table: kind for kind, (table, _) in CLEAN.items()}
TABLE = {"dealer": "dealer", "visit": "service_visit", "repair_order": "service_visit", "attachment": "attachment", "report": "report", "deal": "deal", "consent": "consent",
         "audit": "audit_log", "access_log": "access_log", "vehicle": "vehicle", "pack": "battery_pack", "reading": "battery_reading", "prediction": "prediction", "prediction_outcome": "prediction_outcome", "decision": "appraisal"}
JSON_COLUMNS = ("extra", "inputs", "snapshot", "op_codes")
NO_TIME = "_no_created_at"
_found = WeakKeyDictionary()
_said = set()


def _connection(s):
    return s.connection() if isinstance(s, Session) else s


def name(c):
    """`core`, or `<schema>_core` when the app's tables are not in public. None if missing."""
    if c.engine not in _found:
        current = c.execute(text("SELECT current_schema()")).scalar()
        wanted = "core" if current == "public" else f"{current}_core"
        there = c.execute(text("SELECT to_regclass(:t)"), {"t": f'"{wanted}".access_log'}).scalar()
        if not there:
            return None  # not remembered: Alembic may still create it
        _found[c.engine] = wanted
    return _found[c.engine]


def _say_once(message):
    """A wrong setting is met on every read and write: one line for each process, not a flood."""
    if message not in _said:
        _said.add(message)
        log.error(message)


def writing(s):
    """Is this session's database double writing?"""
    if os.getenv("CORE_WRITES", "off").lower() != "on":
        return False
    c = _connection(s)
    if c.dialect.name != "postgresql":
        return False
    if name(c) is None:
        _say_once("CORE_WRITES is on but the core schema is missing: run `alembic upgrade head`, then the backfill")
        return False
    return True


def reading(s, kind):
    """Should this kind be read from `core`? Only while double writing keeps it up to date."""
    wanted = {k.strip() for k in os.getenv("CORE_READS", "").lower().split(",")}
    if kind not in KINDS or not wanted & {kind, "all"}:
        return False
    if writing(s):
        return True
    if _connection(s).dialect.name == "postgresql":
        _say_once("CORE_READS needs CORE_WRITES=on and the core schema; reading the old copy")
    return False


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
            conflict = "(id) DO UPDATE SET " + ", ".join(f"{k}=excluded.{k}" for k in row if k != "id") + ", updated_at=now()"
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


def _ro_number(x):
    if x == "Not given":
        raise ValueError("not a number")
    return _text(x)


def _iso_day(x):
    return x.astimezone(timezone.utc).date().isoformat()


def _iso(x):
    return x.astimezone(timezone.utc).isoformat()


TEXT, DAY, WHOLE = (_text, _same), (_day, date.isoformat), (_whole, _same)
NUMBER, MONEY = (_number, _same), (_money, float)
JSON_TEXT = (json.loads, json.dumps)  # a list kept as text in a clean table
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
    "visit": {"ro": ("ro_number", _ro_number, _same)},
    "repair_order": {
        "ro_id": ("ro_number", *TEXT), "vin": ("vin", *TEXT), "date": ("closed_on", *DAY), "op_codes": ("op_codes", *JSON_TEXT), "source": ("source", *TEXT),
        "raw_event_id": ("raw_event_id", *TEXT),
    },
    "attachment": {"object_key": ("object_key", *TEXT), "mime": ("mime", *TEXT), "bytes": ("bytes", *WHOLE), "created_at": ("created_at", *INSTANT)},
    "report": {"token": ("token", *TEXT), "payload": ("snapshot", _same, _same), "integrity": ("integrity", *TEXT), "status": ("status", *TEXT)},
    "deal": {
        "deal_type": ("kind", *TEXT), "vin": ("vin", *TEXT), "trade_vin": ("trade_vin", *TEXT), "trade_fuel_type": ("trade_fuel_type", *TEXT), "trade_acv": ("acv", *MONEY),
        "trade_allowance": ("allowance", *MONEY), "recon_cost": ("recon_cost", *MONEY), "sale_price": ("sale_price", *MONEY), "date": ("closed_on", *DAY),
        "source": ("source", *TEXT), "raw_event_id": ("raw_event_id", *TEXT),
    },
    "consent": {"scope": ("scope", *TEXT), "signed_date": ("signed_on", *DAY), "revoked_at": ("revoked_at", *INSTANT), "source": ("source", *TEXT)},
    "audit": {"entity": ("entity", *TEXT), "action": ("action", *TEXT), "actor": ("actor", *TEXT), "at": ("at", *INSTANT)},
    "access_log": {"path": ("path", *TEXT), "resource": ("resource", *TEXT), "entity": ("entity", *TEXT), "role": ("role", *TEXT), "action": ("action", *TEXT), "at": ("at", *INSTANT)},
    "decision": {"base": ("base", *MONEY), "accepted": ("accepted", *MONEY), "reason": ("reason", *TEXT), "actor": ("approver", *TEXT), "at": ("decided_at", *INSTANT)},
}
# Facts kept in another table, or as a link, rather than in the row's own columns.
ELSEWHERE = {"dealer": ("id",), "vehicle": ("id", "base", "pack"), "pack": ("id", "vehicle"), "reading": ("id", "vehicle", "pack"), "prediction": ("id", "vehicle"), "prediction_outcome": ("id", "vehicle", "prediction"), "decision": ("id", "vehicle"),
             "visit": ("id", "vehicle"), "repair_order": ("dealer_id",), "attachment": ("id",), "report": ("id", "vehicle"), "deal": ("dealer_id", "deal_id"), "consent": ("dealer_id",),
             "audit": ("id",), "access_log": ("id",)}


def _identical(a, b):
    """The same JSON, not only equal: 99 and 99.0 print differently and hash differently, and a
    report's integrity is a hash. A whole number therefore also stays in `extra`."""
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def split(kind, record):
    """(columns, rest): the record's own columns, and what has no exact column."""
    columns, rest = {}, {k: v for k, v in record.items() if k not in FIELDS[kind] and k not in ELSEWHERE[kind]}
    for field, (column, to, back) in FIELDS[kind].items():
        value = None
        if field in record:
            try:
                value = None if record[field] is None else to(record[field])
                exact = value is not None and _identical(back(value), record[field])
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
    if kind == "report":
        expires = (record.get("payload") or {}).get("expires_on")
        return {"expires_at": _day(expires) if expires else None, "synthetic": vehicle_synthetic}
    if kind == "attachment":
        return {"sha256": record["id"]}
    if kind in ("audit", "access_log"):
        return {}
    if kind == "prediction_outcome" or kind in CLEAN:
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
        elif kind in ALONE:
            _ensure_dealer(t)
            ALONE[kind](t, kind, id, record)
        elif kind == "vehicle":
            _put_vehicle(t, s, id, record)
        else:
            WRITERS[kind](t, id, record, _vehicle_is_synthetic(t, s, record["vehicle"]))


def _row(t, kind, id, record, vehicle_synthetic=False):
    columns, rest = split(kind, record)
    row = {"id": key(t.dealer, kind, id), "record_id": _record_id(kind, id), **columns, **derived(kind, record, vehicle_synthetic)}
    row["snapshot" if kind == "decision" else "extra"] = rest
    if "created_at" in row and row["created_at"] is None:
        del row["created_at"]  # the database fills it in, and NO_TIME says it was not ours
        if "created_at" not in record:
            rest[NO_TIME] = True
    return row


def _record_id(kind, id):
    """Visits and repair orders share a table, so a repair order's id says what it is."""
    return f"ro:{id}" if kind == "repair_order" else id


def mirror(s, table, id, dealer):
    """Copy one clean-table row into `core`, as the table now holds it."""
    if table not in MIRRORED or not writing(s):
        return
    kind = MIRRORED[table]
    row = _connection(s).execute(text(f"SELECT * FROM {table} WHERE dealer_id=:d AND {CLEAN[kind][1]}=:i"), {"d": dealer, "i": id}).mappings().first()
    if row:
        put(s, kind, id, dict(row), dealer)


def mirror_deleted(s, dealer):
    """The dealer's clean rows are gone (demo reset or a deletion request)."""
    if writing(s):
        with scoped(s, dealer) as t:
            t.run("DELETE FROM {core}.deal WHERE dealer_id=:dealer_id")
            t.run("DELETE FROM {core}.consent WHERE dealer_id=:dealer_id")
            t.run("DELETE FROM {core}.service_visit WHERE dealer_id=:dealer_id AND record_id LIKE 'ro:%'")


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
    if row["vin"]:  # deals and repair orders can arrive before their car
        here = {"v": row["id"], "vin": row["vin"]}
        t.run("UPDATE {core}.service_visit SET vehicle_id=:v WHERE dealer_id=:dealer_id AND vin=:vin AND vehicle_id IS NULL", **here)
        t.run("UPDATE {core}.deal SET sold_vehicle_id=:v WHERE dealer_id=:dealer_id AND vin=:vin AND sold_vehicle_id IS NULL", **here)
        t.run("UPDATE {core}.deal SET traded_vehicle_id=:v WHERE dealer_id=:dealer_id AND trade_vin=:vin AND traded_vehicle_id IS NULL", **here)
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
    if not _identical(float(amount), record["base"]):
        about["base"] = record["base"]
    last = t.run("SELECT amount, extra FROM {core}.vehicle_valuation WHERE dealer_id=:dealer_id AND vehicle_id=:v ORDER BY seq DESC LIMIT 1", v=vehicle["id"]).first()
    if last and last.amount == amount and _identical(last.extra, about):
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
    row = dict(_row(t, "reading", id, record, synthetic), vehicle_id=vehicle, visit_id=_find(t, "service_visit", record.get("visit")), attachment_id=_find(t, "attachment", record.get("attachment")), pack_id=_ensure_pack(t, record["vehicle"], record["pack"], synthetic),
               superseded_by=key(t.dealer, "reading", newer) if newer else None)
    t.insert("battery_reading", row, conflict="update")
    event = key(t.dealer, "odometer", id)
    if row["odometer_km"] is None or newer:  # the corrected reading carries the right mileage
        t.run("DELETE FROM {core}.odometer_event WHERE dealer_id=:dealer_id AND id=:i", i=event)
    else:
        t.insert("odometer_event", {"id": event, "vehicle_id": vehicle, "read_at": row["measured_at"], "km": row["odometer_km"], "source": "Battery reading",
                                    "synthetic": row["synthetic"], "extra": {"reading": id}}, conflict="update")


def _find(t, table, record_id):
    """The id of a row this one points at, or None when it is not on file."""
    return t.run(f"SELECT id FROM {{core}}.{table} WHERE dealer_id=:dealer_id AND record_id=:r", r=record_id).scalar() if record_id else None


def _car(t, vin):
    return t.run("SELECT id FROM {core}.vehicle WHERE dealer_id=:dealer_id AND vin=:v", v=vin).scalar() if vin else None


def _put_service_visit(t, row, field):
    """One repair-order number belongs to one row. When another row has it already (a visit
    opened by hand and Tekion's own record of it), this one keeps the number in `extra`."""
    number = row["ro_number"]
    if number and t.run("SELECT 1 FROM {core}.service_visit WHERE dealer_id=:dealer_id AND ro_number=:n AND id<>:i", n=number, i=row["id"]).first():
        row["ro_number"], row["extra"] = None, dict(row["extra"], **{field: number})
    t.insert("service_visit", row, conflict="update")


def _put_visit(t, id, record, synthetic):
    _put_service_visit(t, dict(_row(t, "visit", id, record, synthetic), vehicle_id=key(t.dealer, "vehicle", record["vehicle"])), "ro")


def _put_report(t, id, record, synthetic):
    t.insert("report", dict(_row(t, "report", id, record, synthetic), vehicle_id=key(t.dealer, "vehicle", record["vehicle"])), conflict="update")


def _put_repair_order(t, kind, id, record):
    _put_service_visit(t, dict(_row(t, kind, id, record), vehicle_id=_car(t, record.get("vin"))), "ro_id")


def _put_deal(t, kind, id, record):
    row = dict(_row(t, kind, id, record), currency=_currency(t), sold_vehicle_id=_car(t, record.get("vin")), traded_vehicle_id=_car(t, record.get("trade_vin")))
    t.insert("deal", row, conflict="update")


def _put_changing(t, kind, id, record):
    t.insert(TABLE[kind], _row(t, kind, id, record), conflict="update")


def _put_log(t, kind, id, record):
    t.insert(TABLE[kind], _row(t, kind, id, record))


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


WRITERS = {"pack": _put_pack, "reading": _put_reading, "prediction": _put_prediction, "prediction_outcome": _put_outcome, "decision": _put_decision, "visit": _put_visit, "report": _put_report}
# Kinds that do not belong to a car on file.
ALONE = {"repair_order": _put_repair_order, "deal": _put_deal, "consent": _put_changing, "attachment": _put_changing, "audit": _put_log, "access_log": _put_log}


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
        t.run(f"DELETE FROM {{core}}.{TABLE[kind]} WHERE dealer_id=:dealer_id AND record_id=:r", r=_record_id(kind, id))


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
# How each kind is listed: oldest first, as `records` grew. The id settles a tie.
ORDER = {"reading": "x.created_at, x.measured_at, x.record_id", "prediction": "x.predicted_at, x.record_id", "decision": "x.decided_at, x.record_id", "audit": "x.at, x.record_id",
         "access_log": "x.at, x.record_id", "deal": "x.closed_on, x.record_id", "repair_order": "x.closed_on, x.record_id"}
# The indexed lookup by car: what a car's rows of each kind are found by.
BY_CAR = {"pack": "x.vehicle_id=:car", "visit": "x.vehicle_id=:car", "reading": "x.vehicle_id=:car", "prediction": "x.vehicle_id=:car", "prediction_outcome": "p.vehicle_id=:car",
          "decision": "x.vehicle_id=:car", "report": "x.vehicle_id=:car", "audit": "x.entity=:car"}


def get(s, kind, id, dealer):
    with scoped(s, dealer) as t:
        found = rows(t, kind, "x.record_id=:r", r=_record_id(kind, id))
    return rebuild(kind, found[id]) if found else None


def all_records(s, kind, dealer):
    with scoped(s, dealer) as t:
        return [rebuild(kind, r) for r in rows(t, kind).values()]


def for_vehicle(s, kind, vehicle, dealer):
    """One car's records, by index. The audit log is kept by the id of what changed."""
    with scoped(s, dealer) as t:
        return [rebuild(kind, r) for r in rows(t, kind, BY_CAR[kind], car=vehicle if kind == "audit" else key(dealer, "vehicle", vehicle)).values()]


def rows(t, kind, where="true", **values):
    linked = f"SELECT x.*, v.record_id AS vehicle_record FROM {{core}}.{TABLE[kind]} x JOIN {{core}}.vehicle v ON v.id=x.vehicle_id"
    sql = READ.get(kind) or (f"SELECT x.* FROM {{core}}.{TABLE[kind]} x" if kind == "dealer" or kind in ALONE else linked)
    which = {"visit": " AND x.record_id NOT LIKE 'ro:%'", "repair_order": " AND x.record_id LIKE 'ro:%'"}.get(kind, "")
    sql += f" WHERE x.dealer_id=:dealer_id AND x.record_id IS NOT NULL{which} AND {where} ORDER BY {ORDER.get(kind, 'x.created_at, x.record_id')}"
    return {r["record_id"].removeprefix("ro:") if kind == "repair_order" else r["record_id"]: dict(r) for r in t.run(sql, **values).mappings()}


def rebuild(kind, row):
    """The record as the app wrote it, from its `core` row."""
    if kind in CLEAN:
        out = {"dealer_id": row["dealer_id"], CLEAN[kind][1]: row["record_id"].removeprefix("ro:")}
    else:
        out = {"id": row["record_id"]}
    if "vehicle_record" in row:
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
    out |= row["snapshot" if kind == "decision" else "extra"]
    if out.pop(NO_TIME, False):
        out.pop("created_at", None)
    return out


def _records(c, kind, dealer):
    if kind in CLEAN:
        table, id = CLEAN[kind]
        return {r[id]: dict(r) for r in c.execute(text(f"SELECT * FROM {table} WHERE dealer_id=:d"), {"d": dealer}).mappings()}
    return {i: json.loads(p) for i, p in c.execute(text("SELECT id, payload FROM records WHERE kind=:k AND dealer=:d"), {"k": kind, "d": dealer})}


def _differences(kind, record, row, vehicle_synthetic):
    rebuilt = rebuild(kind, row)
    wrong = [f for f in sorted(record.keys() | rebuilt.keys()) if (f in record) != (f in rebuilt) or not _identical(record.get(f), rebuilt.get(f))]
    columns, _ = split(kind, record)
    if kind == "dealer":
        columns["currency"] = columns["currency"] or "USD"
    for column, value in {**columns, **derived(kind, record, vehicle_synthetic)}.items():
        # The database fills in a missing time; a repair-order number can be held by another row.
        explained = value is None if column == "created_at" else column == "ro_number" and row[column] is None
        if row[column] != value and not explained:
            wrong.append("column " + column)
    return wrong


def _missing_links(kind, record, row, old, cars):
    """Links to other rows that are on file but not set."""
    if kind == "reading":
        wanted = {"visit_id": record.get("visit") in old["visit"], "attachment_id": record.get("attachment") in old["attachment"]}
        return ["link " + c for c, here in wanted.items() if here != (row[c] is not None)]
    wanted = {"repair_order": {"vehicle_id": "vin"}, "deal": {"sold_vehicle_id": "vin", "traded_vehicle_id": "trade_vin"}}.get(kind, {})
    return ["link " + c for c, vin in wanted.items() if row[c] != cars.get(record.get(vin))]


def compare(s, dealer):
    """Every record against its `core` row: {"checked": {kind: n}, "differences": [...]}."""
    c = _connection(s)
    old = {kind: _records(c, kind, dealer) for kind in KINDS}
    checked, differences = {}, []
    with scoped(c, dealer) as t:
        synthetic, cars = {}, {}
        for kind in KINDS:
            new = rows(t, kind)
            checked[kind] = len(old[kind])
            for id in sorted(old[kind].keys() | new.keys()):
                if id not in new or id not in old[kind]:
                    wrong = ["missing in core" if id not in new else "not in records"]
                else:
                    record = old[kind][id]
                    wrong = _differences(kind, record, new[id], synthetic.get(record.get("vehicle"), False))
                    wrong += _missing_links(kind, record, new[id], old, cars)
                if wrong:
                    differences.append({"kind": kind, "id": id, "fields": wrong})
            if kind == "vehicle":
                synthetic = {i: r["synthetic"] for i, r in new.items()}
                cars = {r["vin"]: r["id"] for r in new.values() if r["vin"]}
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
