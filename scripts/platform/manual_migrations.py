"""Database changes that are only ever run by hand, never by the app at start-up.

    .venv/bin/python -m scripts.platform.manual_migrations <step>          # say what would change
    .venv/bin/python -m scripts.platform.manual_migrations <step> --yes    # do it

Steps:
  record-keys      a database from before dealers were kept apart: rebuild `records` with the
                   dealer in its key, and add missing report links
  reading-methods  tool reports stored before readings had a method: mark them bms_estimate
  raw-events       store webhook payloads as JSONB and their times as TIMESTAMPTZ. PostgreSQL
                   only. It locks the table while it rewrites it, so stop the worker first
  raw-events-undo  back to text
  roles            separate database users for the app, worker, training and migrations
                   (apps/api/app/platform/roles.py). Run it again after a migration
  roles-undo       give the tables back to this user and remove the training views

Back up first. On the live database each step needs a yes from both of us.
"""

import argparse
import json

from sqlalchemy import inspect, text

from apps.api.app import store
from apps.api.app.platform import roles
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


JSONS, TIMES = ("payload", "outcome"), ("occurred_at", "received_at", "claimed_at", "processed_at")


def _raw_types(c):
    if c.dialect.name != "postgresql":
        raise SystemExit("This step is for PostgreSQL")
    rows = c.execute(text("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='raw_events'"))
    return dict(rows.all())


def _no_views(c):
    """PostgreSQL will not change a column that a view reads. The views are dbt's to rebuild, so
    say which they are instead of dropping them."""
    views = c.execute(text("""SELECT DISTINCT r.ev_class::regclass::text FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid
        WHERE d.refobjid = to_regclass('raw_events') AND d.classid = 'pg_rewrite'::regclass AND r.ev_class <> d.refobjid""")).scalars().all()
    if views:
        raise SystemExit(f"These views read raw_events: {', '.join(sorted(views))}. Drop them, run this step, then run `dbt build`. Nothing changed")


def raw_events(c, apply):
    if _raw_types(c)["payload"] == "jsonb":
        return "raw_events is already JSONB and TIMESTAMPTZ"
    c.execute(text("SET LOCAL timezone = 'UTC'"))  # a time without a zone means UTC
    checks = " OR ".join([f"NOT pg_input_is_valid({k}, 'jsonb')" for k in JSONS] + [f"NOT pg_input_is_valid({k}, 'timestamptz')" for k in TIMES])
    total, bad = c.execute(text(f"SELECT COUNT(*), COUNT(*) FILTER (WHERE {checks}) FROM raw_events")).one()
    if apply:
        if bad:
            raise SystemExit(f"{bad} events hold a value that does not convert. Nothing changed")
        _no_views(c)
        changes = [f"ALTER COLUMN {k} TYPE JSONB USING {k}::jsonb" for k in JSONS] + [f"ALTER COLUMN {k} TYPE TIMESTAMPTZ USING {k}::timestamptz" for k in TIMES]
        c.execute(text("ALTER TABLE raw_events " + ", ".join(changes)))
    return f"{total} events, {bad} that do not convert"


def raw_events_undo(c, apply):
    if _raw_types(c)["payload"] != "jsonb":
        return "raw_events is already text"
    if apply:
        _no_views(c)
        c.execute(text("SET LOCAL timezone = 'UTC'"))
        iso = "to_char({k}, 'YYYY-MM-DD\"T\"HH24\\:MI\\:SS.US\"+00\\:00\"')"
        changes = [f"ALTER COLUMN {k} TYPE TEXT USING {k}::text" for k in JSONS] + [f"ALTER COLUMN {k} TYPE VARCHAR(40) USING {iso.format(k=k)}" for k in TIMES]
        c.execute(text("ALTER TABLE raw_events " + ", ".join(changes)))
    return f"{c.execute(text('SELECT COUNT(*) FROM raw_events')).scalar()} events"


STEPS = {"record-keys": record_keys, "reading-methods": reading_methods, "raw-events": raw_events, "raw-events-undo": raw_events_undo, "roles": roles.apply, "roles-undo": roles.undo}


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
