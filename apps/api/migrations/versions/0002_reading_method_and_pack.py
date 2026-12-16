"""Say how each battery reading was made and which pack it belongs to.

Existing tool reports become bms_estimate, because nothing on file says they were measured
tests. The app's start-up (platform/schema.migrate) adds the same columns, so a database that
already has them is left as it is.
"""

from alembic import op
from sqlalchemy import inspect, text

revision = "0002_reading_method_and_pack"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

COLUMNS = {
    ("battery_readings", "method"): "VARCHAR(20) NOT NULL DEFAULT 'unknown' CHECK (method IN ('independent_test', 'measured_capacity', 'bms_estimate', 'unknown'))",
    ("battery_readings", "pack"): "VARCHAR(12) NOT NULL DEFAULT 'unknown' CHECK (pack IN ('original', 'replacement', 'unknown'))",
    ("service_visits", "pack_replaced"): "INTEGER NOT NULL DEFAULT 0",
}


def upgrade():
    for (table, name), kind in COLUMNS.items():
        if name in {c["name"] for c in inspect(op.get_bind()).get_columns(table)}:
            continue
        op.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {kind}"))
        if name == "method":
            op.execute(text("UPDATE battery_readings SET method='bms_estimate' WHERE kind='diagnostic_test'"))


def downgrade():
    for table, name in reversed(COLUMNS):
        # SQLite does not undo a half-finished schema change, so a retry may find some done.
        if name not in {c["name"] for c in inspect(op.get_bind()).get_columns(table)}:
            continue
        op.execute(text(f"ALTER TABLE {table} DROP COLUMN {name}"))
