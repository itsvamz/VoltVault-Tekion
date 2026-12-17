"""Tables of the Tekion data platform (TECH_PLAN "Tekion data platform").

raw_events                 every accepted webhook or pulled record, stored once per event id
vehicles ... data_consent  the clean tables (TECH_PLAN "Data contracts"); each row carries
                           dealer_id, source, received_at and raw_event_id
platform_*                 dealer switches and mode, the unmapped-record list, alerts,
                           shadow comparisons, deletion receipts and retraining marks

Isolation: every query names dealer_id. On PostgreSQL the dealer tables also have
row-level security keyed on `app.dealer`, which `scoped()` sets with SET LOCAL for the
transaction, and `scoped()` switches to the non-owner role `voltvault_dealer` so the
policies apply even when the app connects as the table owner or a superuser.
"""

import json
import logging
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import text

from .. import core_schema
from ..store import engine, serialize_write

log = logging.getLogger("voltvault.platform")

ROLE = "voltvault_dealer"
COMMON = "dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, received_at VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), modified_at VARCHAR(40), synthetic INTEGER NOT NULL DEFAULT 0"

# The allowed values are measurement.METHODS and measurement.PACKS.
METHOD = "VARCHAR(20) NOT NULL DEFAULT 'unknown' CHECK (method IN ('independent_test', 'measured_capacity', 'bms_estimate', 'unknown'))"
PACK = "VARCHAR(12) NOT NULL DEFAULT 'unknown' CHECK (pack IN ('original', 'replacement', 'unknown'))"
FLAG = "INTEGER NOT NULL DEFAULT 0"

