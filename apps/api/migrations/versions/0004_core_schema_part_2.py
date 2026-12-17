"""Schema `core`, part 2 (FULL_PLAN step 9): visits, deals, reports, photos, consent and logs.

Adds tables, columns, indexes and policies; nothing stored is changed. The app never runs this
at start-up. `core` is PostgreSQL only. The one change to an older table, a trade-in's fuel
type on `deals`, applies to SQLite too and is the same column start-up adds.

`public_tokens` is not here on purpose: a buyer's link is opened before the dealer is known, so
it stays outside row-level security.
"""

from alembic import op
from sqlalchemy import inspect, text

revision = "0004_core_schema_part_2"
down_revision = "0003_core_schema"
branch_labels = None
depends_on = None

ROLE = "voltvault_dealer"
COMMON = (
    "id UUID PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL REFERENCES {core}.dealer (dealer_id) ON DELETE CASCADE, record_id TEXT, "
    "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
    "source TEXT, raw_event_id VARCHAR(64), synthetic BOOLEAN NOT NULL DEFAULT false, extra JSONB NOT NULL DEFAULT '{}', "
    "UNIQUE (dealer_id, id), UNIQUE (dealer_id, record_id)"
)


def _vehicle(column, on_delete="CASCADE"):
    return f"FOREIGN KEY (dealer_id, {column}) REFERENCES {{core}}.vehicle (dealer_id, id) ON DELETE {on_delete}"


TABLES = {
    # vehicle_id is empty until the car is in the inventory: repair orders can arrive first.
    "service_visit": f"{COMMON}, vehicle_id UUID, vin VARCHAR(17), ro_number TEXT, opened_on DATE, closed_on DATE, op_codes JSONB, UNIQUE (dealer_id, ro_number), {_vehicle('vehicle_id', 'SET NULL (vehicle_id)')}",
    "deal": (
        f"{COMMON}, kind VARCHAR(20), vin VARCHAR(17), trade_vin VARCHAR(17), sold_vehicle_id UUID, traded_vehicle_id UUID, trade_fuel_type VARCHAR(30), currency CHAR(3) NOT NULL, "
        "acv NUMERIC(12,2), allowance NUMERIC(12,2), recon_cost NUMERIC(12,2), sale_price NUMERIC(12,2), closed_on DATE, "
        f"{_vehicle('sold_vehicle_id', 'SET NULL (sold_vehicle_id)')}, {_vehicle('traded_vehicle_id', 'SET NULL (traded_vehicle_id)')}"
    ),
    "report": (
        f"{COMMON}, vehicle_id UUID NOT NULL, token TEXT NOT NULL UNIQUE, snapshot JSONB NOT NULL, integrity TEXT NOT NULL, status VARCHAR(20) NOT NULL, expires_at DATE, "
        # A masked VIN shows six characters. Twelve in a row would be most of a real one.
        f"CHECK (coalesce(snapshot ->> 'vin', '') !~ '[A-HJ-NPR-Z0-9]{{12}}'), {_vehicle('vehicle_id')}"
    ),
    "attachment": f"{COMMON}, sha256 TEXT NOT NULL, object_key TEXT, mime TEXT, bytes BIGINT",
    "consent": f"{COMMON}, scope VARCHAR(30) NOT NULL, signed_on DATE, revoked_at TIMESTAMPTZ, UNIQUE (dealer_id, scope)",
    "audit_log": f"{COMMON}, entity TEXT, action TEXT, actor TEXT, at TIMESTAMPTZ",
    "access_log": f"{COMMON}, path TEXT, resource TEXT, entity TEXT, role TEXT, action TEXT, at TIMESTAMPTZ",
}
INDEXES = (
    "CREATE INDEX service_visit_vehicle ON {core}.service_visit (dealer_id, vehicle_id)",
    "CREATE INDEX service_visit_vin ON {core}.service_visit (dealer_id, vin)",
    "CREATE INDEX deal_vin ON {core}.deal (dealer_id, vin)",
    "CREATE INDEX deal_trade_vin ON {core}.deal (dealer_id, trade_vin)",
    "CREATE INDEX deal_sold_vehicle ON {core}.deal (dealer_id, sold_vehicle_id)",
    "CREATE INDEX deal_traded_vehicle ON {core}.deal (dealer_id, traded_vehicle_id)",
    "CREATE INDEX report_vehicle ON {core}.report (dealer_id, vehicle_id)",
    "CREATE INDEX audit_log_entity ON {core}.audit_log (dealer_id, entity, at)",
    "CREATE INDEX access_log_at ON {core}.access_log (dealer_id, at)",
    "CREATE INDEX battery_reading_visit ON {core}.battery_reading (dealer_id, visit_id)",
    "CREATE INDEX battery_reading_attachment ON {core}.battery_reading (dealer_id, attachment_id)",
)
ADD_ONLY = ("audit_log", "access_log")


