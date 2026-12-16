"""Build the training tables from the stored originals.

    .venv-ml/bin/python -m scripts.ml.pipeline all      migrate, ingest, check, build
    .venv-ml/bin/python -m scripts.ml.pipeline status   what is in the database

Safe to run again: the same files give the same rows and the same dataset ids.
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import date

from pydantic import ValidationError
from sqlalchemy import text

from scripts.ml import datasets, db, settings, storage
from scripts.ml.rows import TABLES
from scripts.ml.sources import zenodo

SOURCES = {"zenodo": zenodo}
LOCK = 7265743001  # one pipeline at a time


def validate(table, found):
    """(good rows, [(source_ref, reason)]). A bad row is kept as a reject, never repaired."""
    good, bad = [], []
    for r in found:
        try:
            good.append(TABLES[table].model_validate(r))
        except ValidationError as e:
            # Field names and rules only: never the value, which could be personal.
            why = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'row'}: {x['type']}" for x in e.errors())
            bad.append((str(r.get("source_ref") or "unknown"), why))
    return good, bad


def record_original(c, source, filed, url):
    c.execute(text(
        "INSERT INTO ml.source (id, name, url, licence, allowed_use, attribution) "
        "VALUES (:id, :name, :url, :licence, :allowed_use, :attribution) ON CONFLICT (id) DO UPDATE SET "
        "name = excluded.name, url = excluded.url, licence = excluded.licence, allowed_use = excluded.allowed_use, "
        "attribution = excluded.attribution, updated_at = now()"), source)
    c.execute(text(
        "INSERT INTO ml.raw_object (source, name, object_key, sha256, bytes, url, licence) "
        "VALUES (:source, :name, :object_key, :sha256, :bytes, :url, :licence) ON CONFLICT (object_key) DO NOTHING"),
        {**filed, "url": url, "licence": source["licence"]})
    return c.execute(text("SELECT id FROM ml.raw_object WHERE object_key = :k"), {"k": filed["object_key"]}).scalar()


def write(c, source, table, good, bad, raw_id):
    """Add new rows, switch off rows the source no longer has. Returns the number added."""
    fields = [f for f in TABLES[table].model_fields]
    cols = fields + ["row_sha", "raw_object"]
    data = []
    for r in good:
        d = r.model_dump()
        data.append({**d, "extra": json.dumps(d["extra"]), "row_sha": r.content_sha(), "raw_object": raw_id})
    before = c.execute(text(f"SELECT count(*) FROM ml.{table} WHERE source = :s"), {"s": source}).scalar()  # noqa: S608
    if data:
        c.execute(text(f"INSERT INTO ml.{table} ({', '.join(cols)}) VALUES ({', '.join(':' + x for x in cols)}) "  # noqa: S608
                       "ON CONFLICT (source, source_ref, row_sha) DO NOTHING"), data)
    c.execute(text(
        f"UPDATE ml.{table} t SET active = NOT active WHERE source = :s AND active <> EXISTS "  # noqa: S608
        "(SELECT 1 FROM unnest(CAST(:r AS text[]), CAST(:h AS text[])) k(ref, sha) WHERE k.ref = t.source_ref AND k.sha = t.row_sha)"),
        {"s": source, "r": [d["source_ref"] for d in data], "h": [d["row_sha"] for d in data]})
    c.execute(text("DELETE FROM ml.reject WHERE source = :s AND table_name = :t"), {"s": source, "t": table})
    if bad:
        c.execute(text("INSERT INTO ml.reject (source, table_name, source_ref, reason) VALUES (:s, :t, :r, :w)"),
                  [{"s": source, "t": table, "r": r, "w": w} for r, w in bad])
    return c.execute(text(f"SELECT count(*) FROM ml.{table} WHERE source = :s"), {"s": source}).scalar() - before  # noqa: S608


def ingest(names=None):
    for name in names or SOURCES:
        adapter = SOURCES[name]
        path, filename, url = adapter.original()
        filed = storage.save(adapter.SOURCE["id"], path, filename)
        # Rows come from the stored copy, checked again, not from the local file.
        table, found = adapter.rows(storage.fetch(filed))
        good, bad = validate(table, found)
        if len({r.source_ref for r in good}) != len(good):
            raise SystemExit(f"{name}: two rows share one reference")
        with db.engine().begin() as c:
            c.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK})
            raw_id = record_original(c, adapter.SOURCE, filed, url)
            added = write(c, adapter.SOURCE["id"], table, good, bad, raw_id)
        print(f"{name}: {len(found)} rows in the file, {added} added, {len(bad)} rejected")


def check():
    """dbt tests over the tables. Any failure stops the pipeline before a dataset is built."""
    u = db.url()
    env = {**os.environ, "ML_PG_HOST": u.host or dict(u.query).get("host", ""), "ML_PG_PORT": str(u.port or 5432),
           "ML_PG_USER": u.username or "", "ML_PG_PASSWORD": u.password or "", "ML_PG_DATABASE": u.database,
           "ML_PG_SSLMODE": dict(u.query).get("sslmode", "prefer"), "DBT_SEND_ANONYMOUS_USAGE_STATS": "false"}
    project = str(db.ROOT / "dbt_ml")
    code = "import sys; from dbt.cli.main import dbtRunner; sys.exit(0 if dbtRunner().invoke(sys.argv[1:]).success else 1)"
    out = str(db.ROOT / "data/ml/dbt")
    r = subprocess.run([sys.executable, "-c", code, "--quiet", "test", "--project-dir", project, "--profiles-dir", project,  # noqa: S603
                        "--target-path", out + "/target", "--log-path", out + "/logs"], env=env)
    if r.returncode:
        raise SystemExit("Data checks failed. No dataset was built.")
    print("data checks: passed")


def build(names=None):
    for name in names or datasets.SPECS:
        with db.engine().begin() as c:
            c.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK})
            version, n, new = datasets.build(c, name)
        print(f"{name}: {version}, {n} rows, {'new' if new else 'unchanged'}")


def status():
    with db.engine().connect() as c:
        print("as of", date.today())
        for table in TABLES:
            for r in c.execute(text(f"SELECT source, count(*) n, count(*) FILTER (WHERE active) a FROM ml.{table} GROUP BY 1 ORDER BY 1")):  # noqa: S608
                print(f"{table}: {r.source}, {r.n} rows, {r.a} active")
        for r in c.execute(text("SELECT source, reason, count(*) n FROM ml.reject GROUP BY 1, 2")):
            print(f"rejected: {r.source}, {r.n}, {r.reason}")
        for r in c.execute(text("SELECT id, status, row_counts FROM ml.dataset_version ORDER BY created_at")):
            print(f"dataset: {r.id}, {r.status}, {r.row_counts}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("step", choices=["all", "migrate", "ingest", "check", "build", "status"])
    step = ap.parse_args().step
    settings.load()
    steps = {"migrate": db.migrate, "ingest": ingest, "check": check, "build": build, "status": status}
    for name in ("migrate", "ingest", "check", "build") if step == "all" else (step,):
        steps[name]()


if __name__ == "__main__":
    main()
