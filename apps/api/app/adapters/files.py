"""Server-owned image storage: in the database, or in a private Backblaze B2 bucket.

Serverless instances do not share a filesystem, so by default photos live next to the records
that reference them: one `attachment_blob` record per image, dealer-scoped and keyed by
the SHA-256 of the original upload. Files written to data/uploads by earlier versions
are still served when no blob exists.

With B2_PHOTOS=on a new photo goes to the bucket (objects.py) and its `attachment` record says
where. The bucket is private and the app hands out no link to it: the bytes always pass through
the signed-in route. A photo is kept in the database instead when the bucket cannot be reached
or would pass its limit, so an upload never fails because of it. Either copy is served whatever
the setting says, so switching back loses nothing.
"""

import base64
import hashlib
import io
import json
import logging
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageOps
from sqlalchemy import text

from .. import switches
from ..store import get, put
from . import objects

log = logging.getLogger("voltvault.photos")
KIND = "attachment_blob"
MIME = "image/jpeg"
MAX_SIDE = 1600
QUALITY = 85
LEGACY_ROOT = Path("data/uploads")


def _check(id):
    if not re.fullmatch(r"[a-f0-9]{64}", id):
        raise ValueError("Invalid attachment identity")


def normalize(image):
    """Upright RGB JPEG, longest side at most 1600 px. Raises on undecodable images."""
    image = ImageOps.exif_transpose(image)
    image = image.convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=QUALITY, optimize=True)
    return out.getvalue()


def object_prefix(dealer):
    """Where a dealer's photos are. The dealer is a hash, so a listing of the bucket names nobody."""
    return f"photos/{hashlib.sha256(dealer.encode()).hexdigest()[:16]}/"


def object_key(dealer, id):
    return f"{object_prefix(dealer)}{id}.jpg"


def bytes_stored(s):
    """How much every dealer's photos take up in the bucket, from their records."""
    rows = s.execute(text("SELECT payload FROM records WHERE kind='attachment' AND payload LIKE '%object_key%'")).scalars()
    return sum(json.loads(r).get("bytes") or 0 for r in rows)


def send(s, id, jpeg, dealer):
    """Put one photo in the bucket. Returns the fields for its record, or None if it was not sent."""
    used, limit = bytes_stored(s), objects.max_bytes()
    if used + len(jpeg) > limit:
        log.warning("Photo kept in the database: the bucket is at its limit (%d of %d bytes)", used, limit)
        return None
    key = object_key(dealer, id)
    try:
        objects.put(key, jpeg, MIME)
    except objects.Unavailable as e:
        log.warning("Photo kept in the database: %s", e)
        return None
    return {"object_key": key, "mime": MIME, "bytes": len(jpeg), "stored_sha256": hashlib.sha256(jpeg).hexdigest()}


def fetch(record):
    """A photo's bytes from the bucket, or None. Bytes that are not the ones sent are refused."""
    try:
        jpeg = objects.get(record["object_key"])
    except objects.Unavailable as e:
        log.warning("Photo not read from the bucket: %s", e)
        return None
    if jpeg is not None and hashlib.sha256(jpeg).hexdigest() != record.get("stored_sha256"):
        log.error("A photo in the bucket is not the one that was stored; it was not served")
        return None
    return jpeg


class ImageStore:
    def __init__(self, legacy_root=LEGACY_ROOT):
        self.legacy_root = Path(legacy_root)

    def save(self, s, id, jpeg, dealer):
        """Returns the fields to keep on the photo's `attachment` record."""
        _check(id)
        if switches.on("B2_PHOTOS") and objects.configured():
            stored = send(s, id, jpeg, dealer)
            if stored:
                return stored
        put(s, KIND, id, {"id": id, "jpeg": base64.b64encode(jpeg).decode()}, dealer)
        return {}

    def _legacy(self, id):
        path = self.legacy_root / (id + ".jpg")
        return path if path.is_file() else None

    def load(self, s, id, dealer):
        """JPEG bytes, or None when no copy exists."""
        _check(id)
        about = get(s, "attachment", id, dealer) or {} if objects.configured() else {}
        bucket = bool(about.get("object_key"))
        first = bucket and switches.on("B2_PHOTOS")
        jpeg = fetch(about) if first else None
        if jpeg is not None:
            return jpeg
        record = get(s, KIND, id, dealer)
        if record:
            return base64.b64decode(record["jpeg"])
        legacy = self._legacy(id)
        if legacy:
            return legacy.read_bytes()
        return fetch(about) if bucket and not first else None

    @contextmanager
    def local_file(self, s, id, dealer):
        """A temporary file path for subprocess readers (native OCR, Tesseract)."""
        jpeg = self.load(s, id, dealer)
        if jpeg is None:
            raise FileNotFoundError(id)
        handle = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        try:
            with handle:
                handle.write(jpeg)
            yield Path(handle.name)
        finally:
            try:
                os.unlink(handle.name)
            except FileNotFoundError:
                pass


images = ImageStore()