TABLES = {
    "raw_events": "id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, source VARCHAR(40) NOT NULL, event_id VARCHAR(200) NOT NULL, type VARCHAR(60) NOT NULL, occurred_at VARCHAR(40), received_at VARCHAR(40) NOT NULL, payload TEXT NOT NULL, status VARCHAR(20) NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, claimed_by VARCHAR(64), claimed_at VARCHAR(40), processed_at VARCHAR(40), outcome TEXT, UNIQUE (dealer_id, source, event_id)",
    # Clean tables (data contracts).
    "vehicles": f"vin VARCHAR(17) NOT NULL, year INTEGER, make VARCHAR(60), model VARCHAR(80), trim VARCHAR(80), pack_kwh REAL, chemistry VARCHAR(40), in_service VARCHAR(10), odometer_km REAL, acv REAL, stock VARCHAR(40), fuel_type VARCHAR(30), status VARCHAR(30), {COMMON}, PRIMARY KEY (dealer_id, vin)",
    "odometer_events": f"id VARCHAR(120) NOT NULL, vin VARCHAR(17) NOT NULL, date VARCHAR(10) NOT NULL, km REAL NOT NULL, {COMMON}, PRIMARY KEY (dealer_id, id)",
    "battery_readings": f"id VARCHAR(160) NOT NULL, vin VARCHAR(17) NOT NULL, date VARCHAR(10), value REAL, unit VARCHAR(10), kind VARCHAR(30) NOT NULL, measurement VARCHAR(30), tool VARCHAR(80), confirmed_by VARCHAR(60), repair_order_id VARCHAR(60), state VARCHAR(30) NOT NULL, extractor VARCHAR(80), method {METHOD}, pack {PACK}, {COMMON}, PRIMARY KEY (dealer_id, id)",
    "service_visits": f"ro_id VARCHAR(60) NOT NULL, vin VARCHAR(17) NOT NULL, date VARCHAR(10), op_codes TEXT, battery_result REAL, odometer_km REAL, pack_replaced {FLAG}, {COMMON}, PRIMARY KEY (dealer_id, ro_id)",
    "deals": f"deal_id VARCHAR(80) NOT NULL, vin VARCHAR(17), date VARCHAR(10), deal_type VARCHAR(20), trade_vin VARCHAR(17), trade_acv REAL, trade_allowance REAL, recon_cost REAL, disposal_price REAL, sale_price REAL, year INTEGER, make VARCHAR(60), model VARCHAR(80), odometer_km REAL, battery_health REAL, trade_odometer_km REAL, trade_year INTEGER, trade_make VARCHAR(60), trade_model VARCHAR(80), trade_fuel_type VARCHAR(30), {COMMON}, PRIMARY KEY (dealer_id, deal_id)",
    "appraisals": f"appraisal_id VARCHAR(100) NOT NULL, vin VARCHAR(17) NOT NULL, model_versions TEXT, inputs TEXT, offer_low REAL, offer_high REAL, accepted REAL, approver VARCHAR(40), outcome TEXT, {COMMON}, PRIMARY KEY (dealer_id, appraisal_id)",
    "data_consent": f"scope VARCHAR(30) NOT NULL, signed_date VARCHAR(10) NOT NULL, revoked_at VARCHAR(40), {COMMON}, PRIMARY KEY (dealer_id, scope)",
    # Platform bookkeeping.
    "platform_errors": "id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, raw_event_id VARCHAR(64), event_type VARCHAR(60), record_ref VARCHAR(200), reason TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, resolved_at VARCHAR(40)",
    "platform_alerts": "id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, kind VARCHAR(40) NOT NULL, message TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, cleared_at VARCHAR(40), emailed INTEGER NOT NULL DEFAULT 0",
    "shadow_comparisons": "dealer_id VARCHAR(40) NOT NULL, vin VARCHAR(17) NOT NULL, computed_at VARCHAR(40) NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (dealer_id, vin)",
}
# Not dealer data: a dealer's switches (the receiver reads them before any scope exists),
# deletion receipts and retraining marks. Readable by the platform role, no RLS.
SHARED = {
    "platform_dealers": "dealer_id VARCHAR(40) PRIMARY KEY, name VARCHAR(120), mode VARCHAR(20) NOT NULL, enabled INTEGER NOT NULL, timezone VARCHAR(60) NOT NULL, cursors TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, disabled_at VARCHAR(40), last_event_at VARCHAR(40), last_processed_at VARCHAR(40), last_reconcile_at VARCHAR(40), last_delivery_at VARCHAR(40), last_archived_day VARCHAR(10), rejected_signatures INTEGER NOT NULL DEFAULT 0",
    "platform_deletions": "id VARCHAR(64) PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL, requested_by VARCHAR(40) NOT NULL, at VARCHAR(40) NOT NULL, counts TEXT NOT NULL",
    "retrain_marks": "id VARCHAR(64) PRIMARY KEY, model VARCHAR(20) NOT NULL, reason TEXT NOT NULL, dealer_id VARCHAR(40) NOT NULL, marked_at VARCHAR(40) NOT NULL, done_at VARCHAR(40)",
}
CLEAN = ("vehicles", "odometer_events", "battery_readings", "service_visits", "deals", "appraisals", "data_consent")
KEYS = {
    "vehicles": ("vin",),
    "odometer_events": ("id",),
    "battery_readings": ("id",),
    "service_visits": ("ro_id",),
    "deals": ("deal_id",),
    "appraisals": ("appraisal_id",),
    "data_consent": ("scope",),
}
INDEXES = [
    "CREATE INDEX IF NOT EXISTS raw_events_queue ON raw_events (dealer_id, status, received_at)",
    "CREATE INDEX IF NOT EXISTS platform_errors_dealer ON platform_errors (dealer_id, resolved_at)",
    "CREATE INDEX IF NOT EXISTS battery_readings_vin ON battery_readings (dealer_id, vin)",
    "CREATE INDEX IF NOT EXISTS deals_vin ON deals (dealer_id, vin)",
]

_rls = {"available": False}


# Columns added after a table first shipped; migrate() adds them to existing databases.
ADDED = {
    "deals": {"trade_odometer_km": "REAL", "trade_year": "INTEGER", "trade_make": "VARCHAR(60)", "trade_model": "VARCHAR(80)",  # Turn 8
              "trade_fuel_type": "VARCHAR(30)"},  # plan step 9
    "battery_readings": {"method": METHOD, "pack": PACK},
    "service_visits": {"pack_replaced": FLAG},
}


def _add_columns(c):
    """New columns only. Rows already stored keep the default: an old tool report says
    'unknown', which is never a label, until manual_migrations reading-methods is run."""
    from sqlalchemy import inspect

    insp = inspect(c)
    for table, cols in ADDED.items():
        if not insp.has_table(table):
            continue
        have = {col["name"] for col in insp.get_columns(table)}
        for name, kind in cols.items():
            if name not in have:
                c.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {kind}"))


