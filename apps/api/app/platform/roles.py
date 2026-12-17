"""Separate database users (FULL_PLAN step 12). Run by hand only: scripts/platform/manual_migrations.py
`roles` and `roles-undo`. PostgreSQL only.

    voltvault_app         the website: its own tables, and each dealer's rows through voltvault_dealer
    voltvault_worker      the worker: events, clean tables and records. No report links, agent runs,
                          sign-in limits or deletion receipts
    voltvault_training    reads the views in schema `training` and nothing else. They hold only
                          dealers whose pooled-training consent is active
    voltvault_migrations  owns the tables; the only one that can change them

These are groups without a password. Make one login for each (docs/runbook.md). The website and the
worker can no longer change tables, so they run with STARTUP_MIGRATIONS=off. Run `roles` again after
a migration that adds a table.
"""

from sqlalchemy import inspect, text

from .. import core_schema
from . import schema

APP, WORKER, TRAINING, OWNER = "voltvault_app", "voltvault_worker", "voltvault_training", "voltvault_migrations"
GROUPS = (schema.ROLE, APP, WORKER, TRAINING, OWNER)
ALL = "SELECT, INSERT, UPDATE, DELETE"
AGENT = ("agent_runs", "agent_steps", "checkpoints", "checkpoint_blobs", "checkpoint_writes")
# Tables that are not dealer-scoped by a policy: who may do what. Anything not listed here or in
# schema.TABLES is refused to all but the owner.
RIGHTS = {
    APP: {**dict.fromkeys(("records", "public_tokens", "rate_limits", "platform_dealers", *AGENT), ALL), "retrain_marks": "SELECT, INSERT, UPDATE", "platform_deletions": "SELECT, INSERT",
          "checkpoint_migrations": "SELECT", "schema_migrations": "SELECT"},
    WORKER: {"records": ALL, "platform_dealers": ALL, "retrain_marks": "SELECT, INSERT, UPDATE", "schema_migrations": "SELECT"},
    # What code inside schema.scoped() uses, for the app and the worker.
    schema.ROLE: {**dict.fromkeys(schema.TABLES, ALL), "records": ALL, "platform_dealers": ALL},
}
TRAINING_TABLES = tuple(t for t in schema.CLEAN if t != "data_consent")
# What staff_tests.py needs to pass on a measured test that staff entered. No note, photo or price.
STAFF_FIELDS = {
    "vehicle": ("id", "vin", "stock", "year", "make", "model", "trim", "in_service", "provenance", "synthetic"),
    "reading": ("id", "vehicle", "state", "measurement", "method", "source", "date", "value", "miles", "pack", "actor", "created_at", "provenance", "synthetic"),
}


