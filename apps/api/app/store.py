import os
import re
import json
from datetime import date, timedelta, datetime, timezone
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from pathlib import Path
from . import core_schema

ON_VERCEL = os.getenv("VERCEL") == "1"


def normalize_database_url(url):
    """Use the psycopg 3 driver for every PostgreSQL URL; query parameters such as
    sslmode=require pass through unchanged."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _database_url():
    url = os.getenv("DATABASE_URL", "").strip()
    if ON_VERCEL:
        # Without DATABASE_URL each serverless instance gets its own /tmp database:
        # usable for a look around, but not persistent (see /api/health).
        if not url or url.startswith("sqlite"):
            url = "sqlite:////tmp/battery.db"
    else:
        Path("data").mkdir(exist_ok=True)
        url = url or "sqlite:///./data/battery.db"
    return normalize_database_url(url)


database_url = _database_url()
_options = {}
if database_url.startswith("sqlite"):
    _options["connect_args"] = {"check_same_thread": False}
else:
    # Transaction-mode poolers (Neon's pooled URL, PgBouncer) cannot keep prepared
    # statements between transactions.
    _options["connect_args"] = {"prepare_threshold": None}
if ON_VERCEL:
    # Serverless instances freeze between requests; pooled connections would go stale.
    _options["poolclass"] = NullPool
engine = create_engine(database_url, **_options)
DATABASE = engine.dialect.name
# SQLite on Vercel lives in one instance's /tmp and disappears with it.
PERSISTENT = not (ON_VERCEL and DATABASE == "sqlite")
# Lock wait for migrate and seeding at import.
SEED_WAIT = "60s"


_EVERY_DEALER, _ONE_DEALER = 724619302, 724619303


def serialize_write(connection, wait="5s", dealer=None):
    """Serialize aggregate mutations across workers; released on commit/rollback.

    With a dealer, writes wait only for other writes of that dealer, so two dealers can
    write at once. Without one (start-up, demo reset) the lock waits for every dealer and
    holds them all. Either way cross-record checks stay atomic, including new
    record/idempotency keys. SQLite has one write lock for the whole file.
    PostgreSQL reads and public rate-limit upserts remain independent.
    Startup seeding waits longer, because a cold start may queue behind another
    instance seeding a fresh database over the network.
    """
    dialect = (
        connection.get_bind().dialect if isinstance(connection, Session) else connection.dialect
    )
    if dialect.name == "sqlite":
        connection.execute(text("BEGIN IMMEDIATE"))
    else:
        if not re.fullmatch(r"\d{1,4}(ms|s)", str(wait)):  # interpolated below: constants only
            raise ValueError("lock wait must look like 5s or 500ms")
        connection.execute(text(f"SET LOCAL lock_timeout = '{wait}'"))
        if dealer is None:
            connection.execute(text(f"SELECT pg_advisory_xact_lock({_EVERY_DEALER})"))
        else:
            # The big number is one lock for everyone; the pair is a lock per dealer.
            connection.execute(
                text(f"SELECT pg_advisory_xact_lock_shared({_EVERY_DEALER}), pg_advisory_xact_lock({_ONE_DEALER}, hashtext(:d))"),
                {"d": dealer},
            )


def now():
    return datetime.now(timezone.utc).isoformat()


def today():
    return (
        date.fromisoformat(os.getenv("ASSESSMENT_DATE", "2026-11-16"))
        if os.getenv("DEMO_MODE", "true") == "true"
        else date.today()
    )


RECORDS = "(kind VARCHAR(40) NOT NULL, id VARCHAR(100) NOT NULL, dealer VARCHAR(40) NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(kind,id,dealer))"


def migrate():
    """Start-up only adds: tables and indexes. Anything that changes or moves what is already
    there is run by hand (scripts/platform/manual_migrations.py)."""
    with engine.begin() as c:
        serialize_write(c, SEED_WAIT)
        fresh = not inspect(c).has_table("records")
        c.execute(text("CREATE TABLE IF NOT EXISTS records " + RECORDS))
        c.execute(
            text("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)")
        )
        c.execute(
            text(
                "INSERT INTO schema_migrations(version) SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=1)"
            )
        )
        if fresh:
            c.execute(text("INSERT INTO schema_migrations(version) SELECT 2 WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=2)"))
        elif inspect(c).get_pk_constraint("records")["constrained_columns"] != ["kind", "id", "dealer"]:
            raise RuntimeError("This database is from before dealers were kept apart. Run `python -m scripts.platform.manual_migrations record-keys --yes` first")
        c.execute(
            text(
                "CREATE TABLE IF NOT EXISTS public_tokens (token VARCHAR(100) PRIMARY KEY, dealer VARCHAR(40) NOT NULL, report_id VARCHAR(100) NOT NULL)"
            )
        )
        c.execute(
            text(
                'CREATE TABLE IF NOT EXISTS rate_limits (client VARCHAR(100) NOT NULL, "window" BIGINT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(client,"window"))'
            )
        )
        c.execute(
            text(
                "INSERT INTO schema_migrations(version) SELECT 3 WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=3)"
            )
        )
        # Appraisal agent traces (Turn 5): one row per run and per graph step, dealer-scoped.
        # LangGraph's own checkpoint tables are created by its saver (apps/api/app/agent/checkpoint.py).
        c.execute(
            text(
                "CREATE TABLE IF NOT EXISTS agent_runs (id VARCHAR(100) PRIMARY KEY, dealer VARCHAR(40) NOT NULL, vehicle VARCHAR(100) NOT NULL, status VARCHAR(40) NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, payload TEXT NOT NULL)"
            )
        )
        c.execute(
            text(
                "CREATE TABLE IF NOT EXISTS agent_steps (id VARCHAR(140) PRIMARY KEY, run_id VARCHAR(100) NOT NULL, dealer VARCHAR(40) NOT NULL, seq INTEGER NOT NULL, node VARCHAR(40) NOT NULL, status VARCHAR(40) NOT NULL, started_at VARCHAR(40) NOT NULL, finished_at VARCHAR(40), payload TEXT NOT NULL)"
            )
        )
        c.execute(text("CREATE INDEX IF NOT EXISTS agent_steps_run ON agent_steps (run_id, seq)"))
        c.execute(text("CREATE INDEX IF NOT EXISTS agent_runs_dealer ON agent_runs (dealer, status)"))


def _forget(s, kind, dealer):
    """Drop cached rows of a kind (None: every kind) after a write."""
    for k in [k for k in s.info if isinstance(k, tuple) and k[0] == "records" and k[2] == dealer and kind in (None, k[1])]:
        del s.info[k]


def put(s, kind, id, data, dealer="demo"):
    s.execute(
        text(
            "INSERT INTO records(kind,id,dealer,payload) VALUES (:k,:i,:d,:p) ON CONFLICT(kind,id,dealer) DO UPDATE SET payload=excluded.payload"
        ),
        {"k": kind, "i": id, "d": dealer, "p": json.dumps(data)},
    )
    _forget(s, kind, dealer)
    if core_schema.writing(s):
        core_schema.put(s, kind, id, data, dealer)


def delete(s, kind, id, dealer="demo"):
    """Remove one record, and its `core` row when double writing."""
    s.execute(text("DELETE FROM records WHERE kind=:k AND id=:i AND dealer=:d"), {"k": kind, "i": id, "d": dealer})
    _forget(s, kind, dealer)
    if core_schema.writing(s):
        core_schema.delete(s, kind, id, dealer)


def delete_all(s, dealer="demo"):
    """Remove every record of a dealer, and its `core` rows when double writing."""
    s.execute(text("DELETE FROM records WHERE dealer=:d"), {"d": dealer})
    _forget(s, None, dealer)
    if core_schema.writing(s):
        core_schema.delete_all(s, dealer)


def dealers(s):
    """Every dealer with records."""
    return list(s.execute(text("SELECT DISTINCT dealer FROM records ORDER BY dealer")).scalars())


def get(s, kind, id, dealer="demo"):
    if core_schema.reading(s, kind):
        return core_schema.get(s, kind, id, dealer)
    r = s.execute(
        text("SELECT payload FROM records WHERE kind=:k AND id=:i AND dealer=:d"),
        {"k": kind, "i": id, "d": dealer},
    ).scalar()
    return json.loads(r) if r else None


def all_records(s, kind, dealer="demo"):
    """Every record of a kind. The raw rows are cached on the request's session, so list
    views that assess each vehicle read each table once, not once per vehicle; put()
    clears the cached kind, and every call parses fresh copies callers may mutate."""
    key = ("records", kind, dealer)
    rows = s.info.get(key)
    if rows is None and core_schema.reading(s, kind):
        rows = s.info[key] = [json.dumps(r) for r in core_schema.all_records(s, kind, dealer)]
    if rows is None:
        rows = s.info[key] = list(
            s.execute(
                text("SELECT payload FROM records WHERE kind=:k AND dealer=:d"),
                {"k": kind, "d": dealer},
            ).scalars()
        )
    return [json.loads(r) for r in rows]


def for_vehicle(s, kind, vehicle, dealer="demo"):
    """One car's records of a kind (for `audit`, the entries about it). From `core` this is an
    indexed lookup. From `records` it filters the dealer's rows, as before. A page that lists
    many cars calls all_records first, and then this uses those rows."""
    if core_schema.reading(s, kind) and ("records", kind, dealer) not in s.info:
        key = ("records", kind, dealer, vehicle)
        if key not in s.info:
            s.info[key] = [json.dumps(r) for r in core_schema.for_vehicle(s, kind, vehicle, dealer)]
        return [json.loads(r) for r in s.info[key]]
    field = "entity" if kind == "audit" else "vehicle"
    return [r for r in all_records(s, kind, dealer) if r[field] == vehicle]


def consume_public_request(client_key, window):
    """Atomic database counter, shared by every worker and persisted on 404/410."""
    with engine.begin() as c:
        c.execute(text('DELETE FROM rate_limits WHERE "window" < :w'), {"w": window - 2})
        return c.execute(
            text(
                'INSERT INTO rate_limits(client,"window",count) VALUES (:k,:w,1) ON CONFLICT(client,"window") DO UPDATE SET count=rate_limits.count+1 RETURNING count'
            ),
            {"k": client_key, "w": window},
        ).scalar_one()


def seed():
    with Session(engine) as s:
        serialize_write(s, SEED_WAIT)
        if all_records(s, "vehicle"):
            return
        models = [
            ("Chevrolet", "Bolt EV"),
            ("Ford", "Mustang Mach-E"),
            ("Hyundai", "Ioniq 5"),
            ("Chevrolet", "Bolt EUV"),
        ]
        scenarios = [
            "Stable history",
            "Cold start",
            "Conflicting reading",
            "Pack replacement",
            "Warranty verification",
            "Unknown in-service date",
            "Stale evidence",
            "Battery included in base",
        ]
        for i in range(24):
            make, model = models[i % 4]
            scenario = scenarios[i % 8]
            vid = str(i + 1)
            miles = 28450 + i * 1327
            v = {
                "id": vid,
                "stock": f"EV-{2401 + i}",
                "vin": f"DEMO000000{i + 1:07d}",
                "make": make,
                "model": model,
                "year": 2024 if i % 4 == 1 else 2023,  # only the Mach-E: GM sold no 2024 Bolt EUV
                "miles": miles,
                # A 2024 Mach-E cannot be on the road before its order book opened in November 2023.
                "in_service": None if i % 8 == 5 else "2024-01-15" if i % 4 == 1 else "2023-04-18",
                "pack": "replacement" if i % 8 == 3 else "original",
                "scenario": scenario,
                "base": 23800 + i * 325,
                "included": "yes" if i % 8 == 7 else "no",
                "revision": 1,
                "provenance": "Demo fixture",
            }
            put(s, "vehicle", vid, v)
            put(
                s,
                "visit",
                vid,
                {"id": vid, "vehicle": vid, "ro": f"RO-{8100 + i}", "state": "Inspection open"},
            )
            if i % 8 != 1:
                for j, days in enumerate([650, 430, 210, 25]):
                    if i % 8 == 6:
                        days += 440
                    value = 95 - j * 1.2 - i % 3
                    if i % 8 == 2 and j == 3:
                        value = 99
                    rid = f"{vid}-{j}"
                    at_miles = miles - (3 - j) * 6500 - 300
                    if i % 8 == 6:  # older readings: miles in step with the car's age on that day
                        at_miles = round(miles * (1 - days / (today() - date(2023, 4, 18)).days))
                    pack = "original" if i % 8 != 3 or j < 2 else "replacement"
                    if i % 8 == 3 and j >= 2:
                        value = 99 - (j - 2)
                    put(
                        s,
                        "reading",
                        rid,
                        {
                            "id": rid,
                            "vehicle": vid,
                            "pack": pack,
                            "date": str(today() - timedelta(days=days)),
                            "value": value,
                            "raw_value": value,
                            "miles": at_miles,
                            "original_odometer": at_miles,
                            "unit": "mi",
                            "source": "OEM diagnostic tool",
                            "basis": "usable capacity",
                            "measurement": "health",
                            "state": "confirmed",
                            "actor": "Demo technician",
                            "provenance": "Demo fixture",
                            "created_at": now(),
                        },
                    )
            if i % 8 == 3:
                put(
                    s,
                    "event",
                    vid,
                    {
                        "id": vid,
                        "vehicle": vid,
                        "date": str(today() - timedelta(days=230)),
                        "type": "Pack replacement",
                        "notes": "Synthetic installation record. Replacement warranty basis pending verification.",
                    },
                )
        s.commit()


def seed_warranty_examples():
    """Additive demo examples; existing vehicle IDs are never overwritten."""
    if os.getenv("DEMO_MODE", "true") != "true":
        return
    with Session(engine) as s:
        serialize_write(s, SEED_WAIT)
        for id, known in [("warranty-25", True), ("warranty-26", False)]:
            if get(s, "vehicle", id):
                continue
            v = {
                "id": id,
                "stock": "EV-2425" if known else "EV-2426",
                "vin": "DEMO00000000242" + ("5" if known else "6"),
                "make": "Ford",
                "model": "Mustang Mach-E",
                "year": 2023,
                "miles": 99500 if known else 38000,
                "pack": "original",
                "in_service": "2023-04-18" if known else None,
                "market": "US",
                "sale_state": "IL",
                "transfer_verified": known,
                "warranty_start_verified": known,
                "warranty_evidence": "Synthetic demo delivery record and ownership eligibility, reviewed for this example.",
                "scenario": "Warranty near mileage limit" if known else "Warranty inputs missing",
                "base": 25000,
                "included": "no",
                "revision": 1,
                "provenance": "Demo fixture",
            }
            put(s, "vehicle", id, v)
            put(
                s,
                "visit",
                id,
                {"id": id, "vehicle": id, "ro": "RO-DEMO-" + id, "state": "Inspection open"},
            )
            for j, days in enumerate([650, 430, 210, 25]):
                rid = id + "-" + str(j)
                miles = v["miles"] - (3 - j) * 6000 - 300
                put(
                    s,
                    "reading",
                    rid,
                    {
                        "id": rid,
                        "vehicle": id,
                        "pack": "original",
                        "date": str(today() - timedelta(days=days)),
                        "value": 95 - j,
                        "raw_value": 95 - j,
                        "miles": miles,
                        "original_odometer": miles,
                        "unit": "mi",
                        "source": "OEM diagnostic tool",
                        "basis": "usable capacity",
                        "measurement": "health",
                        "state": "confirmed",
                        "actor": "Demo technician",
                        "provenance": "Demo fixture",
                        "created_at": now(),
                    },
                )
        s.commit()


def seed_metadata():
    from .contracts import PackSegment, SourceRecord, DealerRecord

    with Session(engine) as s:
        serialize_write(s, SEED_WAIT)
        if not get(s, "dealer", "demo"):
            put(s, "dealer", "demo", DealerRecord(id="demo", name="Northline Motors").model_dump())
        # Read existing ids once: every cold start runs this, and per-record lookups
        # would cost one network round trip each on a hosted database.
        packs = {p["id"] for p in all_records(s, "pack")}
        sources = {r["id"] for r in all_records(s, "source")}
        readings = all_records(s, "reading")
        replacements = [e for e in all_records(s, "event") if e["type"] == "Pack replacement"]
        for v in all_records(s, "vehicle"):
            rs = [r for r in readings if r["vehicle"] == v["id"]]
            for pack in {r["pack"] for r in rs} | {v["pack"]}:
                key = v["id"] + ":" + pack
                if key in packs:
                    continue
                events = [e for e in replacements if e["vehicle"] == v["id"]]
                segment = PackSegment(
                    id=key,
                    vehicle=v["id"],
                    identifier=pack,
                    start_date=events[0]["date"]
                    if pack == "replacement" and events
                    else v.get("in_service")
                    if pack == "original"
                    else None,
                    preceding_segment="original" if pack == "replacement" else None,
                    replacement_evidence=events[0]["id"]
                    if pack == "replacement" and events
                    else None,
                    verification="demo fixture",
                )
                put(s, "pack", key, segment.model_dump())
            for r in rs:
                if r["id"] not in sources:
                    source = SourceRecord(
                        id=r["id"],
                        vehicle=v["id"],
                        title="Battery capacity reading",
                        provider=r["source"],
                        provenance="demo fixture"
                        if r["provenance"] == "Demo fixture"
                        else "dealer entered",
                        retrieved_at=r.get("created_at"),
                        attachment=r.get("attachment"),
                    )
                    put(s, "source", r["id"], source.model_dump())
        s.commit()


# Semifinal demo vehicles: older and harder packs, so every route, the measure-next queue,
# a borderline call and the second-life pipeline all show up. Readings are synthetic and
# dated relative to today(); each row is (days ago, health %, source).
DIAG, DASH, TEST = "OEM diagnostic tool", "OEM dashboard", "Independent test"
SEMIFINAL_EXAMPLES = [
    {
        "id": "sf-01", "year": 2019, "make": "Nissan", "model": "Leaf", "trim": "SV",
        "miles": 75200, "in_service": "2019-03-15", "base": 9800,
        "scenario": "Worn pack, second life",
        "readings": [(1060, 84.0, DIAG), (700, 80.0, DIAG), (330, 76.0, TEST), (20, 72.0, DIAG)],
    },
    {
        "id": "sf-02", "year": 2019, "make": "Nissan", "model": "Leaf", "trim": "S",
        "miles": 81900, "in_service": "2019-01-22", "base": 8900,
        "scenario": "Worn pack, second life",
        "readings": [(900, 81.0, DIAG), (520, 77.5, DIAG), (180, 74.0, DASH), (35, 72.5, TEST)],
    },
    {
        "id": "sf-03", "year": 2020, "make": "Nissan", "model": "Leaf", "trim": "SV Plus",
        "miles": 60400, "in_service": "2020-05-08", "base": 14600,
        "scenario": "Retail with disclosure",
        "readings": [(1000, 85.5, DIAG), (640, 84.0, DIAG), (300, 82.5, TEST), (15, 81.0, DIAG)],
    },
    {
        "id": "sf-04", "year": 2019, "make": "Chevrolet", "model": "Bolt EV", "trim": "LT",
        "miles": 55300, "in_service": "2019-06-10", "base": 13900,
        "scenario": "Older Bolt, healthy",
        "readings": [(800, 94.0, DIAG), (420, 93.0, DIAG), (40, 92.0, DIAG)],
    },
    {
        "id": "sf-05", "year": 2020, "make": "Nissan", "model": "Leaf", "trim": "SV",
        "miles": 48700, "in_service": "2020-02-14", "base": 11200,
        "scenario": "Thin evidence, measure first",
        "readings": [(420, 84.0, DASH)],
    },
    {
        "id": "sf-06", "year": 2020, "make": "Nissan", "model": "Leaf", "trim": "SL Plus",
        "miles": 52100, "in_service": "2020-09-01", "base": 15300,
        "scenario": "Thin evidence, measure first",
        "readings": [(380, 85.0, DASH)],
    },
    {
        "id": "sf-07", "year": 2021, "make": "Chevrolet", "model": "Bolt EV", "trim": "LT",
        "miles": 61800, "in_service": "2021-04-20", "base": 16900,
        "scenario": "Thin evidence, measure first",
        "readings": [(450, 86.0, DASH)],
    },
    {
        "id": "sf-08", "year": 2021, "make": "Chevrolet", "model": "Bolt EV", "trim": "Premier",
        "miles": 47600, "in_service": "2021-02-03", "base": 17800,
        "scenario": "Borderline",
        "readings": [(760, 82.5, DIAG), (510, 82.0, DIAG), (260, 81.5, DIAG), (30, 81.0, DIAG)],
    },
    {
        "id": "sf-09", "year": 2022, "make": "Kia", "model": "EV6", "trim": "GT-Line",
        "miles": 71400, "in_service": "2022-03-12", "base": 27400,
        "scenario": "Heavy DC fast charging",
        "readings": [(950, 95.0, DIAG), (620, 92.0, DIAG), (300, 89.0, TEST), (25, 86.0, DIAG)],
    },
    {
        "id": "sf-10", "year": 2021, "make": "Chevrolet", "model": "Bolt EV", "trim": "LT",
        "miles": 38900, "in_service": "2021-07-19", "base": 17200,
        "scenario": "Intake baseline only",
        "readings": [(12, 90.0, TEST)],
        "intake": True,
    },
    {
        "id": "sf-11", "year": 2021, "make": "Hyundai", "model": "Kona Electric", "trim": "SEL",
        "miles": 42300, "in_service": "2021-05-27", "base": 18100,
        "scenario": "Imported from Tekion, no reading",
        "readings": [],
        "tekion": True,
    },
    {
        "id": "sf-12", "year": 2019, "make": "Nissan", "model": "Leaf", "trim": "SL Plus",
        "miles": 88600, "in_service": "2019-05-30", "base": 11900,
        "scenario": "Worn pack, second life",
        "readings": [(980, 82.0, DIAG), (610, 78.5, DASH), (260, 75.5, DIAG), (10, 73.0, DIAG)],
    },
]
# Every vehicle a fresh demo database holds: seed(), seed_warranty_examples(), and these.
DEMO_VEHICLES = 24 + 2 + len(SEMIFINAL_EXAMPLES)


def _semifinal_reading(v, j, days, value, source, intake):
    rid = f"{v['id']}-{j}"
    miles = round(v["miles"] - days * v["miles"] / max(1, (today() - date.fromisoformat(v["in_service"])).days))
    return {
        "id": rid,
        "vehicle": v["id"],
        "pack": "original",
        "date": str(today() - timedelta(days=days)),
        "value": value,
        "raw_value": value,
        "miles": miles,
        "original_odometer": miles,
        "unit": "mi",
        "source": source,
        "basis": "usable capacity",
        "measurement": "health",
        "method": "Measured usable energy" if intake else "BMS capacity estimate",
        "reference_basis": "Original usable capacity",
        "state": "confirmed",
        "origin": "intake" if intake else "service",
        "actor": "Demo technician",
        "provenance": "Acquisition baseline test" if intake else "Demo fixture",
        "created_at": now(),
    }


def seed_semifinal_examples():
    """Additive demo examples (ids `sf-`); existing vehicle ids are never overwritten."""
    if os.getenv("DEMO_MODE", "true") != "true":
        return
    with Session(engine) as s:
        serialize_write(s, SEED_WAIT)
        for n, spec in enumerate(SEMIFINAL_EXAMPLES):
            id = spec["id"]
            if get(s, "vehicle", id):
                continue
            tekion = spec.get("tekion", False)
            intake = spec.get("intake", False)
            v = {
                "id": id,
                "stock": f"EV-25{n + 1:02d}",
                "vin": f"DEMO0000SF{n + 1:07d}",
                "make": spec["make"],
                "model": spec["model"],
                "trim": spec["trim"],
                "year": spec["year"],
                "miles": spec["miles"],
                "in_service": spec["in_service"],
                "pack": "original",
                "scenario": spec["scenario"],
                "base": spec["base"],
                "included": "unknown" if tekion else "no",
                "revision": 1,
                "provenance": "Tekion export" if tekion else "Demo fixture",
            }
            if tekion:
                v["base_source"] = "Tekion export"
            rs = [
                _semifinal_reading(v, j, days, value, source, intake)
                for j, (days, value, source) in enumerate(spec["readings"])
            ]
            if intake and rs:
                r = rs[-1]
                v["baseline"] = {
                    "reading_id": r["id"],
                    "date": r["date"],
                    "value": r["value"],
                    "source": r["source"],
                    "method": r["method"],
                    "reference_basis": r["reference_basis"],
                    "attachment": None,
                    "recorded_at": r["created_at"],
                }
            put(s, "vehicle", id, v)
            put(
                s,
                "visit",
                id,
                {"id": id, "vehicle": id, "ro": "RO-DEMO-" + id.upper(), "state": "Inspection open"},
            )
            if intake:
                visit = {
                    "id": "intake-" + id,
                    "vehicle": id,
                    "ro": "INTAKE-" + v["stock"],
                    "state": "Acquisition baseline recorded",
                    "kind": "intake",
                    "latest_reading": rs[-1]["id"],
                }
                put(s, "visit", visit["id"], visit)
            for r in rs:
                put(s, "reading", r["id"], r)
        s.commit()
