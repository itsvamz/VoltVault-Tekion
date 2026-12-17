"""Schema `core`, part 1 (FULL_PLAN step 7): the main facts as real tables, beside `records`.

PostgreSQL only; SQLite keeps `records`. The app never creates these tables at start-up, so
they exist only where someone ran Alembic. Every table has a dealer, every foreign key
includes the dealer, and row-level security applies to the table owner too.

The schema is called `core`. When the app's own tables are not in `public` (each test run has
its own schema) it is `<that schema>_core`, so runs sharing a database stay apart.
"""

from alembic import op
from sqlalchemy import text

revision = "0003_core_schema"
down_revision = "0002_reading_method_and_pack"
branch_labels = None
depends_on = None

ROLE = "voltvault_dealer"
STAMPS = (
    "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
    "source TEXT, raw_event_id VARCHAR(64), synthetic BOOLEAN NOT NULL DEFAULT false, extra JSONB NOT NULL DEFAULT '{}'"
)
# record_id is the id the app uses in `records`; NULL when the row has no record of its own.
COMMON = (
    "id UUID PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL REFERENCES {core}.dealer (dealer_id) ON DELETE CASCADE, record_id TEXT, "
    + STAMPS
    + ", UNIQUE (dealer_id, id), UNIQUE (dealer_id, record_id)"
)
OF_VEHICLE = "FOREIGN KEY (dealer_id, vehicle_id) REFERENCES {core}.vehicle (dealer_id, id) ON DELETE CASCADE"

TABLES = {
    "dealer": f"id UUID PRIMARY KEY, dealer_id VARCHAR(40) NOT NULL UNIQUE, record_id TEXT, name TEXT, timezone TEXT, country CHAR(2), currency CHAR(3) NOT NULL DEFAULT 'USD', mode VARCHAR(20), enabled BOOLEAN NOT NULL DEFAULT true, {STAMPS}",
    "vehicle": f"{COMMON}, vin VARCHAR(17), stock TEXT, make TEXT, model TEXT, trim TEXT, year INTEGER, in_service DATE, power_kw DOUBLE PRECISION, market TEXT, revision INTEGER NOT NULL DEFAULT 1, UNIQUE (dealer_id, vin)",
    "vehicle_valuation": f"{COMMON}, seq BIGINT GENERATED ALWAYS AS IDENTITY, vehicle_id UUID NOT NULL, amount NUMERIC(12,2) NOT NULL, currency CHAR(3) NOT NULL, kind VARCHAR(30) NOT NULL, effective_at TIMESTAMPTZ NOT NULL, {OF_VEHICLE}",
    "battery_pack": f"{COMMON}, vehicle_id UUID NOT NULL, name TEXT NOT NULL, active BOOLEAN NOT NULL DEFAULT false, kwh DOUBLE PRECISION, chemistry TEXT, installed_on DATE, removed_on DATE, is_original BOOLEAN NOT NULL, evidence TEXT, UNIQUE (dealer_id, vehicle_id, id), UNIQUE (dealer_id, vehicle_id, name), {OF_VEHICLE}",
    "battery_reading": (
        f"{COMMON}, vehicle_id UUID NOT NULL, pack_id UUID NOT NULL, measured_at TIMESTAMPTZ NOT NULL, health DOUBLE PRECISION NOT NULL CHECK (health BETWEEN 0 AND 100), "
        "method VARCHAR(20) NOT NULL CHECK (method IN ('independent_test', 'measured_capacity', 'bms_estimate', 'unknown')), tool TEXT, odometer_km DOUBLE PRECISION, "
        f"state VARCHAR(20) NOT NULL, attachment TEXT, visit TEXT, superseded_by UUID, {OF_VEHICLE}, "
        "FOREIGN KEY (dealer_id, vehicle_id, pack_id) REFERENCES {core}.battery_pack (dealer_id, vehicle_id, id) ON DELETE CASCADE, "
        # A correction marks the old reading before it adds the new one, in one transaction.
        "FOREIGN KEY (dealer_id, superseded_by) REFERENCES {core}.battery_reading (dealer_id, id) DEFERRABLE INITIALLY DEFERRED"
    ),
    "odometer_event": f"{COMMON}, vehicle_id UUID NOT NULL, read_at TIMESTAMPTZ NOT NULL, km DOUBLE PRECISION NOT NULL CHECK (km >= 0), {OF_VEHICLE}",
    "prediction": f"{COMMON}, vehicle_id UUID NOT NULL, model VARCHAR(20) NOT NULL, model_version TEXT NOT NULL, dataset_version TEXT, inputs JSONB NOT NULL, estimate DOUBLE PRECISION, low DOUBLE PRECISION, high DOUBLE PRECISION, coverage DOUBLE PRECISION, predicted_at TIMESTAMPTZ NOT NULL, {OF_VEHICLE}",
    "prediction_outcome": f"{COMMON}, prediction_id UUID NOT NULL, actual DOUBLE PRECISION NOT NULL, method VARCHAR(30) NOT NULL, observed_at TIMESTAMPTZ NOT NULL, " + "FOREIGN KEY (dealer_id, prediction_id) REFERENCES {core}.prediction (dealer_id, id) ON DELETE CASCADE",
    "appraisal": f"{COMMON}, vehicle_id UUID NOT NULL, policy_version TEXT, currency CHAR(3) NOT NULL, base NUMERIC(12,2), offer_low NUMERIC(12,2), offer_high NUMERIC(12,2), accepted NUMERIC(12,2), reason TEXT, approver TEXT, decided_at TIMESTAMPTZ NOT NULL, snapshot JSONB NOT NULL, {OF_VEHICLE}",
    "appraisal_prediction": (
        f"{COMMON}, appraisal_id UUID NOT NULL, prediction_id UUID NOT NULL, UNIQUE (dealer_id, appraisal_id, prediction_id), "
        "FOREIGN KEY (dealer_id, appraisal_id) REFERENCES {core}.appraisal (dealer_id, id) ON DELETE CASCADE, "
        "FOREIGN KEY (dealer_id, prediction_id) REFERENCES {core}.prediction (dealer_id, id) ON DELETE CASCADE"
    ),
}
INDEXES = (
    "CREATE UNIQUE INDEX battery_pack_one_active ON {core}.battery_pack (dealer_id, vehicle_id) WHERE active",
    "CREATE INDEX vehicle_valuation_latest ON {core}.vehicle_valuation (dealer_id, vehicle_id, seq DESC)",
    "CREATE INDEX battery_reading_vehicle ON {core}.battery_reading (dealer_id, vehicle_id, measured_at)",
    "CREATE INDEX battery_reading_replacement ON {core}.battery_reading (dealer_id, superseded_by)",
    "CREATE INDEX odometer_event_vehicle ON {core}.odometer_event (dealer_id, vehicle_id, read_at)",
    "CREATE INDEX prediction_vehicle ON {core}.prediction (dealer_id, vehicle_id, predicted_at)",
    "CREATE INDEX prediction_outcome_prediction ON {core}.prediction_outcome (dealer_id, prediction_id)",
    "CREATE INDEX appraisal_vehicle ON {core}.appraisal (dealer_id, vehicle_id, decided_at)",
    "CREATE INDEX appraisal_prediction_prediction ON {core}.appraisal_prediction (dealer_id, prediction_id)",
)
# Rows are added, never changed. Deleting a dealer still works.
ADD_ONLY = ("vehicle_valuation", "prediction", "prediction_outcome", "appraisal", "appraisal_prediction")


