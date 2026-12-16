"""Structured logs, request IDs and Prometheus metrics (TECH_PLAN "Observability"; Turn 10.3).

- Logs: one JSON object per line (LOG_FORMAT=plain for local reading), each carrying the
  request ID of the request that wrote it. The ID comes from X-Request-ID when the caller
  sends a safe one, else a new one, and is returned in the X-Request-ID response header.
- Metrics: kept in process memory and served at /api/metrics in the Prometheus text
  format, behind METRICS_TOKEN. On Vercel each function instance keeps its own counts,
  so request and latency histograms there are per instance; the backlog and delay gauges
  are read from the database on each scrape and are exact.
Pure Python: no client library, so nothing is added to the Vercel function.
"""

import contextvars
import json
import logging
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

REQUEST_ID = contextvars.ContextVar("request_id", default=None)
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0)


def request_id(header=None):
    """The caller's X-Request-ID when it is safe to log, else a new one."""
    return header if header and _SAFE_ID.match(header) else uuid.uuid4().hex


class JsonFormatter(logging.Formatter):
    def format(self, record):
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        rid = REQUEST_ID.get()
        if rid:
            out["request_id"] = rid
        for key in ("method", "path", "status", "duration_ms"):
            if hasattr(record, key):
                out[key] = getattr(record, key)
        if record.exc_info:
            out["error"] = self.formatException(record.exc_info).splitlines()[-1]
        return json.dumps(out, separators=(",", ":"))


def configure_logging():
    """Idempotent: one handler on the voltvault logger tree."""
    root = logging.getLogger("voltvault")
    if any(getattr(h, "_voltvault", False) for h in root.handlers):
        return root
    handler = logging.StreamHandler()
    handler._voltvault = True
    if os.getenv("LOG_FORMAT", "json").lower() != "plain":
        handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    return root


# --- metrics -------------------------------------------------------------------------------

_LOCK = threading.Lock()
_HIST = {}  # (name, labels tuple) -> [bucket counts..., count, sum]
_COUNT = {}  # (name, labels tuple) -> value
HELP = {
    "voltvault_http_request_seconds": "API request time by route group and status class",
    "voltvault_model_seconds": "Time spent in each model per appraisal view",
    "voltvault_agent_run_seconds": "Agent appraisal run time from start to the manager step",
    "voltvault_event_delay_seconds": "Age of the oldest unprocessed raw event, per dealer",
    "voltvault_event_backlog": "Raw events waiting or being processed, per dealer",
    "voltvault_outbox_backlog": "Write-backs waiting or failed, per dealer",
    "voltvault_outbox_retries": "Write-backs that needed more than one attempt, per dealer",
    "voltvault_webhook_rejected_total": "Webhook requests rejected for a bad signature or timestamp, per dealer",
}


def _key(name, labels):
    return name, tuple(sorted(labels.items()))


def observe(name, seconds, **labels):
    with _LOCK:
        h = _HIST.setdefault(_key(name, labels), [0] * (len(BUCKETS) + 2))
        for i, b in enumerate(BUCKETS):
            if seconds <= b:
                h[i] += 1
        h[-2] += 1
        h[-1] += seconds


def count(name, value=1, **labels):
    with _LOCK:
        k = _key(name, labels)
        _COUNT[k] = _COUNT.get(k, 0) + value


@contextmanager
def timed(name, **labels):
    t = time.perf_counter()
    try:
        yield
    finally:
        observe(name, time.perf_counter() - t, **labels)


def reset():
    with _LOCK:
        _HIST.clear()
        _COUNT.clear()


def _labels(items, extra=()):
    pairs = list(items) + list(extra)
    if not pairs:
        return ""
    esc = lambda v: str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")  # noqa: E731
    return "{" + ",".join(f'{k}="{esc(v)}"' for k, v in pairs) + "}"


def render(gauges=()):
    """Prometheus text format. gauges: (name, labels dict, value) read at scrape time."""
    lines, seen = [], set()

    def head(name, kind):
        if name not in seen:
            seen.add(name)
            lines.append(f"# HELP {name} {HELP.get(name, name)}")
            lines.append(f"# TYPE {name} {kind}")

    with _LOCK:
        hist = sorted(_HIST.items())
        counters = sorted(_COUNT.items())
    for (name, labels), h in hist:
        head(name, "histogram")
        for i, b in enumerate(BUCKETS):
            lines.append(f"{name}_bucket{_labels(labels, [('le', b)])} {h[i]}")
        lines.append(f"{name}_bucket{_labels(labels, [('le', '+Inf')])} {h[-2]}")
        lines.append(f"{name}_count{_labels(labels)} {h[-2]}")
        lines.append(f"{name}_sum{_labels(labels)} {round(h[-1], 6)}")
    for (name, labels), v in counters:
        head(name, "counter")
        lines.append(f"{name}{_labels(labels)} {v}")
    for name, labels, value in gauges:
        head(name, "counter" if name.endswith("_total") else "gauge")
        lines.append(f"{name}{_labels(sorted(labels.items()))} {value}")
    return "\n".join(lines) + "\n"


def route_group(path):
    """A low-cardinality route label: IDs and tokens never become label values."""
    parts = [p for p in path.split("/") if p][:3]
    if len(parts) >= 2 and parts[1] == "public":
        return "/api/public/" + (parts[2] if len(parts) > 2 else "")
    return "/" + "/".join(parts[:2]) if parts else "/"


def platform_gauges(at=None):
    """Per-dealer gauges read from the database at scrape time (no side effects: alerts
    are raised by the worker's status pass, not by a scrape)."""
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from .platform import dealers, outbox
    from .platform.schema import scoped
    from .store import all_records, engine

    at = at or datetime.now(timezone.utc)
    out = []
    for d in dealers.all_dealers():
        dealer = d["dealer_id"]
        labels = {"dealer": dealer}
        with scoped(dealer, write=False) as c:
            backlog = c.execute(text("SELECT COUNT(*) FROM raw_events WHERE dealer_id=:d AND status IN ('pending', 'processing')"), {"d": dealer}).scalar()
            oldest = c.execute(text("SELECT MIN(received_at) FROM raw_events WHERE dealer_id=:d AND status IN ('pending', 'processing')"), {"d": dealer}).scalar()
        delay = 0.0
        if oldest:
            t = datetime.fromisoformat(str(oldest).replace("Z", "+00:00"))
            delay = max(0.0, (at - (t if t.tzinfo else t.replace(tzinfo=timezone.utc))).total_seconds())
        ob = outbox.backlog(dealer)
        with Session(engine) as s:
            retries = sum(1 for r in all_records(s, "tekion_outbox", dealer) if r.get("attempts", 0) > 1)
        out += [
            ("voltvault_event_delay_seconds", labels, round(delay, 3)),
            ("voltvault_event_backlog", labels, backlog),
            ("voltvault_outbox_backlog", labels, ob["waiting"] + ob["failed"]),
            ("voltvault_outbox_retries", labels, retries),
            ("voltvault_webhook_rejected_total", labels, d.get("rejected_signatures") or 0),
        ]
    return out
