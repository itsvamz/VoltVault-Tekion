"""Alembic for the training database only. It never reads DATABASE_URL (scripts/ml/db.py)."""

from alembic import context
from sqlalchemy import text

from scripts.ml import db

if context.is_offline_mode():
    raise SystemExit("Offline mode is not supported")


def run(connection):
    # The version table lives in the ml schema too, so the schema must exist first.
    connection.execute(text("CREATE SCHEMA IF NOT EXISTS ml"))
    connection.commit()
    context.configure(connection=connection, target_metadata=None, version_table_schema="ml")
    with context.begin_transaction():
        context.run_migrations()


given = context.config.attributes.get("connection")
if given is not None:
    run(given)
else:
    with db.engine().connect() as connection:
        run(connection)