def migrate():
    with engine.begin() as c:
        serialize_write(c, "60s")
        for name, columns in {**TABLES, **SHARED}.items():
            c.execute(text(f"CREATE TABLE IF NOT EXISTS {name} ({columns})"))
        _add_columns(c)
        for ddl in INDEXES:
            c.execute(text(ddl))
        if c.dialect.name == "postgresql":
            for name in TABLES:
                c.execute(text(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY"))
                exists = c.execute(
                    text("SELECT 1 FROM pg_policies WHERE schemaname = current_schema() AND tablename = :t AND policyname = 'dealer_isolation'"),
                    {"t": name},
                ).scalar()
                if not exists:
                    c.execute(
                        text(
                            f"CREATE POLICY dealer_isolation ON {name} "
                            "USING (dealer_id = current_setting('app.dealer', true)) "
                            "WITH CHECK (dealer_id = current_setting('app.dealer', true))"
                        )
                    )
    if engine.dialect.name == "postgresql":
        _setup_role()

def _setup_role():
    """Create the non-owner role the policies bind. Needs CREATEROLE; without it, the
    policies still exist but bind only connections that are not the table owner."""
    from . import roles

    with engine.connect() as c:
        if roles.in_place(c):
            _rls["available"] = _may_act_as_role(c)
            return
    try:
        with engine.begin() as c:
            c.execute(
                text(
                    f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') "
                    f"THEN CREATE ROLE {ROLE} NOLOGIN; END IF; END $$"
                )
            )
            c.execute(text(f"GRANT {ROLE} TO CURRENT_USER"))
            schema = c.execute(text("SELECT current_schema()")).scalar()
            c.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO {ROLE}'))
            c.execute(text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{schema}" TO {ROLE}'))
        _rls["available"] = True
    except Exception as e:  # noqa: BLE001 - any failure leaves RLS to non-owner connections
        log.warning("Row-level security role %s not available: %s", ROLE, type(e).__name__)
        _rls["available"] = False

def _may_act_as_role(c):
    return bool(c.execute(text("SELECT pg_has_role(current_user, oid, 'MEMBER') FROM pg_roles WHERE rolname=:r"), {"r": ROLE}).scalar())


def check():
    """Start without changing anything (STARTUP_MIGRATIONS=off): the tables must be there, and this
    user must be able to act as ROLE."""
    from ..agent import checkpoint
    from . import roles

    with engine.connect() as c:
        missing = roles.missing_startup_tables(c)
        if missing:
            raise RuntimeError(f"STARTUP_MIGRATIONS=off, but these tables are missing: {', '.join(missing)}")
        if c.dialect.name == "postgresql":
            _rls["available"] = _may_act_as_role(c)
            # Its tables are there too (the roles step checks), and this user may not make them.
            checkpoint._ready.add(checkpoint.postgres_conninfo(engine.url))


def rls_enforced():
    return engine.dialect.name == "postgresql" and _rls["available"]

def as_json(x):
    """A payload, whether its column is TEXT or JSONB (manual_migrations raw-events)."""
    return json.loads(x) if isinstance(x, str) else x


def as_iso(x):
    """A time as ISO text, whether its column is text or TIMESTAMPTZ."""
    return x.astimezone(timezone.utc).isoformat() if isinstance(x, datetime) else x


def scope(c, dealer):
    """Bind a transaction to one dealer: SET LOCAL app.dealer and, on PostgreSQL with the
    role available, SET LOCAL ROLE so the dealer_isolation policies apply."""
    if c.dialect.name == "postgresql":
        c.execute(text("SELECT set_config('app.dealer', :d, true)"), {"d": dealer})
        if _rls["available"]:
            c.execute(text(f"SET LOCAL ROLE {ROLE}"))

@contextmanager
def scoped(dealer, write=True):
    """A transaction for one dealer. Writes take that dealer's write lock first (as every
    aggregate write does), so platform writes never interleave with a request's."""
    with engine.begin() as c:
        if write:
            serialize_write(c, dealer=dealer)
        scope(c, dealer)
        yield c

def purge(dealer):
    """Delete a dealer's platform rows (demo reset). Deletion requests use
    governance.delete_dealer, which also writes a receipt and retraining marks."""
    with scoped(dealer) as c:
        for name in TABLES:
            c.execute(text(f"DELETE FROM {name} WHERE dealer_id=:d"), {"d": dealer})
        c.execute(text("DELETE FROM platform_dealers WHERE dealer_id=:d"), {"d": dealer})
        core_schema.mirror_deleted(c, dealer)
