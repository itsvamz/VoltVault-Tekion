"""Copy `records` into schema `core`, then compare every record (FULL_PLAN step 7).

    .venv/bin/alembic upgrade head
    .venv/bin/python -m scripts.platform.core_backfill            # copy, then compare
    .venv/bin/python -m scripts.platform.core_backfill --compare  # compare only, changes nothing

PostgreSQL only (DATABASE_URL). Safe to run again. Prints ids and field names, never values.
Exits 1 when anything failed to copy or differs.
"""

import argparse
import json
import sys

from apps.api.app import core_schema
from apps.api.app.store import dealers, engine, serialize_write


def run(copy=True, only=None):
    with engine.connect() as c:
        if c.dialect.name != "postgresql" or core_schema.name(c) is None:
            raise SystemExit("This needs PostgreSQL with the core schema: set DATABASE_URL and run `alembic upgrade head`")
        targets = [only] if only else dealers(c)
    out = {}
    for dealer in targets:
        with engine.begin() as c:
            # The lock keeps both copies still while they are read.
            serialize_write(c, "60s", dealer)
            out[dealer] = {**(core_schema.copy(c, dealer) if copy else {}), **core_schema.compare(c, dealer)}
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--compare", action="store_true", help="compare only")
    parser.add_argument("--dealer")
    args = parser.parse_args()
    result = run(copy=not args.compare, only=args.dealer)
    print(json.dumps(result, indent=1))
    bad = sum(len(r["differences"]) + len(r.get("failed", [])) for r in result.values())
    print(f"{sum(sum(r['checked'].values()) for r in result.values())} records checked, {bad} differences or failures")
    sys.exit(1 if bad else 0)
