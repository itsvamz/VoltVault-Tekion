"""The Sources page says whether live public lookups are on."""

import time

import pytest
from fastapi.testclient import TestClient

from apps.api.app import main


@pytest.mark.parametrize("mode, says", [("live", "Live lookups on"), ("fixture", "DATA_MODE=live required")])
def test_the_public_data_status_matches_the_mode(monkeypatch, mode, says):
    monkeypatch.setenv("DATA_MODE", mode)
    c = TestClient(main.app)
    c.cookies.set("bt_session", main._sign_session({"dealer": "demo", "role": "manager", "expires_at": time.time() + 60}))
    body = c.get("/api/sources").json()
    assert body["mode"] == mode and says in body["sources"][0]["status"]
