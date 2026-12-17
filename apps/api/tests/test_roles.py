"""Separate database users (FULL_PLAN step 12): what each can do, and what it is refused.
Real logins with real passwords in a throwaway schema. PostgreSQL only; all data is synthetic."""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from apps.api.app.platform import roles
from apps.api.app.store import engine

ROOT = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="needs PostgreSQL")
GROUP = {"app": roles.APP, "worker": roles.WORKER, "training": roles.TRAINING, "migrations": roles.OWNER}

FILL = """
import sys
from apps.api.app import main
from apps.api.app.agent import checkpoint
from apps.api.app.platform import dealers, governance
from fastapi.testclient import TestClient
from scripts.scale.dbt_parity import load_sandbox
with checkpoint.saver(): pass
load_sandbox(("demo", "other"))
governance.grant("demo", "pooled_training", "2026-12-01")
c = TestClient(main.app); c.post("/api/session", json={"role": "manager"})
assert c.post("/api/integrations/apc/process").status_code == 200
from scripts.platform import core_backfill, manual_migrations
from apps.api.app.network import tables
from apps.api.app.store import engine
with engine.begin() as c: tables.apply(c)
assert core_backfill.run()["demo"]["differences"] == []
print(manual_migrations.run("roles", True))
print(manual_migrations.run("roles", True))
"""


