"""Deployment readiness: database URLs, cold-start seeding, photos in the database,
public links behind Vercel, the admin reset and the health self-check."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from apps.api.app.main import app, _sign_session
from apps.api.app.store import DEMO_VEHICLES, engine, all_records, get, normalize_database_url
from apps.api.app.adapters.files import images

ROOT = Path(__file__).resolve().parents[3]
PRODUCTION = "https://volt-vault-tekion.vercel.app"


def client(role="manager", dealer="demo"):
    c = TestClient(app)
    if dealer == "demo":
        assert c.post("/api/session", json={"role": role}).status_code == 200
    else:
        c.cookies.set(
            "bt_session",
            _sign_session({"dealer": dealer, "role": role, "expires_at": time.time() + 3600}),
        )
    return c


def png(width=20, height=20, color="white", exif_orientation=None, fmt="PNG"):
    im = Image.new("RGB", (width, height), color)
    b = io.BytesIO()
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        im.save(b, format="JPEG", exif=exif)
    else:
        im.save(b, format=fmt)
    return b.getvalue()


# 1.1 PostgreSQL URLs and cold starts


@pytest.mark.parametrize(
    "given, expected",
    [
        ("postgres://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
        (
            "postgresql://u:p@h-pooler.neon.tech/db?sslmode=require&channel_binding=require",
            "postgresql+psycopg://u:p@h-pooler.neon.tech/db?sslmode=require&channel_binding=require",
        ),
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("sqlite:///./data/battery.db", "sqlite:///./data/battery.db"),
    ],
)
def test_database_url_uses_psycopg_and_keeps_query(given, expected):
    assert normalize_database_url(given) == expected


def _fresh_database():
    """A database nobody has touched: a new PostgreSQL schema when TEST_DATABASE_URL is
    set, otherwise a new SQLite file. Returns (url, cleanup)."""
    test_url = os.getenv("TEST_DATABASE_URL")
    if test_url:
        url = make_url(normalize_database_url(test_url))
        admin = create_engine(url)
        schema = "battery_race_" + uuid.uuid4().hex
        with admin.begin() as c:
            c.execute(text(f'CREATE SCHEMA "{schema}"'))

        def cleanup():
            with admin.begin() as c:
                c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            admin.dispose()

        fresh = url.update_query_dict({"options": "-csearch_path=" + schema})
        return fresh.render_as_string(hide_password=False), cleanup
    directory = tempfile.TemporaryDirectory(prefix="battery-race-")
    return "sqlite:///" + directory.name + "/race.db", directory.cleanup


def test_simultaneous_cold_starts_seed_a_fresh_database_once():
    url, cleanup = _fresh_database()
    try:
        env = dict(
            os.environ,
            DATABASE_URL=url,
            DEMO_MODE="true",
            DATA_MODE="fixture",
            ASSESSMENT_DATE="2026-11-16",
        )
        code = "import apps.api.app.main; print('ready')"
        processes = [
            subprocess.Popen(
                [sys.executable, "-c", code],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(3)
        ]
        for p in processes:
            out, err = p.communicate(timeout=120)
            assert p.returncode == 0, err
            assert "ready" in out
        check = create_engine(url)
        try:
            with check.connect() as c:
                count = lambda sql: c.execute(text(sql)).scalar()  # noqa: E731
                assert count("SELECT COUNT(*) FROM records WHERE kind='vehicle'") == DEMO_VEHICLES
                assert count("SELECT COUNT(*) FROM records WHERE kind='report'") == 6
                assert count("SELECT COUNT(*) FROM public_tokens") == 6
                assert count("SELECT COUNT(*) FROM records WHERE kind='dealer'") == 1
                versions = c.execute(text("SELECT version FROM schema_migrations")).scalars()
                assert sorted(versions) == [1, 2, 3]
        finally:
            check.dispose()
    finally:
        cleanup()


# 1.2 Photos in the database


def test_upload_is_normalised_stored_in_database_and_served_identically():
    c = client("technician")
    original = png(3200, 1200, "navy")
    r = c.post("/api/uploads", files={"file": ("screen.png", original, "image/png")})
    assert r.status_code == 200
    id = r.json()["id"]
    assert id == __import__("hashlib").sha256(original).hexdigest()

    with Session(engine) as fresh:
        stored = images.load(fresh, id, "demo")
        record = get(fresh, "attachment_blob", id, "demo")
    assert record and "jpeg" in record
    im = Image.open(io.BytesIO(stored))
    assert im.format == "JPEG" and im.mode == "RGB" and max(im.size) == 1600

    for _ in range(2):
        served = c.get(r.json()["url"])
        assert served.status_code == 200
        assert served.content == stored
        assert served.headers["content-type"] == "image/jpeg"
        assert served.headers["cache-control"] == "private, max-age=3600"


def test_upload_applies_exif_orientation():
    c = client("technician")
    # Orientation 6: stored landscape, displayed rotated 90 degrees (portrait).
    r = c.post(
        "/api/uploads",
        files={"file": ("phone.jpg", png(40, 20, "teal", exif_orientation=6), "image/jpeg")},
    )
    assert r.status_code == 200
    im = Image.open(io.BytesIO(c.get(r.json()["url"]).content))
    assert im.size == (20, 40)


def test_attachment_access_rules_and_validation_unchanged():
    c = client("technician")
    r = c.post("/api/uploads", files={"file": ("a.webp", png(30, 30, "red", fmt="WEBP"), "image/webp")})
    assert r.status_code == 200
    url = r.json()["url"]
    assert client("technician", dealer="other").get(url).status_code == 404
    assert client("sales").get(url).status_code == 403
    too_big = b"\x89PNG" + b"0" * (8 * 1024 * 1024)
    assert (
        c.post("/api/uploads", files={"file": ("big.png", too_big, "image/png")}).json()["detail"][
            "code"
        ]
        == "size"
    )
    gif = io.BytesIO()
    Image.new("RGB", (5, 5)).save(gif, format="GIF")
    assert (
        c.post("/api/uploads", files={"file": ("a.gif", gif.getvalue(), "image/gif")}).status_code
        == 422
    )
    # Another dealer uploading the same bytes gets its own blob, not access to ours.
    with Session(engine) as s:
        assert get(s, "attachment_blob", r.json()["id"], "other") is None


def test_legacy_upload_file_is_still_served(tmp_path, monkeypatch):
    from apps.api.app.store import put

    id = "a" * 64
    legacy = png(10, 10, "green", fmt="JPEG")
    (tmp_path / (id + ".jpg")).write_bytes(legacy)
    monkeypatch.setattr(images, "legacy_root", tmp_path)
    with Session(engine) as s:
        put(s, "attachment", id, {"id": id}, "demo")
        s.commit()
    served = client("manager").get(f"/api/attachments/{id}")
    assert served.status_code == 200 and served.content == legacy


def test_extraction_reads_a_temporary_copy_and_removes_it(monkeypatch):
    from apps.api.app.adapters import extraction

    c = client("technician")
    id = c.post("/api/uploads", files={"file": ("s.png", png(), "image/png")}).json()["id"]
    seen = {}

    def fake_extract(path):
        seen["path"] = Path(path)
        seen["bytes"] = Path(path).read_bytes()
        return {"status": "unavailable", "message": "test"}

    monkeypatch.setattr(extraction, "extract", fake_extract)
    assert c.post(f"/api/attachments/{id}/extract").status_code == 200
    with Session(engine) as s:
        assert seen["bytes"] == images.load(s, id, "demo")
    assert not seen["path"].exists()


# 1.3 Public links


def _published_token():
    with Session(engine) as s:
        return next(r["token"] for r in all_records(s, "report") if r["status"] == "published")


def _pdf_text(content):
    from pypdf import PdfReader

    return "".join(page.extract_text() for page in PdfReader(io.BytesIO(content)).pages)


def _pdf(headers, monkeypatch, base=None):
    if base is None:
        monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    else:
        monkeypatch.setenv("PUBLIC_BASE_URL", base)
    token = _published_token()
    r = TestClient(app).get(f"/api/public/reports/{token}/pdf", headers=headers)
    assert r.status_code == 200
    return token, r.content


def test_pdf_link_follows_vercel_forwarded_host(monkeypatch):
    headers = {"x-forwarded-proto": "https", "x-forwarded-host": "volt-vault-tekion.vercel.app"}
    token, content = _pdf(headers, monkeypatch)
    expected = f"{PRODUCTION}/r/{token}"
    assert expected.encode() in content
    assert PRODUCTION in _pdf_text(content).replace("\n", "")


def test_product_name_is_voltvault_in_pdf_and_api(monkeypatch):
    _, content = _pdf({}, monkeypatch)
    text = _pdf_text(content)
    assert "VoltVault · Tek-Qubit concept" in text and "Battery Timeline" not in text
    assert app.title == "VoltVault"


def test_preview_deployment_links_to_itself(monkeypatch):
    host = "volt-vault-tekion-git-semifinal-vamika-mendirattas-projects.vercel.app"
    token, content = _pdf({"x-forwarded-proto": "https", "x-forwarded-host": host}, monkeypatch)
    assert f"https://{host}/r/{token}".encode() in content


def test_forged_host_falls_back_to_production(monkeypatch):
    headers = {"x-forwarded-proto": "https", "x-forwarded-host": "evil.example"}
    token, content = _pdf(headers, monkeypatch)
    assert b"evil.example" not in content
    assert f"{PRODUCTION}/r/{token}".encode() in content
    # A forged Host header without forwarding headers is refused the same way.
    token, content = _pdf({"host": "evil.example"}, monkeypatch)
    assert b"evil.example" not in content


def test_configured_public_base_url_wins(monkeypatch):
    headers = {"x-forwarded-proto": "https", "x-forwarded-host": "volt-vault-tekion.vercel.app"}
    token, content = _pdf(headers, monkeypatch, base="http://192.168.1.20:5173/")
    assert f"http://192.168.1.20:5173/r/{token}".encode() in content


def test_qr_encodes_resolved_link(monkeypatch):
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    from apps.api.app import main

    seen = []
    real = main.qrcode.make
    monkeypatch.setattr(main.qrcode, "make", lambda data: seen.append(data) or real(data))
    token = _published_token()
    r = TestClient(app).get(
        f"/api/public/reports/{token}/qr",
        headers={"x-forwarded-proto": "https", "x-forwarded-host": "volt-vault-tekion.vercel.app"},
    )
    assert r.status_code == 200
    assert seen == [f"{PRODUCTION}/r/{token}"]


# 1.4 Admin reset


def _counts():
    with Session(engine) as s:
        return (
            len(all_records(s, "vehicle")),
            sorted(r["token"] for r in all_records(s, "report")),
            len(all_records(s, "reading")),
        )


def test_reset_is_hidden_without_admin_token(monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    r = TestClient(app).post("/api/admin/reset-demo", headers={"X-Admin-Token": "anything"})
    assert r.status_code == 404


def test_reset_refuses_wrong_or_missing_token_without_deleting(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "correct-" + uuid.uuid4().hex)
    before = _counts()
    c = TestClient(app)
    assert c.post("/api/admin/reset-demo").status_code == 403
    assert c.post("/api/admin/reset-demo", headers={"X-Admin-Token": "wrong"}).status_code == 403
    assert _counts() == before


def test_reset_restores_clean_fleet_with_same_report_tokens(monkeypatch):
    secret = "correct-" + uuid.uuid4().hex
    monkeypatch.setenv("ADMIN_TOKEN", secret)
    c = client("manager")
    seeded_tokens = _counts()[1]
    # Make the demo dirty: a new report and a photo.
    extra = c.post("/api/vehicles/1/reports", json={}).json()
    agent_run = c.post("/api/vehicles/sf-01/agent-appraisals").json()["id"]
    c.post("/api/uploads", files={"file": ("x.png", png(color="black"), "image/png")})
    other_dealer = client("technician", dealer="other")
    other_upload = other_dealer.post(
        "/api/uploads", files={"file": ("o.png", png(color="purple"), "image/png")}
    ).json()["url"]

    r = TestClient(app).post("/api/admin/reset-demo", headers={"X-Admin-Token": secret})
    assert r.status_code == 200
    assert r.json()["vehicles"] == DEMO_VEHICLES and r.json()["reports"] == 6

    vehicles, tokens, _ = _counts()
    assert vehicles == DEMO_VEHICLES
    assert len(tokens) == 6 and set(tokens) <= set(seeded_tokens)
    assert extra["token"] not in tokens
    from apps.api.app.agent import checkpoint, graph

    assert graph.view("demo", agent_run) is None
    with checkpoint.saver() as cp:
        assert cp.get_tuple({"configurable": {"thread_id": agent_run}}) is None
    with Session(engine) as s:
        assert not all_records(s, "attachment_blob", "demo")
        # Only the audit entries written by seeding the six reports remain.
        audit = all_records(s, "audit", "demo")
        assert len(audit) == 6 and {e["action"] for e in audit} == {"Report preview created"}
    # Other dealers are untouched.
    assert other_dealer.get(other_upload).status_code == 200
    # Seeded public links still resolve after the reset.
    assert TestClient(app).get(f"/api/public/reports/{tokens[0]}").status_code == 200


def test_remote_reset_script_needs_token(monkeypatch):
    env = {k: v for k, v in os.environ.items() if k != "ADMIN_TOKEN"}
    p = subprocess.run(
        [sys.executable, "scripts/reset_remote.py", "http://127.0.0.1:9"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert p.returncode != 0 and "ADMIN_TOKEN" in p.stderr


# 1.5 Health self-check


def test_health_reports_configuration_without_secrets(monkeypatch):
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "0123456789abcdef")
    monkeypatch.setenv("AI_API_KEY", "secret-key-value")
    body = TestClient(app).get("/api/health").json()
    assert set(body) == {
        "status",
        "as_of",
        "demo",
        "database",
        "persistent",
        "public_base_url",
        "data_mode",
        "ai",
        "commit",
    }
    assert body["database"] in ("sqlite", "postgresql")
    assert body["persistent"] is True
    assert body["public_base_url"] == PRODUCTION
    assert body["commit"] == "0123456"
    assert body["ai"] == {"vision": False, "chat": False}
    assert "secret-key-value" not in json.dumps(body)


def test_sqlite_on_vercel_is_reported_as_not_persistent():
    code = (
        "import json; from apps.api.app import store; "
        "print(json.dumps([store.DATABASE, store.PERSISTENT, store.database_url]))"
    )
    env = dict(os.environ, VERCEL="1")
    env.pop("DATABASE_URL", None)
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["sqlite", False, "sqlite:////tmp/battery.db"]


def test_ai_timeout_defaults_inside_vercel_function_limit(monkeypatch):
    from apps.api.app.adapters.vision_ai import timeout_seconds

    monkeypatch.delenv("AI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    assert timeout_seconds() == 25
    monkeypatch.setenv("AI_TIMEOUT_SECONDS", "40")
    assert timeout_seconds() == 40
    monkeypatch.delenv("VERCEL")
    monkeypatch.delenv("AI_TIMEOUT_SECONDS")
    assert timeout_seconds() == 90
