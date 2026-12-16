"""Turn 10.3: JSON logs with request IDs, Prometheus metrics behind a token."""

import json
import logging
import re
import time

from fastapi.testclient import TestClient

from apps.api.app import main
from apps.api.app import observability as obs


def staff(role="manager", dealer="demo"):
    c = TestClient(main.app)
    c.cookies.set("bt_session", main._sign_session({"dealer": dealer, "role": role, "expires_at": time.time() + 3600}))
    return c


def test_every_response_carries_a_request_id_and_a_safe_caller_id_is_kept():
    c = TestClient(main.app)
    r = c.get("/api/health")
    assert len(r.headers["x-request-id"]) == 32
    assert c.get("/api/health", headers={"X-Request-ID": "trace-1234abcd"}).headers["x-request-id"] == "trace-1234abcd"
    evil = c.get("/api/health", headers={"X-Request-ID": "bad id\nwith newline"}).headers["x-request-id"]
    assert evil != "bad id\nwith newline" and len(evil) == 32


def test_log_lines_are_json_with_the_request_id():
    rec = logging.LogRecord("voltvault.http", logging.INFO, __file__, 1, "request", None, None)
    rec.path, rec.status, rec.duration_ms = "/api/vehicles", 200, 12.5
    token = obs.REQUEST_ID.set("req-12345678")
    try:
        line = json.loads(obs.JsonFormatter().format(rec))
    finally:
        obs.REQUEST_ID.reset(token)
    assert line["request_id"] == "req-12345678" and line["path"] == "/api/vehicles" and line["status"] == 200 and line["level"] == "info"


def test_metrics_need_the_token_and_expose_no_ids_in_route_labels(monkeypatch):
    obs.reset()
    monkeypatch.delenv("METRICS_TOKEN", raising=False)
    c = TestClient(main.app)
    assert c.get("/api/metrics").status_code == 404
    monkeypatch.setenv("METRICS_TOKEN", "m3trics")
    assert c.get("/api/metrics", headers={"Authorization": "Bearer nope"}).status_code == 404
    s = staff()
    vehicles = s.get("/api/vehicles").json()["items"]
    s.get(f"/api/vehicles/{vehicles[0]['id']}")
    body = c.get("/api/metrics", headers={"Authorization": "Bearer m3trics"})
    assert body.status_code == 200 and body.headers["content-type"].startswith("text/plain")
    text = body.text
    assert '# TYPE voltvault_http_request_seconds histogram' in text
    routes = set(re.findall(r'route="([^"]*)"', text))
    assert "/api/vehicles" in routes and "/api/metrics" not in routes
    assert all(re.fullmatch(r"/api(/public)?/[a-z-]*", r) for r in routes), routes  # no IDs or tokens as labels
    for model in ("H", "L", "P"):
        assert f'voltvault_model_seconds_count{{model="{model}"}}' in text


def test_render_is_valid_prometheus_text():
    obs.reset()
    obs.observe("voltvault_agent_run_seconds", 0.3)
    obs.observe("voltvault_agent_run_seconds", 12.0)
    text = obs.render([("voltvault_event_backlog", {"dealer": 'd"1'}, 4), ("voltvault_webhook_rejected_total", {"dealer": "d1"}, 2)])
    assert 'voltvault_agent_run_seconds_bucket{le="0.5"} 1' in text
    assert 'voltvault_agent_run_seconds_bucket{le="+Inf"} 2' in text and "voltvault_agent_run_seconds_sum 12.3" in text
    assert 'voltvault_event_backlog{dealer="d\\"1"} 4' in text
    assert "# TYPE voltvault_webhook_rejected_total counter" in text and "# TYPE voltvault_event_backlog gauge" in text
    assert obs.route_group("/api/public/reports/tok123/pdf") == "/api/public/reports"
    assert obs.route_group("/api/vehicles/abc/external/vpic") == "/api/vehicles"


def test_platform_gauges_report_backlog_delay_and_rejections():
    from datetime import datetime, timedelta, timezone

    from apps.api.app import store
    from apps.api.app.platform import dealers, governance, schema

    store.migrate()
    schema.migrate()
    dealer = "obs-" + __import__("uuid").uuid4().hex[:6]
    dealers.connect(dealer)
    try:
        dealers.bump_rejections(dealer)
        g = {(n, lab["dealer"]): v for n, lab, v in obs.platform_gauges(at=datetime.now(timezone.utc) + timedelta(seconds=1))}
        assert g[("voltvault_event_backlog", dealer)] == 0 and g[("voltvault_event_delay_seconds", dealer)] == 0.0
        assert g[("voltvault_outbox_backlog", dealer)] == 0 and g[("voltvault_webhook_rejected_total", dealer)] == 1
    finally:
        governance.delete_dealer(dealer, "test")


def test_alert_rules_use_real_metrics_and_real_runbook_sections():
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[3]
    rules = yaml.safe_load((root / "deploy/monitoring/alerts.yml").read_text())["groups"][0]["rules"]
    runbook = (root / "docs/runbook.md").read_text()
    anchors = {re.sub(r"[^a-z0-9 _-]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^## (.+)$", runbook, re.M)}
    for r in rules:
        names = set(re.findall(r"voltvault_[a-z_]+", r["expr"]))
        base = {re.sub(r"_(bucket|count|sum)$", "", n) for n in names}
        assert base <= set(obs.HELP), (r["alert"], base - set(obs.HELP))
        assert r["annotations"]["runbook"].split("#")[1] in anchors, r["alert"]
    assert {r["alert"] for r in rules} >= {"VoltVaultEventDelay", "VoltVaultOutboxBacklog", "VoltVaultSlowAppraisal"}
