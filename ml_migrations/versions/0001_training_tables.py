"""Training tables: sources, original files, rows, rejects, dataset versions and models."""

from alembic import op

revision = "0001_training_tables"
down_revision = None
branch_labels = None
depends_on = None

# Fixed text on purpose: a later change to the app's code must not change this migration.
LABELS = "('independent_test', 'measured_capacity')"
ROW = """
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source TEXT NOT NULL REFERENCES ml.source(id),
    raw_object UUID REFERENCES ml.raw_object(id),
    source_ref TEXT NOT NULL,
    source_row INTEGER NOT NULL,
    row_sha CHAR(64) NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    car_key TEXT NOT NULL,
    country CHAR(2),
    synthetic BOOLEAN NOT NULL,
    extra JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, source_ref, row_sha)
"""

UP = [
    """CREATE TABLE ml.source (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, licence TEXT NOT NULL,
        allowed_use TEXT NOT NULL CHECK (allowed_use IN ('train', 'agreement')),
        attribution TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE ml.raw_object (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(), source TEXT NOT NULL REFERENCES ml.source(id),
        name TEXT NOT NULL, object_key TEXT NOT NULL UNIQUE, sha256 CHAR(64) NOT NULL,
        bytes BIGINT NOT NULL, url TEXT NOT NULL, licence TEXT NOT NULL,
        fetched_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    f"""CREATE TABLE ml.health_test ({ROW},
        test_date DATE NOT NULL, age_years DOUBLE PRECISION CHECK (age_years >= 0),
        odometer_km DOUBLE PRECISION CHECK (odometer_km >= 0), make TEXT, model TEXT,
        powertrain TEXT NOT NULL CHECK (powertrain IN ('BEV', 'PHEV')),
        pack_kwh DOUBLE PRECISION, pack_band TEXT, registration_year INTEGER,
        measured_health DOUBLE PRECISION NOT NULL CHECK (measured_health > 0 AND measured_health <= 130),
        measured_method TEXT NOT NULL CHECK (measured_method IN {LABELS}),
        health_basis TEXT NOT NULL CHECK (health_basis IN ('rated_capacity', 'best_tested_pack')),
        bms_health DOUBLE PRECISION CHECK (bms_health > 0 AND bms_health <= 130))""",
    f"""CREATE TABLE ml.price_example ({ROW},
        observed_on DATE NOT NULL, price NUMERIC(12,2) NOT NULL CHECK (price > 0), currency CHAR(3) NOT NULL,
        price_type TEXT NOT NULL CHECK (price_type IN ('asking', 'trade_in', 'wholesale', 'retail')),
        make TEXT NOT NULL, model TEXT NOT NULL, year INTEGER NOT NULL,
        odometer_km DOUBLE PRECISION CHECK (odometer_km >= 0), power_kw DOUBLE PRECISION,
        range_km DOUBLE PRECISION, pack_kwh DOUBLE PRECISION,
        health DOUBLE PRECISION CHECK (health > 0 AND health <= 130),
        health_method TEXT CHECK (health_method IN ('independent_test', 'measured_capacity', 'bms_estimate', 'unknown', 'model_estimate')))""",
    """CREATE TABLE ml.reject (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, source TEXT NOT NULL REFERENCES ml.source(id),
        table_name TEXT NOT NULL, source_ref TEXT NOT NULL, reason TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE ml.dataset_version (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, checksum CHAR(64) NOT NULL,
        filters JSONB NOT NULL, row_counts JSONB NOT NULL, originals JSONB NOT NULL, consent JSONB NOT NULL,
        status TEXT NOT NULL DEFAULT 'ready' CHECK (status IN ('ready', 'withdrawn')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE (name, checksum))""",
    """CREATE TABLE ml.dataset_member (
        dataset_version TEXT NOT NULL REFERENCES ml.dataset_version(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        health_test BIGINT REFERENCES ml.health_test(id) ON DELETE CASCADE,
        price_example BIGINT REFERENCES ml.price_example(id) ON DELETE CASCADE,
        split TEXT NOT NULL CHECK (split IN ('train', 'calibration', 'test')),
        PRIMARY KEY (dataset_version, position),
        CHECK (num_nonnulls(health_test, price_example) = 1))""",
    "CREATE INDEX dataset_member_health ON ml.dataset_member (health_test)",
    "CREATE INDEX dataset_member_price ON ml.dataset_member (price_example)",
    "CREATE INDEX health_test_car ON ml.health_test (car_key)",
    "CREATE INDEX price_example_car ON ml.price_example (car_key)",
    """CREATE TABLE ml.model_version (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, model TEXT NOT NULL, version TEXT NOT NULL,
        dataset_version TEXT NOT NULL REFERENCES ml.dataset_version(id), mlflow_run TEXT,
        metrics JSONB NOT NULL, status TEXT NOT NULL CHECK (status IN ('candidate', 'in_use', 'retired', 'rejected')),
        approved_by TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (model, version, dataset_version))""",
    # A training row is never edited: a changed value is a new row. Only `active` may move.
    """CREATE FUNCTION ml.keep_row() RETURNS trigger LANGUAGE plpgsql AS $$
       BEGIN
         IF to_jsonb(NEW) - 'active' IS DISTINCT FROM to_jsonb(OLD) - 'active' THEN
           RAISE EXCEPTION 'ml.% rows are never edited; load a new row', TG_TABLE_NAME;
         END IF;
         RETURN NEW;
       END $$""",
    "CREATE TRIGGER keep_row BEFORE UPDATE ON ml.health_test FOR EACH ROW EXECUTE FUNCTION ml.keep_row()",
    "CREATE TRIGGER keep_row BEFORE UPDATE ON ml.price_example FOR EACH ROW EXECUTE FUNCTION ml.keep_row()",
    "CREATE TRIGGER keep_row BEFORE UPDATE ON ml.dataset_member FOR EACH ROW EXECUTE FUNCTION ml.keep_row()",
    # Deleting a row (a dealer withdrew consent) makes every version that used it unusable.
    """CREATE FUNCTION ml.withdraw_version() RETURNS trigger LANGUAGE plpgsql AS $$
       BEGIN
         UPDATE ml.dataset_version SET status = 'withdrawn' WHERE id = OLD.dataset_version;
         RETURN OLD;
       END $$""",
    "CREATE TRIGGER withdraw_version AFTER DELETE ON ml.dataset_member FOR EACH ROW EXECUTE FUNCTION ml.withdraw_version()",
]
TABLES = ("model_version", "dataset_member", "dataset_version", "reject", "price_example", "health_test", "raw_object", "source")


def upgrade():
    for statement in UP:
        op.execute(statement)


def downgrade():
    for table in TABLES:
        op.execute(f"DROP TABLE ml.{table}")
    op.execute("DROP FUNCTION ml.keep_row()")
    op.execute("DROP FUNCTION ml.withdraw_version()")
