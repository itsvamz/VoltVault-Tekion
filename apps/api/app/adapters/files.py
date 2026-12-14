"""Server-owned image storage, kept in the database.

Serverless instances do not share a filesystem, so photos live next to the records
that reference them: one `attachment_blob` record per image, dealer-scoped and keyed by
the SHA-256 of the original upload. Files written to data/uploads by earlier versions
are still served when no blob exists.
"""

import base64
import io
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageOps

from ..store import get, put

KIND = "attachment_blob"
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


class DatabaseImageStore:
    def __init__(self, legacy_root=LEGACY_ROOT):
        self.legacy_root = Path(legacy_root)

    def save(self, s, id, jpeg, dealer):
        _check(id)
        put(s, KIND, id, {"id": id, "jpeg": base64.b64encode(jpeg).decode()}, dealer)

    def _legacy(self, id):
        path = self.legacy_root / (id + ".jpg")
        return path if path.is_file() else None

    def load(self, s, id, dealer):
        """JPEG bytes, or None when neither a blob nor a legacy file exists."""
        _check(id)
        record = get(s, KIND, id, dealer)
        if record:
            return base64.b64decode(record["jpeg"])
        legacy = self._legacy(id)
        return legacy.read_bytes() if legacy else None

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


images = DatabaseImageStore()
