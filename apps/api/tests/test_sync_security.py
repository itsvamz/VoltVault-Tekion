"""Regression checks for the imported serverless session and summary changes."""

import time
import pytest
from fastapi.testclient import TestClient
from apps.api.app.main import app, _sign_session
from apps.api.app.security import staff_summary


@pytest.mark.parametrize(
    "patch",
    [
        {"expires_at": None},
        {"expires_at": "tomorrow"},
        {"expires_at": float("nan")},
        {"expires_at": float("inf")},
        {"expires_at": True},
        {"role": "administrator"},
        {"dealer": None},
        {"dealer": ""},
    ],
)
def test_invalid_signed_session_claims_fail_closed(patch):
    client = TestClient(app)
    claims = dict(role="manager", dealer="demo", expires_at=time.time() + 3600)
    client.cookies.set("bt_session", _sign_session(dict(claims, **patch)))
    assert client.get("/api/vehicles/1").status_code == 401


def test_tampering_and_an_unconfigured_preview_origin_are_denied():
    client = TestClient(app)
    client.post("/api/session", json={"role": "manager"})
    response = client.post(
        "/api/vehicles/1/reports",
        headers={"Origin": "https://unrelated-vamika-mendirattas-projects.vercel.app"},
    )
    assert response.status_code == 403
    token = client.cookies.get("bt_session")
    client.cookies.clear()
    client.cookies.set("bt_session", token + "tampered")
    assert client.get("/api/vehicles/1").status_code == 401


def test_intake_baseline_does_not_leak_private_attachment_to_sales():
    payload = dict(
        vin="DEMO0000000000001",
        assessment={"last": None},
        baseline={"date": "2026-11-16", "value": 93, "attachment": "private-image-id"},
    )
    sales = staff_summary(payload, "sales")
    assert sales["baseline"] == {"date": "2026-11-16", "value": 93}
    assert "private-image-id" not in str(sales)
