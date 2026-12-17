"""Nightly copy of raw events to object storage (TECH_PLAN "Layers and tools": raw
events copied nightly to S3).

OBJECT_STORE_URL
  unset          a local folder, data/object-store
  a path         that folder (file:// URLs too)
  s3://bucket/p  an S3-compatible bucket; OBJECT_STORE_ENDPOINT for non-AWS stores,
                 credentials from the usual AWS_* variables. Needs boto3, which is not in
                 the Vercel function: the copy runs from the worker
                 (pip install -r apps/api/requirements-platform.txt).

  b2://prefix    the private B2 bucket of the B2_ settings (adapters/objects.py); no boto3

One JSON-lines file per dealer and day: raw_events/dealer=<id>/date=<YYYY-MM-DD>.jsonl.
A rerun overwrites the same key, so the copy is idempotent.
"""

import json
import os
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text

from ..adapters import objects
from . import dealers
from .schema import as_iso, as_json, scoped

FIELDS = ("id", "source", "event_id", "type", "occurred_at", "received_at", "payload", "status", "attempts", "processed_at")


UTC = "T00:00:00+00:00"


def target():
    url = os.getenv("OBJECT_STORE_URL", "").strip() or "data/object-store"
    return url[len("file://"):] if url.startswith("file://") else url


def _s3(url, key):
    import boto3  # noqa: PLC0415 - optional, worker-only dependency

    bucket, _, prefix = url[5:].partition("/")
    client = boto3.client("s3", endpoint_url=os.getenv("OBJECT_STORE_ENDPOINT") or None)
    return client, bucket, f"{prefix.strip('/')}/{key}".lstrip("/")


def _b2(url, key):
    return f"{url[5:].strip('/')}/{key}".lstrip("/")


def _folder(dealer):
    return f"raw_events/dealer={dealer}/"


def _read(key):
    """What was written for a key, or None."""
    url = target()
    if url.startswith("s3://"):
        client, bucket, full = _s3(url, key)
        try:
            return client.get_object(Bucket=bucket, Key=full)["Body"].read().decode()
        except client.exceptions.NoSuchKey:
            return None
    if url.startswith("b2://"):
        body = objects.get(_b2(url, key))
        return None if body is None else body.decode()
    path = Path(url) / key
    return path.read_text() if path.is_file() else None


def forget(dealer):
    """Delete a dealer's copies, every version of them. Returns how many files there were."""
    url, folder = target(), _folder(dealer)
    if url.startswith("s3://"):
        client, bucket, full = _s3(url, folder)
        pages = client.get_paginator("list_object_versions").paginate(Bucket=bucket, Prefix=full)
        found = [{"Key": x["Key"], "VersionId": x["VersionId"]} for page in pages for kind in ("Versions", "DeleteMarkers") for x in page.get(kind, [])]
        for x in found:
            client.delete_object(Bucket=bucket, **x)
        return len({x["Key"] for x in found})
    if url.startswith("b2://"):
        return objects.delete(_b2(url, folder))
    path = Path(url) / folder
    count = len(list(path.glob("*.jsonl")))
    shutil.rmtree(path, ignore_errors=True)
    return count


def files(dealer):
    """How many of a dealer's copies there are."""
    url, folder = target(), _folder(dealer)
    if url.startswith("s3://"):
        client, bucket, full = _s3(url, folder)
        return sum(len(p.get("Versions", [])) for p in client.get_paginator("list_object_versions").paginate(Bucket=bucket, Prefix=full))
    if url.startswith("b2://"):
        return len(objects.versions(_b2(url, folder)))
    return len(list((Path(url) / folder).glob("*.jsonl")))


def _write(key, body):
    url = target()
    if url.startswith("b2://"):
        objects.put(_b2(url, key), body.encode(), "application/x-ndjson")
        return f"b2://{_b2(url, key)}"
    if url.startswith("s3://"):
        client, bucket, full = _s3(url, key)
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
    location = _write(f"{_folder(dealer)}date={day}.jsonl", "\n".join(lines) + ("\n" if lines else ""))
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
