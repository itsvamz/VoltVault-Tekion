"""Copy raw events into an Apache Iceberg table on S3-compatible storage (Turn 10.1, scale
profile; TECH_PLAN "Layers and tools": Storage row).

    DATABASE_URL=... .venv-scale/bin/python -m scripts.platform.lakehouse_export [--days 2] [--all]

- Table: voltvault.raw_events, partitioned by dealer and received date. One row per raw
  event; the payload stays JSON text (customer data was already removed at the receiver).
- Catalog: the Iceberg SQL (JDBC) catalog in Postgres, ICEBERG_CATALOG_URI. Trino's Iceberg
  connector reads the same catalog (iceberg.catalog.type=jdbc), so pyiceberg writes and
  Trino queries the same tables with no separate catalog server.
- Warehouse: ICEBERG_WAREHOUSE (s3://lakehouse/warehouse) on OBJECT_STORE_ENDPOINT (MinIO
  locally) with the usual AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY.
- Idempotent: each (dealer, day) is overwritten as a whole, so reruns never duplicate.
The pilot path (archive.py: JSON lines per dealer and day) is unchanged.
"""

import argparse
import json
import os
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from apps.api.app.platform.schema import as_iso, as_json

NAMESPACE, TABLE = "voltvault", "raw_events"
COLUMNS = ("id", "dealer_id", "source", "event_id", "type", "occurred_at", "received_at", "received_date",
           "payload", "status", "attempts", "processed_at", "synthetic")


def to_row(r):
    """One raw_events row (a mapping) to the lakehouse row. Pure, so it is unit-tested."""
    received = datetime.fromisoformat(str(r["received_at"]).replace("Z", "+00:00"))
    if received.tzinfo is None:
        received = received.replace(tzinfo=timezone.utc)
    r = {k: as_iso(v) for k, v in r.items()}
    try:
        synthetic = bool(as_json(r["payload"]).get("synthetic"))
    except (TypeError, ValueError, AttributeError):
        synthetic = False
    return {
        "id": r["id"], "dealer_id": r["dealer_id"], "source": r["source"], "event_id": r["event_id"], "type": r["type"],
        "occurred_at": r.get("occurred_at"), "received_at": received, "received_date": received.date(),
        "payload": r["payload"] if isinstance(r["payload"], str) else json.dumps(r["payload"]), "status": r["status"], "attempts": int(r.get("attempts") or 0),
        "processed_at": r.get("processed_at"), "synthetic": synthetic,
    }


def read_rows(since=None):
    """Raw events from every connected dealer, each read under its own scope (RLS)."""
    from apps.api.app.platform import dealers, schema

    schema.migrate()
    out = []
    for d in dealers.all_dealers():
        with schema.scoped(d["dealer_id"], write=False) as c:
            q = "SELECT id, dealer_id, source, event_id, type, occurred_at, received_at, payload, status, attempts, processed_at FROM raw_events WHERE dealer_id=:d"
            args = {"d": d["dealer_id"]}
            if since:
                q += " AND received_at >= :s"
                args["s"] = since.isoformat() + "T00:00:00+00:00"
            out.extend(to_row(dict(m._mapping)) for m in c.execute(text(q), args))
    return out


def catalog():
    from pyiceberg.catalog.sql import SqlCatalog

    return SqlCatalog(
        "voltvault",
        uri=os.environ["ICEBERG_CATALOG_URI"],
        warehouse=os.getenv("ICEBERG_WAREHOUSE", "s3://lakehouse/warehouse"),
        **{
            "s3.endpoint": os.getenv("OBJECT_STORE_ENDPOINT", "http://localhost:9000"),
            "s3.access-key-id": os.environ["AWS_ACCESS_KEY_ID"],
            "s3.secret-access-key": os.environ["AWS_SECRET_ACCESS_KEY"],
            "s3.region": os.getenv("AWS_REGION", "us-east-1"),
            "s3.path-style-access": "true",
        },
    )


