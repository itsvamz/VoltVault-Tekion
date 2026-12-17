"""Nightly encrypted database backup in the private bucket, and its restore (FULL_PLAN step 12).

    BACKUPS=on                 otherwise the nightly job does nothing
    BACKUP_KEY                 64 hex characters (openssl rand -hex 32). Keep it apart from the B2
                               key, in the password manager: without it no backup can be read
    BACKUP_KEEP_DAYS=30        older ones are removed, never the newest
    PG_DUMP, PG_RESTORE        commands, when they are not on the PATH (docs/runbook.md)

The dump is encrypted here, before it is sent (AES-256-GCM in numbered chunks, so a changed, cut or
reordered file is refused). Each upload is read back and checked. Runs from the worker machine: it
needs pg_dump and `cryptography` (apps/api/requirements-platform.txt), never the Vercel function.
"""

import hashlib
import os
import re
import shlex
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from .. import switches
from ..adapters import objects
from . import roles

PREFIX = "backups/"
MAGIC = b"VOLTVAULT1\n"
CHUNK = 1 << 20
NAME = "%Y-%m-%dT%H-%M-%SZ"


class Failed(Exception):
    """The backup or restore did not finish. The message names no address or key."""


def _key():
    value = os.getenv("BACKUP_KEY", "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise Failed("BACKUP_KEY must be 64 hex characters (openssl rand -hex 32)")
    return bytes.fromhex(value)


def encrypt(data, key):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt, box = os.urandom(8), AESGCM(key)
    chunks = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [b""]
    out = [MAGIC, salt]
    for n, chunk in enumerate(chunks):
        last = b"end" if n == len(chunks) - 1 else b"more"
        out.append(box.encrypt(salt + n.to_bytes(4, "big"), chunk, MAGIC + last))
    return b"".join(out)


def decrypt(data, key):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not data.startswith(MAGIC):
        raise Failed("This is not a VoltVault backup")
    salt, body, box, out = data[len(MAGIC):len(MAGIC) + 8], data[len(MAGIC) + 8:], AESGCM(key), []
    size = CHUNK + 16
    chunks = [body[i:i + size] for i in range(0, len(body), size)]
    try:
        for n, chunk in enumerate(chunks):
            last = b"end" if n == len(chunks) - 1 else b"more"
            out.append(box.decrypt(salt + n.to_bytes(4, "big"), chunk, MAGIC + last))
    except InvalidTag:
        raise Failed("The backup was changed, is incomplete, or BACKUP_KEY is not the one it was made with") from None
    if not out:
        raise Failed("The backup is incomplete")
    return b"".join(out)


def _postgres(tool, url, arguments, **kw):
    """Run pg_dump or pg_restore. The password goes in the environment, not on the command line."""
    url = make_url(url)
    if not url.drivername.startswith("postgres"):
        raise Failed("Backups need a PostgreSQL database")
    address = url.set(drivername="postgresql", password=None).render_as_string(hide_password=False)
    command = shlex.split(os.getenv(tool.upper(), "").strip() or tool)
    try:
        r = subprocess.run([*command, "--dbname", address, *arguments], env=dict(os.environ, PGPASSWORD=url.password or ""), stderr=subprocess.PIPE, **kw)
    except OSError as e:
        raise Failed(f"{tool} could not be started ({type(e).__name__})") from None
    if r.returncode:
        message = r.stderr.decode(errors="replace").replace(url.host or "\0", "<host>")
        raise Failed(f"{tool} failed: {message.strip()[-400:]}")


def nightly(url, at=None):
    """Dump, encrypt, upload, read back, then remove the old ones. None when BACKUPS is off."""
    if not switches.on("BACKUPS"):
        return None
    if not objects.configured():
        raise Failed("Set " + ", ".join(objects.NEEDED) + " first")
    key, at = _key(), at or datetime.now(timezone.utc)
    with tempfile.TemporaryFile() as f:
        _postgres("pg_dump", url, ["--format=custom", "--no-owner"], stdout=f)
        f.seek(0)
        dump = f.read()
    sealed = encrypt(dump, key)
    used = sum(size for _, _, size in objects.versions(""))
    if used + len(sealed) > objects.max_bytes():
        raise Failed(f"The bucket would pass its limit ({used + len(sealed)} of {objects.max_bytes()} bytes). Nothing was uploaded or removed")
    name = PREFIX + at.strftime(NAME) + ".vvb"
    objects.put(name, sealed, "application/octet-stream")
    if decrypt(objects.get(name) or b"", key) != dump:
        raise Failed("The backup could not be read back")
    return {"backup": name, "bytes": len(sealed), "sha256": hashlib.sha256(sealed).hexdigest(), "removed": _prune(at, name)}


def _made(name):
    return datetime.strptime(Path(name).stem, NAME).replace(tzinfo=timezone.utc)


def keep_days():
    return max(1, int(os.getenv("BACKUP_KEEP_DAYS", "").strip() or 30))


def names():
    return sorted({k for k, _, _ in objects.versions(PREFIX)})


def _prune(at, newest):
    old = [n for n in names() if n != newest and _made(n) < at - timedelta(days=keep_days())]
    for n in old:
        objects.delete(n)
    return len(old)


def last_expires():
    """The day by which every backup that exists now is gone. None without backups."""
    found = names()
    return str((_made(found[-1]) + timedelta(days=keep_days() + 1)).date()) if found else None


def restore(name, url):
    """Put a backup into an empty database. Refuses one that already has tables."""
    key = _key()
    eng = create_engine(make_url(url).set(drivername="postgresql+psycopg"))
    try:
        with eng.begin() as c:
            if c.execute(text("SELECT COUNT(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')")).scalar():
                raise Failed("The target database is not empty. Restore into a new one")
            sealed = objects.get(name)
            if sealed is None:
                raise Failed("There is no such backup")
            dump = decrypt(sealed, key)
            roles.create_missing(c)  # the dump grants rights to them
        with tempfile.TemporaryFile() as f:
            f.write(dump)
            f.seek(0)
            _postgres("pg_restore", url, ["--no-owner", "--exit-on-error", "--single-transaction"], stdin=f, stdout=subprocess.DEVNULL)
        with eng.connect() as c:
            return {"restored": name, "records": c.execute(text("SELECT COUNT(*) FROM records")).scalar()}
    finally:
        eng.dispose()
