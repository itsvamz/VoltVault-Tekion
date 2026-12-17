"""Alembic and the app's start-up must build the same database, and an older database must
keep its rows when it is upgraded."""

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import NullPool

from apps.api.app.network import tables as network_tables
from apps.api.app.platform import schema
from apps.api.app.store import engine
from scripts.platform import manual_migrations

IGNORED = {"alembic_version"}


@pytest.fixture
def empty(tmp_path):
    """A fresh database of the kind the suite runs on."""
    if engine.dialect.name == "sqlite":
        yield create_engine(f"sqlite:///{tmp_path}/m.db", poolclass=NullPool)
        return
    name = "migration_test_" + uuid.uuid4().hex
    with engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    url = engine.url.update_query_dict({"options": "-csearch_path=" + name})
    yield create_engine(url, poolclass=NullPool)
    with engine.begin() as c:
        c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        c.execute(text(f'DROP SCHEMA IF EXISTS "{name}_core" CASCADE'))


def alembic(eng, fn, *args):
    config = Config(os.path.join(os.path.dirname(__file__), "../../../alembic.ini"))
    with eng.begin() as c:
        config.attributes["connection"] = c
        fn(config, *args)


def shape(eng):
    """Tables, columns, types, nullability, keys and indexes."""
    insp, out = inspect(eng), {}
    for t in set(insp.get_table_names()) - IGNORED:
        out[t] = (
            {c["name"]: (str(c["type"]), c["nullable"]) for c in insp.get_columns(t)},
            tuple(insp.get_pk_constraint(t)["constrained_columns"]),
            {i["name"]: tuple(i["column_names"]) for i in insp.get_indexes(t)},
        )
    return out


def test_alembic_builds_what_the_app_builds(empty):
    alembic(empty, command.upgrade, "head")
    made, live = shape(empty), shape(engine)
    assert set(schema.TABLES) | set(schema.SHARED) | {"records"} <= set(made)
    assert made == {t: live[t] for t in made}
    missing = {t for t in set(live) - set(made) if not t.startswith(("checkpoint", "writes"))}
    # Battery Network tables: PostgreSQL gets them only by hand, from 004_battery_network.sql.
    missing -= set(network_tables.TABLES)
    assert missing == set(), "a table the app creates has no migration"


def test_upgrade_keeps_rows_and_marks_old_tool_reports_as_bms(empty):
    alembic(empty, command.upgrade, "0001_baseline")
    with empty.begin() as c:
        for id, kind in (("r1", "diagnostic_test"), ("r2", "ro_note")):
            c.execute(text("INSERT INTO battery_readings (id, vin, kind, state, value, dealer_id, source, received_at) VALUES (:i, 'V', :k, 'confirmed', 90, 'd', 't', 't')"), {"i": id, "k": kind})
    alembic(empty, command.upgrade, "head")
    alembic(empty, command.upgrade, "head")  # running it again changes nothing
    with empty.connect() as c:
        rows = {r[0]: tuple(r[1:]) for r in c.execute(text("SELECT id, method, pack, value FROM battery_readings"))}
    assert rows == {"r1": ("bms_estimate", "unknown", 90), "r2": ("unknown", "unknown", 90)}
    alembic(empty, command.downgrade, "0001_baseline")
    with empty.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM battery_readings")).scalar() == 2
    assert "method" not in {c["name"] for c in inspect(empty).get_columns("battery_readings")}


def test_the_baseline_is_only_removed_from_an_empty_database(empty):
    alembic(empty, command.upgrade, "head")
    with empty.begin() as c:
        c.execute(text("INSERT INTO records (kind, id, dealer, payload) VALUES ('vehicle', '1', 'd', '{}')"))
    with pytest.raises(RuntimeError, match="holds data"):
        alembic(empty, command.downgrade, "base")
    with empty.begin() as c:
        c.execute(text("DELETE FROM records"))
    alembic(empty, command.downgrade, "base")
    assert set(inspect(empty).get_table_names()) <= IGNORED


def test_start_up_adds_the_columns_and_the_manual_step_marks_old_tool_reports(empty):
    """Start-up adds columns and leaves stored rows alone. The manual step then gives the same
    result as the migration."""
    alembic(empty, command.upgrade, "0001_baseline")
    with empty.begin() as c:
        c.execute(text("INSERT INTO battery_readings (id, vin, kind, state, dealer_id, source, received_at) VALUES ('r1', 'V', 'diagnostic_test', 'confirmed', 'd', 't', 't')"))
        schema._add_columns(c)
        schema._add_columns(c)  # a later start changes nothing
        assert c.execute(text("SELECT method FROM battery_readings")).scalar() == "unknown"
    assert manual_migrations.run("reading-methods", eng=empty) == "1 tool reports without a method"
    for left in (1, 0):
        assert manual_migrations.run("reading-methods", True, empty).startswith(str(left))
    with empty.connect() as c:
        assert c.execute(text("SELECT method FROM battery_readings")).scalar() == "bms_estimate"
    alembic(empty, command.upgrade, "head")
    assert shape(empty)["battery_readings"] == shape(engine)["battery_readings"]
