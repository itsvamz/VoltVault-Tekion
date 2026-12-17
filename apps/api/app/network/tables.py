"""The Battery Network tables, and who may touch them.

PostgreSQL: the app never creates them. `ready()` says whether migration 004 has been applied by
hand. SQLite (tests and the local demo): created here from the same file.

`reader(dealer)` acts as the dealer role, `writer(dealer)` as the ingest role. Both are bound to
one dealer by row-level security on PostgreSQL. The ingest role is the only one that can write the
ledger."""

from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import inspect, text

from ..platform import schema
from ..store import engine

MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "004_battery_network.sql"
TABLES = ("ingest_run", "quarantine_row", "car_score", "ledger_consent", "ledger_entry", "cohort_model_version")
INGEST_ROLE = "voltvault_ingest"


def _statements(dialect):
    portable, _, postgres = MIGRATION.read_text().partition("-- postgresql only")
    lines = portable.splitlines() + (postgres.splitlines() if dialect == "postgresql" else [])
    return [x for x in lines if x.strip() and not x.startswith("--")]  # one statement a line


def apply(connection):
    """Run the migration on this connection: tests, SQLite, and the local PostgreSQL script."""
    for statement in _statements(connection.dialect.name):
        connection.exec_driver_sql(statement.replace("%", "%%") if connection.dialect.name == "postgresql" else statement)


def grants(c, *roles):
    """Give the tables' rights out again, and let these roles act as the ingest role. For
    platform/roles.py, which first takes every right away. Nothing without migration 004."""
    if not set(TABLES) <= set(inspect(c).get_table_names()):
        return
    for statement in _statements("postgresql"):
        if statement.startswith("GRANT") or "GRANT USAGE" in statement:
            c.exec_driver_sql(statement.replace("%", "%%"))
    for role in roles:
        c.execute(text(f"GRANT {INGEST_ROLE} TO {role}"))


def ready():
    """True when the tables exist. Creates them on SQLite only."""
    with engine.begin() as c:
        if set(TABLES) <= set(inspect(c).get_table_names()):
            return True
        if c.dialect.name != "sqlite":
            return False
        apply(c)
    return True


@contextmanager
def _bound(dealer, role):
    with engine.begin() as c:
        if c.dialect.name == "postgresql":
            c.execute(text("SELECT set_config('app.dealer', :d, true)"), {"d": dealer})
            c.execute(text(f"SET LOCAL ROLE {role}"))
        yield c


def reader(dealer):
    return _bound(dealer, schema.ROLE)


@contextmanager
def writer(dealer):
    with _bound(dealer, INGEST_ROLE) as c:
        if c.dialect.name == "sqlite":
            c.exec_driver_sql("BEGIN IMMEDIATE")
        yield c


def rows(c, sql, **values):
    return [dict(r._mapping) for r in c.execute(text(sql), values)]


def purge(dealer):
    """Delete a dealer's rows here, except what it gave the ledger (see ledger.revoke)."""
    with writer(dealer) as c:
        for t in ("ingest_run", "quarantine_row", "car_score"):
            c.execute(text(f"DELETE FROM {t} WHERE dealer_id=:d"), {"d": dealer})
