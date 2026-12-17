"""Backfill and nightly reconcile: page APC's list APIs for records changed since the last
cursor (TECH_PLAN "Load on Tekion").

- Each resource keeps a modified-since cursor per dealer; a pull asks only for what
  changed since then. Records on the cursor boundary come back again and are dropped by
  the event-id check, so nothing is lost and nothing is applied twice.
- 429 responses are honoured: the puller sleeps for Retry-After, then retries the same
  page. It never runs faster than the server allows.
- A 403 dealer_disabled response switches the dealer off locally and stops the pull.
- Scheduled pulls run off-peak in the dealer's own time zone (02:00-05:00 local), at
  most once per 20 hours. The first pull is the backfill.
"""

import os
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from ..store import now
from . import apc, dealers
from .receiver import ingest
from .schema import scoped

OFF_PEAK = (2, 5)  # local hours [start, end)
MIN_INTERVAL = timedelta(hours=20)
MAX_429_RETRIES = 8


class Disabled(Exception):
    pass


def due(dealer_row, at=None):
    """Whether a scheduled reconcile should run now for this dealer."""
    if not dealer_row["enabled"]:
        return False
    at = at or datetime.now(timezone.utc)
    local = at.astimezone(ZoneInfo(dealer_row["timezone"]))
    if not OFF_PEAK[0] <= local.hour < OFF_PEAK[1]:
        return False
    last = dealer_row.get("last_reconcile_at")
    return not last or at - datetime.fromisoformat(last) >= MIN_INTERVAL


def _token(client, base):
    r = client.post(
        base + (os.getenv("TEKION_APC_TOKEN_PATH", "").strip() or apc.TOKEN_PATH),
        data={"grant_type": "client_credentials", "client_id": os.getenv("TEKION_APC_CLIENT_ID", ""), "client_secret": os.getenv("TEKION_APC_CLIENT_SECRET", "")},
    )
    r.raise_for_status()
    return r.json()["access_token"]


def _get(client, url, params, headers, sleep, waits):
    for _ in range(MAX_429_RETRIES + 1):
        r = client.get(url, params=params, headers=headers)
        if r.status_code == 429:
            wait = float(r.headers.get("Retry-After") or 1)
            waits.append(wait)
            sleep(wait)
            continue
        if r.status_code == 403:
            try:
                code = (r.json().get("detail") or {}).get("code")
            except ValueError:
                code = None
            if code == apc.DISABLED_CODE:
                raise Disabled()
        r.raise_for_status()
        return r.json()
    raise httpx.HTTPError("Rate limited too many times")


def pull(dealer, client=None, sleep=time.sleep, page_size=50, drain=True):
    """Pull every resource changed since the dealer's cursors. Returns counts."""
    from .worker import drain as drain_events

    d = dealers.get(dealer)
    if not d or not d["enabled"]:
        return {"skipped": "dealer disabled or not connected"}
    base = os.getenv("TEKION_APC_BASE_URL", "").strip().rstrip("/")
    if not base:
        return {"skipped": "TEKION_APC_BASE_URL is not set"}
    own = client is None
    client = client or httpx.Client(timeout=20)
    cursors = dict(d["cursors"])
    stats = {"requests": 0, "stored": 0, "duplicates": 0, "dropped_non_ev": 0, "waits": []}
    try:
        headers = {"Authorization": "Bearer " + _token(client, base)}
        for resource, path in apc.RESOURCE_PATHS.items():
            since, cursor, newest = cursors.get(resource), None, cursors.get(resource)
            kind = apc.EVENT_TYPES[apc.RESOURCE_EVENT[resource]]
            while True:
                params = {"limit": page_size}
                if since:
                    params["modified_since"] = since
                if cursor:
                    params["cursor"] = cursor
                body = _get(client, base + path.format(dealer=dealer), params, headers, sleep, stats["waits"])
                stats["requests"] += 1
                with scoped(dealer, write=False) as c:
                    for item in body.get("items", []):
                        modified = item.get("modifiedTime")
                        newest = max(filter(None, [newest, modified]), default=None)
                        if apc.keeps(kind, item) is False:
                            stats["dropped_non_ev"] += 1
                            continue
                        event_id = f"pull:{resource}:{item.get(apc.RECORD_ID[resource])}:{modified}"
                        payload = {"data": apc.strip_pii(item), "synthetic": bool(item.get("synthetic"))}
                        if ingest(c, dealer, "apc", event_id, apc.RESOURCE_EVENT[resource], modified, payload):
                            stats["stored"] += 1
                        else:
                            stats["duplicates"] += 1
                if stats["stored"]:
                    from . import queue

                    queue.backend().publish(dealer, f"pull:{resource}")
                cursor = body.get("next_cursor")
                if not cursor:
                    break
            if newest:
                cursors[resource] = newest
    except Disabled:
        dealers.set_enabled(dealer, False)
        stats["stopped"] = "dealer disabled VoltVault in APC"
        return stats
    finally:
        if own:
            client.close()
    dealers.update(dealer, cursors=cursors, last_reconcile_at=now())
    if drain:
        stats["drained"] = drain_events(dealer)
    return stats


def run_due(at=None, client=None, sleep=time.sleep):
    """Scheduled reconcile for every dealer whose off-peak window is open."""
    out = {}
    for d in dealers.all_dealers():
        if d["dealer_id"] != dealers.SANDBOX_DEALER and due(d, at):  # the page's own synthetic dealer is not in APC
            out[d["dealer_id"]] = pull(d["dealer_id"], client=client, sleep=sleep)
    return out
