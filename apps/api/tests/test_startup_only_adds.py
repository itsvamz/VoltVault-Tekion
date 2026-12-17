"""Start-up may add tables, columns, indexes and policies. It never changes, moves or removes
what a database already holds: that is scripts/platform/manual_migrations.py, run by hand."""

import ast
import json
import re
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import NullPool

from apps.api.app import store
from apps.api.app.platform import schema
from scripts.platform import manual_migrations

APP = Path(store.__file__).parent
ADDS = re.compile(
    r"CREATE (TABLE|INDEX|UNIQUE INDEX) IF NOT EXISTS |CREATE (POLICY|SCHEMA) |ALTER TABLE \S+ (ADD COLUMN|ENABLE ROW LEVEL SECURITY)|"
    r"INSERT INTO schema_migrations ?\(version\) SELECT \d WHERE NOT EXISTS|GRANT |DO \$\$ BEGIN IF NOT EXISTS .* THEN CREATE ROLE|"
    r"SELECT |PRAGMA |BEGIN|SET LOCAL lock_timeout|SHOW ", re.S)
CHANGES = re.compile(r"\b(UPDATE [a-z_{]+ SET|DELETE FROM|DROP (TABLE|COLUMN|INDEX|POLICY|SCHEMA|CONSTRAINT)|TRUNCATE|ALTER COLUMN|RENAME (TO|COLUMN)|TYPE [A-Z]+ USING|INSERT INTO \w+ SELECT [a-z])", re.I)


def statements(eng, monkeypatch):
    """Everything both start-up migrations send to the database."""
    seen = []

    def note(conn, cursor, sql, *args):
        seen.append(" ".join(sql.split()))

    event.listen(eng, "before_cursor_execute", note)
    for module in (store, schema):
        monkeypatch.setattr(module, "engine", eng)
    try:
        store.migrate()
        schema.migrate()
    finally:
        event.remove(eng, "before_cursor_execute", note)
    return seen


@pytest.fixture
def empty(tmp_path):
    if store.engine.dialect.name == "sqlite":
        yield create_engine(f"sqlite:///{tmp_path}/s.db", poolclass=NullPool)
        return
    real, name = store.engine, "startup_test_" + tmp_path.name.replace("-", "_").lower()[-30:]
    with real.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    yield create_engine(real.url.update_query_dict({"options": "-csearch_path=" + name}), poolclass=NullPool)
    with real.begin() as c:
        c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))


def test_start_up_sends_only_statements_that_add(empty, monkeypatch):
    first = statements(empty, monkeypatch)
    # An older database, with rows and without the newer columns.
    with empty.begin() as c:
        c.execute(text("INSERT INTO battery_readings (id, vin, kind, state, dealer_id, source, received_at) VALUES ('r', 'V', 'diagnostic_test', 'confirmed', 'd', 't', 't')"))
        c.execute(text("INSERT INTO records (kind, id, dealer, payload) VALUES ('report', 'r', 'd', '{\"token\": \"t\"}')"))
        for table, columns in schema.ADDED.items():
            for column in columns:
                c.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
    again = statements(empty, monkeypatch)
    assert any("ADD COLUMN" in s for s in again)
    assert len(first) > 20
    assert [s for s in first + again if not ADDS.match(s)] == []
    assert [s for s in first + again if CHANGES.search(s)] == []


def test_no_start_up_migration_contains_a_change():
    """Reads the code too, so a branch the test above did not take is still caught."""
    for file, names in (("store.py", {"migrate"}), ("platform/schema.py", {"migrate", "_add_columns", "_setup_role"})):
        tree = ast.parse((APP / file).read_text())
        found = {f.name: f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name in names}
        assert set(found) == names
        for f in found.values():
            words = " ".join(n.value for n in ast.walk(f) if isinstance(n, ast.Constant) and isinstance(n.value, str))
            assert not CHANGES.search(words), (file, f.name)
    for sql in ("UPDATE a SET b=1", "DROP TABLE a", "ALTER TABLE a ALTER COLUMN b TYPE JSONB", "DELETE FROM a", "INSERT INTO b SELECT a FROM c"):
        assert CHANGES.search(sql)  # the test can fail


def test_the_app_never_runs_alembic_or_the_manual_steps():
    for path in APP.rglob("*.py"):
        code = path.read_text()
        assert not re.search(r"import.*\balembic\b|from alembic|import.*manual_migrations", code), path


def test_a_database_from_before_dealers_is_refused_until_the_manual_step(empty, monkeypatch):
    with empty.begin() as c:
        c.execute(text("CREATE TABLE records (kind VARCHAR(40) NOT NULL, id VARCHAR(100) NOT NULL, dealer VARCHAR(40) NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(kind,id))"))
        c.execute(text("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE public_tokens (token VARCHAR(100) PRIMARY KEY, dealer VARCHAR(40) NOT NULL, report_id VARCHAR(100) NOT NULL)"))
        c.execute(text("INSERT INTO records VALUES ('report', 'r1', 'a', :p)"), {"p": json.dumps({"token": "tok"})})
    with pytest.raises(RuntimeError, match="record-keys"):
        statements(empty, monkeypatch)
    assert "needs rebuilding; 1 report links missing" in manual_migrations.run("record-keys", eng=empty)
    manual_migrations.run("record-keys", True, empty)
    statements(empty, monkeypatch)
    with empty.connect() as c:
        assert c.execute(text("SELECT payload FROM records")).scalar() == '{"token": "tok"}'
        assert c.execute(text("SELECT dealer, report_id FROM public_tokens")).one() == ("a", "r1")
