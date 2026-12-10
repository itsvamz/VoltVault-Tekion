"""Dealer-scoped JPEG storage with read compatibility for earlier local uploads."""

import io
import os
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import text


def legacy_path(image_id):
    if not re.fullmatch(r"[a-f0-9]{64}", image_id):
        raise ValueError("Invalid attachment identity")
    return Path(os.getenv("UPLOAD_ROOT") or "data/uploads") / (image_id + ".jpg")


def store_bytes(session, dealer, image_id, content):
    session.execute(
        text(
            "INSERT INTO attachment_images (dealer, id, jpeg) VALUES (:dealer, :id, :jpeg) "
            "ON CONFLICT(dealer, id) DO NOTHING"
        ),
        {"dealer": dealer, "id": image_id, "jpeg": content},
    )


def save(session, dealer, image_id, image):
    encoded = io.BytesIO()
    image.save(encoded, format="JPEG")
    store_bytes(session, dealer, image_id, encoded.getvalue())


def read(session, dealer, record):
    """Caller has already retrieved the private metadata in this dealer's scope."""
    image_id = record["id"]
    content = session.execute(
        text("SELECT jpeg FROM attachment_images WHERE dealer=:dealer AND id=:id"),
        {"dealer": dealer, "id": image_id},
    ).scalar_one_or_none()
    if content is not None:
        return bytes(content)
    if record.get("storage") == "database":
        raise FileNotFoundError(image_id)
    return legacy_path(image_id).read_bytes()


@contextmanager
def analysis_path(content):
    with TemporaryDirectory(prefix="voltvault-ocr-") as directory:
        path = Path(directory) / "evidence.jpg"
        path.write_bytes(content)
        yield path
