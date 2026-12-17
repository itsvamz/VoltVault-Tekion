"""Database changes that are only ever run by hand, never by the app at start-up.

    .venv/bin/python -m scripts.platform.manual_migrations <step>          # say what would change
    .venv/bin/python -m scripts.platform.manual_migrations <step> --yes    # do it

Steps:
  record-keys      a database from before dealers were kept apart: rebuild `records` with the
                   dealer in its key, and add missing report links
  reading-methods  tool reports stored before readings had a method: mark them bms_estimate

Back up first. On the live database each step needs a yes from both of us.
"""

import argparse
import json

from sqlalchemy import inspect, text

from apps.api.app import store
from apps.api.app.store import engine, serialize_write


def record_keys(c, apply):
    old = inspect(c).get_pk_constraint("records")["constrained_columns"] != ["kind", "id", "dealer"]
    if old and apply:
        c.execute(text("CREATE TABLE records_v2 " + store.RECORDS))
        c.execute(text("INSERT INTO records_v2 SELECT kind, id, dealer, payload FROM records"))
        c.execute(text("DROP TABLE records"))
        c.execute(text("ALTER TABLE records_v2 RENAME TO records"))
        c.execute(text("INSERT INTO schema_migrations (version) SELECT 2 WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=2)"))
    links = 0
    tokens = inspect(c).has_table("public_tokens")
    known = set(c.execute(text("SELECT token FROM public_tokens")).scalars()) if tokens else set()
    for id, dealer, payload in c.execute(text("SELECT id, dealer, payload FROM records WHERE kind='report'")).all():
        token = json.loads(payload)["token"]
        if token not in known:
            links += 1
            if apply and tokens:
                c.execute(text("INSERT INTO public_tokens VALUES (:t, :d, :r)"), {"t": token, "d": dealer, "r": id})
    return f"records key {'needs rebuilding' if old else 'is already right'}; {links} report links missing"


def reading_methods(c, apply):
    where = "FROM battery_readings WHERE kind='diagnostic_test' AND method='unknown'"
    n = c.execute(text("SELECT COUNT(*) " + where)).scalar()
    if apply:
        c.execute(text("UPDATE battery_readings SET method='bms_estimate' WHERE kind='diagnostic_test' AND method='unknown'"))
    return f"{n} tool reports without a method"


STEPS = {"record-keys": record_keys, "reading-methods": reading_methods}


def run(step, apply=False, eng=engine):
    with eng.begin() as c:
        if apply:
            serialize_write(c, "60s")
        return STEPS[step](c, apply)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=sorted(STEPS))
    parser.add_argument("--yes", action="store_true", help="make the change")
    args = parser.parse_args()
    print(run(args.step, args.yes) + (": done" if args.yes else ". Nothing changed; add --yes to do it"))
