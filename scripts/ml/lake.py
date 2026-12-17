"""The full listing tables, as Apache Iceberg on the same private storage as the originals.

    .venv-ml/bin/python -m scripts.ml.pipeline listings

Every row of the published files, as text, minus the columns that point to a person. The catalog
(which files make up a table) is in the training database, schema `lake`. Postgres keeps only the
used electric cars. Files stay inside the 8 GB limit of storage.py.
"""

import itertools
import os

from sqlalchemy import text

from scripts.ml import db, storage

SCHEMA = "lake"
NAMESPACE = "listings"
BATCH = 50_000
# The two files shrank to 3% and 20% of their size as Parquet. The room check allows for half.
ROOM = 0.5


def catalog():
    from pyiceberg.catalog.sql import SqlCatalog

    with db.engine().begin() as c:
        c.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
    uri = db.url().update_query_dict({"options": f"-csearch_path={SCHEMA}"})
    to = storage.store()
    settings = {"uri": uri.render_as_string(hide_password=False)}
    if isinstance(to, storage.S3):
        host = os.environ["ML_S3_ENDPOINT"].removeprefix("https://").strip("/")
        settings |= {"warehouse": f"s3://{to.bucket}/{to._full('lake')}", "s3.endpoint": f"https://{host}", "s3.region": host.split(".")[1],
                     "s3.access-key-id": os.environ["ML_S3_KEY_ID"], "s3.secret-access-key": os.environ["ML_S3_SECRET"]}
    else:
        (to.root / "lake").mkdir(parents=True, exist_ok=True)
        settings["warehouse"] = (to.root / "lake").resolve().as_uri()
    return SqlCatalog("voltvault", **settings), to


def batches(rows, columns):
    import pyarrow as pa

    schema = pa.schema([(c, pa.string()) for c in columns])
    rows = iter(rows)
    while part := list(itertools.islice(rows, BATCH)):
        yield pa.Table.from_pylist(part, schema=schema)


def write(adapter, path):
    """Load one published file. Returns (table name, rows, loaded now?).

    The file's checksum is stored on the table, so the same file is never loaded twice. All rows
    go in as one transaction: a stopped load leaves the table as it was.
    """
    lake, to = catalog()
    lake.create_namespace_if_not_exists(NAMESPACE)
    name = f"{NAMESPACE}.{adapter.id.replace('-', '_')}"
    digest = storage.sha256(path)
    if lake.table_exists(name) and lake.load_table(name).properties.get("original-sha256") == digest:
        return name, checked(adapter, name, count(lake.load_table(name))), False
    if isinstance(to, storage.S3) and to.used() + ROOM * adapter.size(path) > storage.MAX_BYTES:
        raise storage.Full("Not loaded: the bucket would come close to the free limit")
    rows = adapter.lake_rows(path)
    first = next(rows)
    parts = batches(itertools.chain([first], rows), list(first))
    head = next(parts)
    table = lake.create_table_if_not_exists(name, schema=head.schema, properties={"write.parquet.compression-codec": "zstd"})
    with table.transaction() as t:
        if table.current_snapshot():
            t.delete("true")
        n = 0
        for part in itertools.chain([head], parts):
            t.append(part)
            n += part.num_rows
        checked(adapter, name, n)  # a wrong count is never saved
        t.set_properties({"original-sha256": digest, "source": adapter.id, "licence": adapter.SOURCE["licence"]})
    return name, checked(adapter, name, count(lake.load_table(name))), True


def checked(adapter, name, rows):
    if rows != adapter.published:
        raise SystemExit(f"{name} has {rows} rows, the published file has {adapter.published}")
    return rows


def count(table):
    """Rows read back from the stored files, not from what the writer says it wrote."""
    column = table.schema().fields[0].name
    return table.scan(selected_fields=(column,)).to_arrow().num_rows


def status():
    lake, _ = catalog()
    if not lake.namespace_exists(NAMESPACE):
        return []
    out = []
    for name in lake.list_tables(NAMESPACE):
        s = lake.load_table(name).current_snapshot().summary
        out.append((".".join(name), int(s["total-records"]), int(s["total-files-size"]), len(lake.load_table(name).schema().fields)))
    return out
