"""Connection and report-origin settings shared by local and hosted entry points."""

import os
from ipaddress import ip_address
from urllib.parse import urlsplit


def database_connection_url():
    hosted = os.getenv("VERCEL") == "1"
    value = os.getenv("DATABASE_URL", "" if hosted else "sqlite:///./data/battery.db").strip()
    scheme, sep, rest = value.partition("://")
    if scheme in {"postgres", "postgresql"} and sep:
        return "postgresql+psycopg://" + rest
    if hosted and (not sep or scheme != "postgresql+psycopg"):
        raise RuntimeError("Serverless deployment requires a durable PostgreSQL DATABASE_URL")
    return value


def public_origin():
    value = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if os.getenv("VERCEL") != "1":
        return value or "http://localhost:5173"
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        port = parsed.port
        try:
            loopback = ip_address(host).is_loopback
        except ValueError:
            loopback = host.rstrip(".").lower().split(".")[-1] == "localhost"
        if (
            parsed.scheme == "https"
            and host
            and not loopback
            and parsed.username is None
            and not (parsed.path or parsed.query or parsed.fragment)
            and (port is None or port > 0)
            and not any(c.isspace() or c == "\\" for c in value)
        ):
            return value
    except ValueError:
        pass
    raise RuntimeError("Set PUBLIC_BASE_URL to the HTTPS origin buyers use to open reports")
