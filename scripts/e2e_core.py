"""Run the browser checks with the app writing to and reading from schema `core`.

    TEST_DATABASE_URL=postgresql://.../voltvault_test .venv/bin/python -m scripts.e2e_core [playwright arguments]

The checks run in a new schema of that database. Afterwards both copies are compared, record by
record, and the schema is dropped. `npm run test:e2e` is the same run on `records`, with every
setting at its default.
"""

import os
import subprocess
import sys
import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

COMPARE = """
from scripts.platform import core_backfill
r = core_backfill.run(copy=False)
wrong = [d for x in r.values() for d in x["differences"]]
print("core and records:", sum(sum(x["checked"].values()) for x in r.values()), "records compared,", len(wrong), "differences", wrong[:5])
raise SystemExit(bool(wrong))
"""


def main(arguments):
    url = make_url(os.environ["TEST_DATABASE_URL"]).set(drivername="postgresql+psycopg")
    if "test" not in (url.database or ""):
        raise SystemExit("TEST_DATABASE_URL must name a test database")
    name = "e2e_" + uuid.uuid4().hex[:12]
    mine = url.update_query_dict({"options": "-csearch_path=" + name}).render_as_string(hide_password=False)
    env = dict(os.environ, DATABASE_URL=mine, E2E_DATABASE_URL=mine, CORE_WRITES="on", CORE_READS="all", LEARNING_LOOP="on")
    admin = create_engine(url)
    with admin.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
        tests = subprocess.run(["npx", "playwright", "test", *arguments], env=env).returncode
        return tests or subprocess.run([sys.executable, "-c", COMPARE], env=env).returncode
    finally:
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
            c.execute(text(f'DROP SCHEMA IF EXISTS "{name}_core" CASCADE'))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