def arrow_schema():
    import pyarrow as pa

    return pa.schema([
        ("id", pa.string()), ("dealer_id", pa.string()), ("source", pa.string()), ("event_id", pa.string()), ("type", pa.string()),
        ("occurred_at", pa.string()), ("received_at", pa.timestamp("us", tz="UTC")), ("received_date", pa.date32()),
        ("payload", pa.string()), ("status", pa.string()), ("attempts", pa.int32()), ("processed_at", pa.string()),
        ("synthetic", pa.bool_()),
    ])


def table(cat):
    from pyiceberg.transforms import IdentityTransform

    if (NAMESPACE,) not in cat.list_namespaces():
        cat.create_namespace(NAMESPACE)
    ident = f"{NAMESPACE}.{TABLE}"
    if cat.table_exists(ident):
        return cat.load_table(ident)
    t = cat.create_table(ident, schema=arrow_schema())
    with t.update_spec() as spec:
        spec.add_field("dealer_id", IdentityTransform(), "dealer_id")
        spec.add_field("received_date", IdentityTransform(), "received_date")
    return cat.load_table(ident)


def export(rows, cat=None):
    """Overwrite each (dealer, day) present in `rows`. Returns counts per partition."""
    import pyarrow as pa
    from pyiceberg.expressions import And, EqualTo

    cat = cat or catalog()
    t = table(cat)
    groups = {}
    for r in rows:
        groups.setdefault((r["dealer_id"], r["received_date"]), []).append(r)
    counts = {}
    for (dealer, day), part in sorted(groups.items()):
        data = pa.Table.from_pylist(part, schema=arrow_schema())
        t.overwrite(data, overwrite_filter=And(EqualTo("dealer_id", dealer), EqualTo("received_date", day.isoformat())))
        counts[f"{dealer}/{day}"] = len(part)
    return counts


def count_dealer(dealer, cat=None):
    """Rows of one dealer in the table as it is now."""
    from pyiceberg.expressions import EqualTo

    return table(cat or catalog()).scan(row_filter=EqualTo("dealer_id", dealer), selected_fields=("id",)).to_arrow().num_rows


def _files(t, snapshots):
    """Every file those snapshots need: lists, manifests and data, with the data files' partition."""
    other, data = set(), {}
    for s in snapshots:
        other.add(s.manifest_list)
        for m in s.manifests(t.io):
            other.add(m.manifest_path)
            for e in m.fetch_manifest_entry(t.io, discard_deleted=False):
                data[e.data_file.file_path] = e.data_file.partition[0]
    return other, data


def delete_dealer(dealer, cat=None):
    """Remove a dealer from the table for good. Iceberg keeps old snapshots, and their files still
    hold the rows, so the old snapshots are expired and their files deleted too. Looking back in
    time ends at this point, for every dealer. Returns {"rows", "files"}."""
    from pyiceberg.expressions import EqualTo

    cat = cat or catalog()
    t = table(cat)
    rows = count_dealer(dealer, cat)
    if rows:
        t.delete(EqualTo("dealer_id", dealer))
        t = cat.load_table(f"{NAMESPACE}.{TABLE}")
    current = t.current_snapshot()
    if current is None:
        return {"rows": 0, "files": 0}
    old = [s for s in t.snapshots() if s.snapshot_id != current.snapshot_id]
    other, data = _files(t, old)
    keep_other, keep_data = _files(t, [current])
    if old:
        t.maintenance.expire_snapshots().by_ids([s.snapshot_id for s in old]).commit()
    # Entries that the current manifests only mention as deleted are not in use any more.
    live = {f.file.file_path for f in t.scan().plan_files()}
    gone = ((set(data) | set(keep_data)) - live) | (other - keep_other)
    files = 0
    for path in gone:
        try:
            t.io.delete(path)
            files += 1
        except FileNotFoundError:  # an earlier run removed it
            pass
    return {"rows": rows, "files": files}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=2, help="Export events received in the last N days (default 2)")
    ap.add_argument("--all", action="store_true", help="Export every raw event")
    args = ap.parse_args()
    since = None if args.all else date.today() - timedelta(days=args.days)
    rows = read_rows(since)
    counts = export(rows)
    print(json.dumps({"rows": len(rows), "partitions": counts}, indent=1, default=str))


if __name__ == "__main__":
    main()
