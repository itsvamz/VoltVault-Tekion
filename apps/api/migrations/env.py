"""Alembic runs against the app's own engine (DATABASE_URL, or local SQLite).

    .venv/bin/alembic current
    .venv/bin/alembic upgrade head

The migrations are plain SQL with fixed text, so a later change to the app's code can never
change what an old migration does.
"""

from alembic import context

from apps.api.app.store import engine

if context.is_offline_mode():
    raise SystemExit("Offline mode is not supported: the migrations look at the database first")

given = context.config.attributes.get("connection")  # tests pass their own
if given is not None:
    context.configure(connection=given, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
