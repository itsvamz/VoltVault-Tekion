"""A private S3-compatible bucket (Backblaze B2, or MinIO on a laptop), over signed HTTPS.

Plain httpx with AWS Signature Version 4, so the Vercel function needs no boto3. Settings:

  B2_ENDPOINT         https://s3.<region>.backblazeb2.com
  B2_REGION           read from the endpoint when unset
  B2_BUCKET           a private bucket
  B2_KEY_ID           a key limited to that bucket
  B2_APPLICATION_KEY
  B2_MAX_BYTES        uploads stop here; default 1,000,000,000 (the app's share of the free plan)

Errors name the status, never the key, the address or the object.
"""

import hashlib
import hmac
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

import httpx

NEEDED = ("B2_ENDPOINT", "B2_BUCKET", "B2_KEY_ID", "B2_APPLICATION_KEY")
TIMEOUT = 10
DEFAULT_MAX_BYTES = 1_000_000_000


class Unavailable(Exception):
    """The bucket refused or could not be reached."""


def configured():
    return all(os.getenv(n, "").strip() for n in NEEDED)


def max_bytes():
    return int(os.getenv("B2_MAX_BYTES", "").strip() or DEFAULT_MAX_BYTES)


def region(host):
    found = re.fullmatch(r"s3\.([a-z0-9-]+)\.backblazeb2\.com", host)
    return os.getenv("B2_REGION", "").strip() or (found.group(1) if found else "us-east-1")


def signed_headers(method, url, body, key_id, secret, region, at=None, extra=None):
    """Headers for one request (AWS Signature Version 4, service s3)."""
    parts = urlsplit(url)
    stamp = (at or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    digest = hashlib.sha256(body).hexdigest()
    headers = {"host": parts.netloc, "x-amz-content-sha256": digest, "x-amz-date": stamp, **{k.lower(): v for k, v in (extra or {}).items()}}
    names = ";".join(sorted(headers))
    request = "\n".join([method, parts.path, parts.query, *(f"{k}:{headers[k].strip()}" for k in sorted(headers)), "", names, digest])
    scope = f"{stamp[:8]}/{region}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(request.encode()).hexdigest()])
    key = ("AWS4" + secret).encode()
    for part in (*scope.split("/"), to_sign):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    return {**headers, "authorization": f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, SignedHeaders={names}, Signature={key.hex()}"}


def _client():
    return httpx.Client(timeout=TIMEOUT)


def _send(method, key, body=b"", extra=None, query=None):
    endpoint, bucket, key_id, secret = (os.getenv(n, "").strip() for n in NEEDED)
    url = f"{endpoint.rstrip('/')}/{bucket}" + (f"/{quote(key, safe='/-_.~')}" if key else "")
    if query:  # the signature needs the names in order
        url += "?" + "&".join(f"{quote(k, safe='-_.~')}={quote(str(v), safe='-_.~')}" for k, v in sorted(query.items()))
    parts = urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
        raise Unavailable("B2_ENDPOINT must start with https://")
    try:
        with _client() as c:
            return c.request(method, url, content=body, headers=signed_headers(method, url, body, key_id, secret, region(parts.hostname), extra=extra))
    except httpx.HTTPError as e:
        raise Unavailable(f"the bucket could not be reached ({type(e).__name__})") from None


def put(key, body, mime):
    r = _send("PUT", key, body, {"content-type": mime})
    if r.status_code != 200:
        raise Unavailable(f"the bucket refused the upload ({r.status_code})")


def get(key):
    """The object's bytes, or None when it is not there."""
    r = _send("GET", key)
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise Unavailable(f"the bucket refused the download ({r.status_code})")
    return r.content


def versions(prefix):
    """Every stored version under a prefix: [(key, version id, bytes)]. B2 keeps the old versions
    of an object that was replaced or deleted, so these are what a deletion must remove."""
    out, marker = [], {}
    while True:
        r = _send("GET", "", query={"versions": "", "prefix": prefix, "max-keys": 1000, **marker})
        if r.status_code != 200:
            raise Unavailable(f"the bucket refused the listing ({r.status_code})")
        page = ET.fromstring(r.content)  # noqa: S314 - our own bucket's answer over HTTPS
        for x in page:
            kind = x.tag.rpartition("}")[2]
            if kind in ("Version", "DeleteMarker"):
                f = {c.tag.rpartition("}")[2]: c.text for c in x}
                out.append((f["Key"], f.get("VersionId") or "null", int(f.get("Size") or 0)))
        f = {x.tag.rpartition("}")[2]: x.text for x in page}
        if f.get("IsTruncated") != "true":
            return out
        marker = {"key-marker": f["NextKeyMarker"], "version-id-marker": f.get("NextVersionIdMarker") or ""}


def delete(prefix):
    """Remove every version under a prefix for good. Returns how many objects there were."""
    found = versions(prefix)
    for key, version, _ in found:
        r = _send("DELETE", key, query={"versionId": version})
        if r.status_code not in (200, 204, 404):
            raise Unavailable(f"the bucket refused a deletion ({r.status_code})")
    return len({key for key, _, _ in found})