def create_missing(c):
    for name in GROUPS:
        c.execute(text(f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{name}') THEN CREATE ROLE {name} NOLOGIN; END IF; END $$"))


def training_schema(c):
    current = c.execute(text("SELECT current_schema()")).scalar()
    return "training" if current == "public" else f"{current}_training"


def _objects(c, name):
    """Tables, views and sequences of a schema: [(kind, name)]. A sequence that a column owns
    follows its table."""
    return c.execute(text(
        "SELECT CASE relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW' ELSE 'TABLE' END, relname FROM pg_class r WHERE relnamespace = to_regnamespace(quote_ident(:n)) "
        "AND (relkind IN ('r', 'p', 'v') OR relkind = 'S' AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid='pg_class'::regclass AND d.objid = r.oid AND d.deptype IN ('a', 'i'))) ORDER BY relname"), {"n": name}).all()


def _own(c, names, owner):
    for name in names:
        for kind, table in _objects(c, name):
            c.execute(text(f'ALTER {kind} "{name}"."{table}" OWNER TO {owner}'))


def _schemas(c):
    core = core_schema.name(c)
    return c.execute(text("SELECT current_schema()")).scalar(), core


def apply(c, change):
    from ..network import tables as network_tables

    if c.dialect.name != "postgresql":
        raise SystemExit("Roles need PostgreSQL")
    app, core = _schemas(c)
    have = {n for _, n in _objects(c, app)}
    missing = sorted(set(RIGHTS[APP]) - have)
    if not change:
        return f"{len(GROUPS)} roles; {len(have)} tables in {app}, core {'found' if core else 'not there'}" + (f". Missing: {', '.join(missing)}" if missing else "")
    if missing:
        raise SystemExit(f"These tables are missing: {', '.join(missing)}. Run the app once, and one agent appraisal, first. Nothing changed")
    create_missing(c)
    run = lambda sql: c.execute(text(sql))  # noqa: E731
    run(f"GRANT {OWNER} TO CURRENT_USER")
    run(f'GRANT USAGE, CREATE ON SCHEMA "{app}" TO {OWNER}')
    run(f'REVOKE CREATE ON SCHEMA "{app}" FROM PUBLIC')
    names = [app] + ([core] if core else [])
    if core:
        run(f'GRANT USAGE, CREATE ON SCHEMA "{core}" TO {OWNER}')
    _own(c, names, OWNER)
    run(f"GRANT {schema.ROLE} TO {APP}, {WORKER}, {OWNER}")
    for role, rights in RIGHTS.items():
        run(f'REVOKE ALL ON ALL TABLES IN SCHEMA "{app}" FROM {role}')
        run(f'GRANT USAGE ON SCHEMA "{app}" TO {role}')
        for table, what in rights.items():
            run(f'GRANT {what} ON "{app}"."{table}" TO {role}')
    network_tables.grants(c, APP, OWNER)
    run(f'REVOKE ALL ON ALL TABLES IN SCHEMA "{app}" FROM {TRAINING}')
    run(f'GRANT USAGE ON SCHEMA "{app}" TO {TRAINING}')  # its name only, no table in it
    if core:
        for role in (schema.ROLE, APP, WORKER):
            run(f'GRANT USAGE ON SCHEMA "{core}" TO {role}')
        run(f'GRANT {ALL} ON ALL TABLES IN SCHEMA "{core}" TO {schema.ROLE}')
    _views(c, app)
    return f"{len(GROUPS)} roles, {len(have)} tables in {app}"


def _views(c, app):
    name = training_schema(c)
    run = lambda sql: c.execute(text(sql))  # noqa: E731
    run(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
    run(f'CREATE SCHEMA "{name}" AUTHORIZATION {OWNER}')
    agreed = (f'EXISTS (SELECT 1 FROM "{app}".data_consent k WHERE k.dealer_id = x.%s AND k.scope = \'pooled_training\' AND k.revoked_at IS NULL) '
              f'AND EXISTS (SELECT 1 FROM "{app}".platform_dealers p WHERE p.dealer_id = x.%s)')
    for table in TRAINING_TABLES:
        run(f'CREATE VIEW "{name}".{table} WITH (security_barrier) AS SELECT x.* FROM "{app}".{table} x WHERE ' + agreed % ("dealer_id", "dealer_id"))
        run(f'ALTER VIEW "{name}".{table} OWNER TO {OWNER}')
    parts = []
    for kind, fields in STAFF_FIELDS.items():
        only = " AND j ->> 'state' = 'confirmed' AND j ->> 'measurement' = 'health'" if kind == "reading" else ""
        wanted = ", ".join(f"'{f}'" for f in fields)
        parts.append(f"SELECT x.dealer AS dealer_id, x.kind, x.id, (SELECT jsonb_object_agg(key, value) FROM jsonb_each(j) WHERE key IN ({wanted})) AS payload "
                     f'FROM "{app}".records x, LATERAL (SELECT CAST(x.payload AS jsonb) AS j) y WHERE x.kind = \'{kind}\'{only} AND ' + agreed % ("dealer", "dealer"))
    run(f'CREATE VIEW "{name}".staff_records WITH (security_barrier) AS ' + " UNION ALL ".join(parts))
    run(f'ALTER VIEW "{name}".staff_records OWNER TO {OWNER}')
    run(f'GRANT USAGE ON SCHEMA "{name}" TO {TRAINING}')
    run(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{name}" TO {TRAINING}')


def undo(c, change):
    if c.dialect.name != "postgresql":
        raise SystemExit("Roles need PostgreSQL")
    app, core = _schemas(c)
    if not change:
        return f"gives the tables in {app} back to this user and removes the training views"
    run = lambda sql: c.execute(text(sql))  # noqa: E731
    run(f'DROP SCHEMA IF EXISTS "{training_schema(c)}" CASCADE')
    _own(c, [app] + ([core] if core else []), "CURRENT_USER")
    for role in (APP, WORKER, OWNER):
        for name in filter(None, (app, core)):
            run(f'REVOKE ALL ON ALL TABLES IN SCHEMA "{name}" FROM {role}')
            run(f'REVOKE ALL ON SCHEMA "{name}" FROM {role}')
    run(f'GRANT {ALL} ON ALL TABLES IN SCHEMA "{app}" TO {schema.ROLE}')  # as start-up grants it
    run(f"REVOKE {schema.ROLE} FROM {APP}, {WORKER}, {OWNER}")  # it can read every table again
    if c.execute(text("SELECT 1 FROM pg_roles WHERE rolname='voltvault_ingest'")).scalar():
        run(f"REVOKE voltvault_ingest FROM {APP}, {OWNER}")
    return "the roles stay, without rights here"


def training_rows(c, table, dealer=None):
    """Rows of one training view, for a connection that may read nothing else."""
    which = " WHERE dealer_id=:d" if dealer else ""
    return [dict(r) for r in c.execute(text(f'SELECT * FROM "{training_schema(c)}".{table}{which}'), {"d": dealer} if dealer else {}).mappings()]


def in_place(c):
    """Has the roles step been run here? Then start-up must not hand out rights again."""
    return c.execute(text("SELECT tableowner FROM pg_tables WHERE schemaname=current_schema() AND tablename='records'")).scalar() == OWNER


def missing_startup_tables(c):
    """With STARTUP_MIGRATIONS=off: what start-up would have made."""
    return sorted({"records", "public_tokens", "rate_limits", "agent_runs", "agent_steps", *schema.TABLES, *schema.SHARED} - set(inspect(c).get_table_names()))