def _core(c):
    current = c.execute(text("SELECT current_schema()")).scalar()
    return '"core"' if current == "public" else f'"{current}_core"'


def _has_fuel(c):
    return "trade_fuel_type" in {col["name"] for col in inspect(c).get_columns("deals")}


def upgrade():
    c = op.get_bind()
    if not _has_fuel(c):
        op.execute(text("ALTER TABLE deals ADD COLUMN trade_fuel_type VARCHAR(30)"))
    if c.dialect.name != "postgresql":
        return
    core = _core(c)

    def run(sql):
        c.exec_driver_sql(sql.replace("{core}", core))

    for name, columns in TABLES.items():
        run(f"CREATE TABLE {{core}}.{name} ({columns})")
    for column, table in (("visit_id", "service_visit"), ("attachment_id", "attachment")):
        run(f"ALTER TABLE {{core}}.battery_reading ADD COLUMN {column} UUID")
        run(f"ALTER TABLE {{core}}.battery_reading ADD FOREIGN KEY (dealer_id, {column}) REFERENCES {{core}}.{table} (dealer_id, id) ON DELETE SET NULL ({column})")
    for ddl in INDEXES:
        run(ddl)
    for name in ADD_ONLY:
        run(f"CREATE TRIGGER add_only BEFORE UPDATE ON {{core}}.{name} FOR EACH ROW EXECUTE FUNCTION {{core}}.add_only()")
    run(
        "CREATE FUNCTION {core}.keep_report() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF (NEW.snapshot, NEW.integrity, NEW.token, NEW.vehicle_id) IS DISTINCT FROM (OLD.snapshot, OLD.integrity, OLD.token, OLD.vehicle_id) "
        "THEN RAISE EXCEPTION USING MESSAGE = 'a report snapshot never changes'; END IF; RETURN NEW; END $$"
    )
    run("CREATE TRIGGER keep_report BEFORE UPDATE ON {core}.report FOR EACH ROW EXECUTE FUNCTION {core}.keep_report()")
    for name in TABLES:
        run(f"ALTER TABLE {{core}}.{name} ENABLE ROW LEVEL SECURITY")
        run(f"ALTER TABLE {{core}}.{name} FORCE ROW LEVEL SECURITY")
        run(
            f"CREATE POLICY dealer_isolation ON {{core}}.{name} USING (dealer_id = current_setting('app.dealer', true)) "
            "WITH CHECK (dealer_id = current_setting('app.dealer', true))"
        )
    run(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {{core}} TO {ROLE}")


def downgrade():
    """The old copies are still there, so these tables can be filled again from them."""
    c = op.get_bind()
    if c.dialect.name == "postgresql":
        core = _core(c)
        c.exec_driver_sql(f"ALTER TABLE {core}.battery_reading DROP COLUMN visit_id, DROP COLUMN attachment_id")
        for name in reversed(TABLES):
            c.exec_driver_sql(f"DROP TABLE {core}.{name}")
        c.exec_driver_sql(f"DROP FUNCTION {core}.keep_report()")
    if _has_fuel(c):
        op.execute(text("ALTER TABLE deals DROP COLUMN trade_fuel_type"))
