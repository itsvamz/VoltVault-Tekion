"""The app on a database that never got migration 004, as production is when the code is merged first.

Runs in its own process on its own new database: on PostgreSQL when TEST_DATABASE_URL or the test
engine is PostgreSQL, and on SQLite otherwise."""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from apps.api.app.store import engine

ROOT = Path(__file__).resolve().parents[3]
FLAGS = ("FEATURE_BULK_CONNECTOR", "FEATURE_BATTERY_LEDGER", "FEATURE_COHORT_MODEL")

APP = """
import os
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from apps.api.app.main import app
from apps.api.app.network.tables import TABLES
from apps.api.app.store import engine

def tables():
    return set(TABLES) & set(inspect(engine).get_table_names())

on = bool(os.getenv("FEATURE_BATTERY_LEDGER"))
c = TestClient(app)
def get(path, want=200):
    r = c.get(path)
    assert r.status_code == want, (path, r.status_code, r.text[:200])
    return r.json()
def post(path, body, want=200, **kw):
    r = c.post(path, json=body, **kw)
    assert r.status_code == want, (path, r.status_code, r.text[:200])
    return r.json()

get("/api/health")
for role in ("technician", "sales", "manager"):
    post("/api/session", {"role": role})
    for id in [v["id"] for v in get("/api/vehicles?limit=100")["items"]]:
        get("/api/vehicles/" + id)
get("/api/circularity"); get("/api/forecast/backtest"); get("/api/reports")
v = get("/api/vehicles/sf-05")
post("/api/vehicles/sf-05/appraisals", {"revision": v["revision"], "base": v["base"], "included": v["included"], "reason": "Reviewed for the test", "operation_id": "no-migration-1"})
post("/api/admin/reset-demo", {}, headers={"X-Admin-Token": "test-admin"})
assert get("/api/battery-network/features")["battery_ledger"] is on
for path in ("runs", "consent", "vehicles/sf-05/ledger"):
    get("/api/battery-network/" + path, 503 if on and engine.dialect.name == "postgresql" else 200 if on else 404)
post("/api/battery-network/consent", {"share": True}, 503 if on and engine.dialect.name == "postgresql" else 200 if on else 404)
if on:
    assert get("/api/battery-network/vehicles/sf-05/estimate")["status"] == "ready"
    get("/api/battery-network/overview")
assert not tables() if not on or engine.dialect.name == "postgresql" else tables()
print("fine")
"""


@pytest.fixture
def new_database(tmp_path):
    if engine.dialect.name != "postgresql":
        yield f"sqlite:///{tmp_path}/new.db"
        return
    name = "without_004_" + uuid.uuid4().hex[:8]
    admin = create_engine(engine.url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE {name}"))
    yield engine.url.set(database=name, drivername="postgresql").render_as_string(hide_password=False).split("?")[0]
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()


@pytest.mark.parametrize("flag", ["", "on"], ids=["flags-off", "flags-on-too-early"])
def test_the_app_runs_without_migration_004(new_database, flag):
    keep = {k: v for k, v in os.environ.items() if k not in FLAGS}
    env = keep | {"DATABASE_URL": new_database, "DEMO_MODE": "true", "ADMIN_TOKEN": "test-admin", "ASSESSMENT_DATE": "2026-11-16", "LEDGER_SALT": "test-salt-test-salt"}
    env |= {f: flag for f in FLAGS}
    r = subprocess.run([sys.executable, "-c", APP], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip().endswith("fine"), r.stderr[-1500:]
