"""Security headers: on every API reply, and the same list in vercel.json for pages and files."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.app.main import PRODUCTION_URL, app
from apps.api.app.security import HEADERS

VERCEL = json.loads((Path(__file__).resolve().parents[3] / "vercel.json").read_text())


@pytest.fixture
def client():
    return TestClient(app)


def policy(value):
    return {name: sources for name, *sources in (part.split() for part in value.split(";"))}


@pytest.mark.parametrize("method, path, status", [
    ("GET", "/api/health", 200), ("GET", "/api/session", 401), ("GET", "/api/vehicles", 401),
    ("GET", "/api/public/reports/unknown", 404), ("GET", "/no-such-page", 404),
])
def test_every_reply_has_each_header_once(client, method, path, status):
    r = client.request(method, path)
    assert r.status_code == status
    for name, value in HEADERS.items():
        assert r.headers.get_list(name) == [value]


def test_the_bulk_ingest_function_sends_them_too():
    pytest.importorskip("duckdb")
    from api.ingest.index import app as ingest

    r = TestClient(ingest).get("/no-such-page")
    assert r.status_code == 404 and all(r.headers.get_list(n) == [v] for n, v in HEADERS.items())


def test_a_cors_preflight_has_them_too(client):
    r = client.options("/api/health", headers={"Origin": PRODUCTION_URL, "Access-Control-Request-Method": "GET"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == PRODUCTION_URL
    assert r.headers["X-Frame-Options"] == "DENY"


def test_camera_and_microphone_stay_allowed_for_our_own_pages():
    allowed = HEADERS["Permissions-Policy"].split(", ")
    assert allowed == ["camera=(self)", "microphone=(self)", "geolocation=()", "payment=()"]


def test_the_content_policy_only_reports():
    assert "Content-Security-Policy" not in HEADERS
    p = policy(HEADERS["Content-Security-Policy-Report-Only"])
    assert "https://cdn.jsdelivr.net" in p["script-src"] and "blob:" in p["worker-src"]
    assert "https://huggingface.co" in p["connect-src"] and "'unsafe-eval'" not in p["script-src"]


def test_vercel_sends_the_same_headers_on_every_route():
    assert len(VERCEL["headers"]) == 1
    rule = VERCEL["headers"][0]
    assert set(rule) == {"source", "headers"} and rule["source"] == "/(.*)"
    assert all(set(h) == {"key", "value"} for h in rule["headers"])
    assert {h["key"]: h["value"] for h in rule["headers"]} == HEADERS and len(rule["headers"]) == len(HEADERS)
    assert set(VERCEL) == {"buildCommand", "outputDirectory", "functions", "rewrites", "headers"}
    assert [r["source"] for r in VERCEL["rewrites"]] == ["/api/ingest/(.*)", "/api/(.*)", "/(.*)"]
