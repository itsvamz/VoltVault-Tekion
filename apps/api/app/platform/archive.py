"""Nightly copy of raw events to object storage (TECH_PLAN "Layers and tools": raw
events copied nightly to S3).

OBJECT_STORE_URL
  unset          a local folder, data/object-store
  a path         that folder (file:// URLs too)
  s3://bucket/p  an S3-compatible bucket; OBJECT_STORE_ENDPOINT for non-AWS stores,
                 credentials from the usual AWS_* variables. Needs boto3, which is not in
                 the Vercel function: the copy runs from the worker
                 (pip install -r apps/api/requirements-platform.txt).

One JSON-lines file per dealer and day: raw_events/dealer=<id>/date=<YYYY-MM-DD>.jsonl.
A rerun overwrites the same key, so the copy is idempotent.
"""

import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text

from . import dealers
from .schema import as_iso, as_json, scoped

FIELDS = ("id", "source", "event_id", "type", "occurred_at", "received_at", "payload", "status", "attempts", "processed_at")


UTC = "T00:00:00+00:00"


def target():
    url = os.getenv("OBJECT_STORE_URL", "").strip() or "data/object-store"
    return url[len("file://"):] if url.startswith("file://") else url


def _write(key, body):
    url = target()
    if url.startswith("s3://"):
        import boto3  # noqa: PLC0415 - optional, worker-only dependency

        bucket, _, prefix = url[5:].partition("/")
        client = boto3.client("s3", endpoint_url=os.getenv("OBJECT_STORE_ENDPOINT") or None)
        full = f"{prefix.strip('/')}/{key}".lstrip("/")
        client.put_object(Bucket=bucket, Key=full, Body=body.encode())
        return f"s3://{bucket}/{full}"
    path = Path(url) / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return str(path)


def copy_day(dealer, day):
    """Copy one dealer's raw events received on `day` (YYYY-MM-DD). Returns (key, count)."""
    with scoped(dealer, write=False) as c:
        rows = c.execute(
            text(f"SELECT {', '.join(FIELDS)} FROM raw_events WHERE dealer_id=:d AND received_at >= :a AND received_at < :b ORDER BY received_at, id"),
            {"d": dealer, "a": day + UTC, "b": str(date.fromisoformat(day) + timedelta(days=1)) + UTC},
        ).all()
    lines = []
    for r in rows:
        item = dict(zip(FIELDS, (as_iso(x) for x in r)))
        item["payload"] = as_json(item["payload"])
        lines.append(json.dumps(dict(item, dealer_id=dealer), sort_keys=True))
    location = _write(f"raw_events/dealer={dealer}/date={day}.jsonl", "\n".join(lines) + ("\n" if lines else ""))
    return location, len(lines)


def nightly(at=None):
    """Copy yesterday (UTC) for every dealer that has not been copied for it yet."""
    at = at or datetime.now(timezone.utc)
    day = str((at - timedelta(days=1)).date())
    out = {}
    for d in dealers.all_dealers():
        if (d["last_archived_day"] or "") >= day:
            continue
        out[d["dealer_id"]] = copy_day(d["dealer_id"], day)
        dealers.update(d["dealer_id"], last_archived_day=day)
    return out
