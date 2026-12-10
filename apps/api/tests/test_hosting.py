import pytest

from apps.api.app.hosting import database_connection_url, public_origin


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_managed_url_preserves_encoded_credentials_and_tls(monkeypatch, scheme):
    monkeypatch.setenv("VERCEL", "1")
    suffix = "demo:example%40value@db.invalid:5432/demo?sslmode=require"
    monkeypatch.setenv("DATABASE_URL", scheme + "://" + suffix)
    assert database_connection_url() == "postgresql+psycopg://" + suffix


@pytest.mark.parametrize(
    "value",
    [
        "",
        "http://demo.example",
        "https://localhost",
        "https://[::1]",
        "https://demo.example/r/token",
        "https://staff:private@demo.example",
    ],
)
def test_hosted_reports_require_a_public_https_origin(monkeypatch, value):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("PUBLIC_BASE_URL", value)
    with pytest.raises(RuntimeError, match="PUBLIC_BASE_URL"):
        public_origin()


def test_public_origin_matches_buyer_url(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://demo.example/")
    assert public_origin() == "https://demo.example"