def run(code, env, *args):
    out = subprocess.run([sys.executable, "-c", code, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, "\n".join(x for x in (out.stdout + out.stderr).splitlines() if not x.startswith("{"))[-3000:]
    return out.stdout


@pytest.fixture(scope="module")
def place():
    """A database schema after the roles step, and a login for each group."""
    name, tag = "roles_test_" + uuid.uuid4().hex[:10], uuid.uuid4().hex[:8]
    with engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    url = engine.url.update_query_dict({"options": "-csearch_path=" + name})
    env = dict(os.environ, DATABASE_URL=url.render_as_string(hide_password=False), CORE_WRITES="on", LEARNING_LOOP="off", DEMO_MODE="true", DATA_MODE="fixture", ASSESSMENT_DATE="2026-11-16")
    env.pop("CORE_READS", None)
    users = {k: (f"vv_test_{k}_{tag}", uuid.uuid4().hex) for k in GROUP}
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True)
        run(FILL, env)
        with engine.begin() as c:
            for k, (user, password) in users.items():
                c.execute(text(f"CREATE ROLE {user} LOGIN PASSWORD '{password}' IN ROLE {GROUP[k]}"))
        yield {"name": name, "env": env, "urls": {k: url.set(username=u, password=p) for k, (u, p) in users.items()}, "owner": url}
    finally:
        with engine.begin() as c:
            for part in ("", "_core", "_training"):
                c.execute(text(f'DROP SCHEMA IF EXISTS "{name}{part}" CASCADE'))
            for user, _ in users.values():
                c.execute(text(f"DROP ROLE IF EXISTS {user}"))


def ask(place, who, sql):
    eng = create_engine(place["urls"][who])
    try:
        with eng.begin() as c:
            r = c.execute(text(sql.replace("{core}", f'"{place["name"]}_core"').replace("{training}", f'"{place["name"]}_training"')))
            return r.fetchall() if r.returns_rows else r.rowcount
    finally:
        eng.dispose()


REFUSED = {
    "app": ["CREATE TABLE x (i int)", "ALTER TABLE records ADD COLUMN x int", "DROP TABLE agent_runs", "TRUNCATE records", "DELETE FROM platform_deletions", "UPDATE platform_deletions SET counts='{}'",
            "DELETE FROM retrain_marks", "SELECT * FROM {training}.vehicles", "CREATE ROLE someone", "SET ROLE voltvault_migrations", "ALTER TABLE {core}.vehicle DISABLE ROW LEVEL SECURITY"],
    "worker": ["CREATE TABLE x (i int)", "DROP TABLE raw_events", "SELECT * FROM public_tokens", "SELECT * FROM rate_limits", "SELECT * FROM agent_runs", "SELECT * FROM checkpoints", "SELECT * FROM platform_deletions",
               "SELECT * FROM {training}.vehicles", "SET ROLE voltvault_migrations", "SET ROLE voltvault_app"],
    "training": ["SELECT * FROM records", "SELECT * FROM raw_events", "SELECT * FROM vehicles", "SELECT * FROM data_consent", "SELECT * FROM public_tokens", "SELECT * FROM {core}.vehicle", "INSERT INTO {training}.deals (deal_id) VALUES ('x')",
                 "DELETE FROM {training}.vehicles", "CREATE TABLE x (i int)", "SET ROLE voltvault_dealer"],
    "migrations": ["CREATE ROLE someone", "SET ROLE voltvault_training", "CREATE DATABASE x"],
}


@pytest.mark.parametrize("who, sql", [(who, sql) for who, all_ in REFUSED.items() for sql in all_])
def test_each_user_is_refused_what_is_not_its_work(place, who, sql):
    with pytest.raises(DBAPIError, match="permission denied|must be owner|cannot run inside a transaction" if sql != "CREATE DATABASE x" else "permission denied|transaction block"):
        ask(place, who, sql)


def test_without_a_dealer_the_app_sees_no_dealer_rows(place):
    for sql in ("SELECT * FROM raw_events", "SELECT * FROM vehicles", "SELECT * FROM {core}.vehicle", "SELECT * FROM {core}.report"):
        assert ask(place, "app", sql) == ask(place, "worker", sql) == []
    assert ask(place, "migrations", "SELECT * FROM {core}.vehicle") == []
    assert len(ask(place, "app", "SELECT * FROM records")) > 100


def test_migrations_can_change_tables(place):
    ask(place, "migrations", "ALTER TABLE records ADD COLUMN trial int")
    ask(place, "migrations", "ALTER TABLE records DROP COLUMN trial")
    ask(place, "migrations", "ALTER TABLE {core}.deal ADD COLUMN trial int")
    ask(place, "migrations", "ALTER TABLE {core}.deal DROP COLUMN trial")


def test_training_reads_consented_dealers_and_nothing_else(place):
    assert {r[0] for r in ask(place, "training", "SELECT DISTINCT dealer_id FROM {training}.vehicles")} == {"demo"}
    kinds = ask(place, "training", "SELECT DISTINCT dealer_id, kind FROM {training}.staff_records")
    assert {tuple(k) for k in kinds} == {("demo", "vehicle"), ("demo", "reading")}
    fields = {r[0] for r in ask(place, "training", "SELECT DISTINCT jsonb_object_keys(payload) FROM {training}.staff_records")}
    assert fields <= set(roles.STAFF_FIELDS["vehicle"]) | set(roles.STAFF_FIELDS["reading"])
    assert not {"base", "note", "notes", "attachment", "customer"} & fields


ROWS = """
import json, os
from apps.api.app.platform import governance
tables = ("vehicles", "odometer_events", "battery_readings", "service_visits", "deals", "appraisals")
print("ROWS " + json.dumps({t: sorted(json.dumps(r, sort_keys=True, default=str) for r in governance.training_rows(t)) for t in tables}))
try: governance.training_rows("deals", "own_use", "demo"); print("own use: read")
except ValueError: print("own use: refused")
"""


def test_the_training_user_gets_the_same_rows_as_the_app(place):
    """With and without the tests that staff entered."""
    for learning in ("off", "on"):
        old = run(ROWS, dict(place["env"], LEARNING_LOOP=learning))
        env = dict(place["env"], LEARNING_LOOP=learning, TRAINING_VIEWS="on", DATABASE_URL=place["urls"]["training"].render_as_string(hide_password=False))
        new = run(ROWS, env)
        assert new.splitlines()[0] == old.splitlines()[0]
        rows = json.loads(new.splitlines()[0][5:])
        assert rows["deals"] and rows["battery_readings"] and "own use: refused" in new
        if learning == "on":
            assert any("voltvault_app" in r for r in rows["vehicles"])


USE = """
import json, time
from fastapi.testclient import TestClient
from apps.api.app import main
from apps.api.app.platform import schema
assert schema.rls_enforced()
c = TestClient(main.app); assert c.post("/api/session", json={"role": "manager"}).status_code == 200
def ok(r): assert r.status_code == 200, (r.request.url.path, r.text[:300]); return r.json()
for p in ("/api/vehicles", "/api/vehicles/sf-05", "/api/circularity", "/api/reports", "/api/integrations/apc/status", "/api/integrations/apc/shadow-report", "/api/agent-appraisals", "/api/tasks", "/api/health"): ok(c.get(p))
run = ok(c.post("/api/vehicles/sf-01/agent-appraisals")); assert run["status"] == "awaiting_approval"
ok(c.post(f"/api/agent-appraisals/{run['id']}/decision", json={"action": "accept", "reason": ""}))
r = ok(c.post("/api/vehicles/sf-05/reports")); ok(c.post(f"/api/reports/{r['id']}/publish")); ok(c.get("/api/public/reports/" + r["token"]))
ok(c.post("/api/integrations/apc/process"))
print("fine")
"""


def test_the_website_works_as_its_own_user(place):
    env = dict(place["env"], STARTUP_MIGRATIONS="off", CORE_READS="all", LEARNING_LOOP="on", DATABASE_URL=place["urls"]["app"].render_as_string(hide_password=False))
    assert "fine" in run(USE, env)


LEDGER = """
from apps.api.app.network import forget, ledger, tables
assert ledger.grant("demo", "test") == 0
with tables.writer("demo") as c: assert ledger.add(c, "demo", [("SYN00000000000777", "2025-01-01", 93, "scan_tool", 1)]) == 1
with tables.reader("demo") as c: assert len(tables.rows(c, "SELECT * FROM ledger_entry")) == 1
with tables.reader("other") as c: assert tables.rows(c, "SELECT * FROM ledger_entry") == []
assert forget.rows("demo")["ledger_entry"] == 1
print("fine")
"""


@pytest.mark.parametrize("who", ["app", "migrations"])
def test_the_battery_network_works_after_the_roles_step(place, who):
    env = dict(place["env"], STARTUP_MIGRATIONS="off", LEDGER_SALT="test-salt-test-salt", DATABASE_URL=place["urls"][who].render_as_string(hide_password=False))
    assert "fine" in run(LEDGER, env)
    assert ask(place, "worker", "SELECT * FROM ledger_entry") == []  # no dealer named, no rows
    with pytest.raises(DBAPIError, match="permission denied"):
        ask(place, "worker", "DELETE FROM ledger_entry")


def test_the_worker_works_as_its_own_user(place, tmp_path):
    env = dict(place["env"], STARTUP_MIGRATIONS="off", DEMO_MODE="false", OBJECT_STORE_URL=str(tmp_path), DATABASE_URL=place["urls"]["worker"].render_as_string(hide_password=False))
    out = run("from scripts.platform import worker; assert worker.main(['--once']) == 0", env)
    assert '"events"' in out


def test_the_migrations_user_can_start_the_app_and_delete_a_dealer(place, tmp_path):
    """A normal start by the owner does not hand rights back to the others either."""
    for who in ("owner", "migrations"):
        url = place["owner"] if who == "owner" else place["urls"][who]
        run("import apps.api.app.main", dict(place["env"], DATABASE_URL=url.render_as_string(hide_password=False)))
        with pytest.raises(DBAPIError, match="permission denied"):
            ask(place, "worker", "SELECT * FROM public_tokens")
    env = dict(place["env"], OBJECT_STORE_URL=str(tmp_path), DATABASE_URL=place["urls"]["migrations"].render_as_string(hide_password=False))
    env.pop("ICEBERG_CATALOG_URI", None)
    job = [sys.executable, "-m", "scripts.platform.delete_dealer", "--dealer", "other", "--no-lakehouse"]
    plan = subprocess.run(job, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert "Nothing was deleted" in plan.stdout, plan.stderr[-2000:]
    done = subprocess.run([*job, "--by", "test", "--yes"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    counts = json.loads(done.stdout[done.stdout.index("{\n"):])["counts"]
    assert counts["core.vehicle"] > 0 and counts["raw_events"] > 0
    assert json.loads(plan.stdout[plan.stdout.index("{\n"):plan.stdout.rindex("}") + 1])["core.vehicle"] == counts["core.vehicle"]
    assert ask(place, "app", "SELECT COUNT(*) FROM platform_deletions WHERE dealer_id='other'")[0][0] == 1


def test_start_up_without_migrations_says_what_is_missing():
    name = "roles_empty_" + uuid.uuid4().hex[:8]
    with engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    try:
        env = dict(os.environ, STARTUP_MIGRATIONS="off", DATABASE_URL=engine.url.update_query_dict({"options": "-csearch_path=" + name}).render_as_string(hide_password=False))
        out = subprocess.run([sys.executable, "-c", "import apps.api.app.main"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        assert out.returncode != 0 and "these tables are missing" in out.stderr
    finally:
        with engine.begin() as c:
            c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))


def test_undo_gives_everything_back(place):
    """Last: it changes the shared schema."""
    out = run("from scripts.platform import manual_migrations as m\nprint(m.run('roles-undo', True))\nimport apps.api.app.main", place["env"])
    assert "without rights here" in out
    for who in ("app", "worker", "training", "migrations"):
        with pytest.raises(DBAPIError, match="permission denied|does not exist"):
            ask(place, who, "SELECT * FROM public_tokens")