def _core(c):
    current = c.execute(text("SELECT current_schema()")).scalar()
    return '"core"' if current == "public" else f'"{current}_core"'


def upgrade():
    c = op.get_bind()
    if c.dialect.name != "postgresql":
        return
    core = _core(c)

    def run(sql):
        # exec_driver_sql: the JSON default and the function body hold characters text() reads.
        c.exec_driver_sql(sql.replace("{core}", core))

    run("CREATE SCHEMA {core}")
    for name, columns in TABLES.items():
        run(f"CREATE TABLE {{core}}.{name} ({columns})")
    for ddl in INDEXES:
        run(ddl)
    run(
        "CREATE FUNCTION {core}.add_only() RETURNS trigger LANGUAGE plpgsql AS "
        "$$ BEGIN RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' is add-only'; END $$"
    )
    for name in ADD_ONLY:
        run(f"CREATE TRIGGER add_only BEFORE UPDATE ON {{core}}.{name} FOR EACH ROW EXECUTE FUNCTION {{core}}.add_only()")
    for name in TABLES:
        run(f"ALTER TABLE {{core}}.{name} ENABLE ROW LEVEL SECURITY")
        run(f"ALTER TABLE {{core}}.{name} FORCE ROW LEVEL SECURITY")
        run(
            f"CREATE POLICY dealer_isolation ON {{core}}.{name} USING (dealer_id = current_setting('app.dealer', true)) "
            "WITH CHECK (dealer_id = current_setting('app.dealer', true))"
        )
    # The role the policies bind even when the app connects as a superuser (platform/schema.py).
    run(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') "
        f"THEN CREATE ROLE {ROLE} NOLOGIN; END IF; END $$"
    )
    run(f"GRANT {ROLE} TO CURRENT_USER")
    # While bound to a dealer the double write also looks up the old tables. The app grants the
    # same at start-up, but the backfill can run before the app has.
    schema = c.execute(text("SELECT current_schema()")).scalar()
    run(f'GRANT USAGE ON SCHEMA "{schema}" TO {ROLE}')
    run(f"GRANT SELECT ON records, platform_dealers TO {ROLE}")
    run(f"GRANT USAGE ON SCHEMA {{core}} TO {ROLE}")
    run(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {{core}} TO {ROLE}")


def downgrade():
    """`records` stays the system of record in this step, so `core` can be rebuilt from it."""
    c = op.get_bind()
    if c.dialect.name == "postgresql":
        c.exec_driver_sql(f"DROP SCHEMA {_core(c)} CASCADE")
