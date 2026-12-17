"""Photos in a private bucket (FULL_PLAN step 9). A small signed store stands in for Backblaze;
the last test uses a real S3 server when B2_TEST_ENDPOINT names one (MinIO, docs/semifinal/DEPLOY.md)."""

import hashlib
import io
import os
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from apps.api.app import main, store
from apps.api.app.adapters import files, objects
from apps.api.app.store import engine
from scripts.platform import move_photos

KEY, SECRET = "test-key", "test-secret"


class Bucket:
    """Checks every signature, then stores, like the real service."""

    def __init__(self):
        self.kept, self.requests, self.down = {}, [], False

    def __call__(self, request):
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down")
        at = datetime.strptime(request.headers["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        extra = {"content-type": request.headers["content-type"]} if "content-type" in request.headers else None
        good = objects.signed_headers(request.method, str(request.url), request.content, KEY, SECRET, "us-west-004", at, extra)
        if request.headers.get("authorization") != good["authorization"]:
            return httpx.Response(403)
        if request.method == "PUT":
            self.kept[request.url.path] = request.content
            return httpx.Response(200)
        return httpx.Response(200, content=self.kept[request.url.path]) if request.url.path in self.kept else httpx.Response(404)


@pytest.fixture
def bucket(monkeypatch):
    fake = Bucket()
    for name, value in (("B2_ENDPOINT", "https://s3.us-west-004.backblazeb2.com"), ("B2_BUCKET", "private"), ("B2_KEY_ID", KEY), ("B2_APPLICATION_KEY", SECRET), ("B2_PHOTOS", "on")):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(objects, "_client", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    return fake


@pytest.fixture
def client():
    def clear():
        with Session(engine) as s:
            for dealer in store.dealers(s):
                for kind in ("attachment", files.KIND):
                    for r in store.all_records(s, kind, dealer):
                        store.delete(s, kind, r["id"], dealer)
            s.commit()

    clear()  # photos other tests left
    c = TestClient(main.app)
    c.post("/api/session", json={"role": "manager"})
    yield c
    clear()


def upload(c, colour):
    raw = io.BytesIO()
    Image.new("RGB", (60, 40), colour).save(raw, "PNG")
    r = c.post("/api/uploads", files={"file": ("photo.png", raw.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def record(kind, id):
    with Session(engine) as s:
        return store.get(s, kind, id)


def test_the_signature_matches_the_published_example():
    """AWS's own GET example for Signature Version 4, so this does not only agree with itself."""
    at = datetime(2013, 5, 24, tzinfo=timezone.utc)
    h = objects.signed_headers("GET", "https://examplebucket.s3.amazonaws.com/test.txt", b"", "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1", at, {"range": "bytes=0-9"})
    assert h["authorization"].endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")


def test_photos_stay_in_the_database_by_default(client, bucket, monkeypatch):
    monkeypatch.delenv("B2_PHOTOS")
    id = upload(client, "red")
    assert bucket.requests == [] and record(files.KIND, id)
    assert set(record("attachment", id)) == {"id", "created_at"}
    assert client.get(f"/api/attachments/{id}").status_code == 200


def test_a_new_photo_goes_to_the_bucket_and_is_served_only_signed_in(client, bucket, monkeypatch):
    id = upload(client, "green")
    about = record("attachment", id)
    assert record(files.KIND, id) is None
    assert about["mime"] == "image/jpeg" and about["bytes"] == len(bucket.kept["/private/" + about["object_key"]])
    assert "demo" not in about["object_key"]
    r = client.get(f"/api/attachments/{id}")
    assert r.status_code == 200 and hashlib.sha256(r.content).hexdigest() == about["stored_sha256"]
    assert r.headers["cache-control"].startswith("private") and "backblaze" not in str(r.headers).lower()
    client.post("/api/session", json={"role": "sales"})
    assert client.get(f"/api/attachments/{id}").status_code == 403
    assert TestClient(main.app).get(f"/api/attachments/{id}").status_code == 401
    # Switched back: the photo that is only in the bucket is still served.
    monkeypatch.delenv("B2_PHOTOS")
    client.post("/api/session", json={"role": "manager"})
    assert client.get(f"/api/attachments/{id}").status_code == 200


def test_an_upload_works_when_the_bucket_is_down_or_full(client, bucket, monkeypatch):
    bucket.down = True
    first = upload(client, "blue")
    bucket.down = False
    monkeypatch.setenv("B2_MAX_BYTES", "10")
    second = upload(client, "yellow")
    for id in (first, second):
        assert record(files.KIND, id) and "object_key" not in record("attachment", id)
        assert client.get(f"/api/attachments/{id}").status_code == 200
    assert bucket.kept == {}
    assert objects.DEFAULT_MAX_BYTES == 1_000_000_000


def test_a_changed_object_is_never_served(client, bucket):
    id = upload(client, "purple")
    for path in bucket.kept:
        bucket.kept[path] = b"something else"
    assert client.get(f"/api/attachments/{id}").status_code == 404


def test_moving_photos_keeps_the_database_copy_and_can_run_twice(client, bucket, monkeypatch):
    monkeypatch.delenv("B2_PHOTOS")
    ids = [upload(client, c) for c in ("orange", "pink")]
    shown = {i: client.get(f"/api/attachments/{i}").content for i in ids}
    assert move_photos.run()["to_copy"] == 2 and bucket.kept == {}
    assert move_photos.run(apply=True) == {"to_copy": 0, "copied": 2, "already_there": 0, "failed": 0, "without_a_record": 0}
    assert move_photos.run(apply=True)["already_there"] == move_photos.run(check=True)["already_there"] == 2
    monkeypatch.setenv("B2_PHOTOS", "on")
    bucket.requests.clear()
    assert {i: client.get(f"/api/attachments/{i}").content for i in ids} == shown and len(bucket.requests) == 2
    assert all(record(files.KIND, i) for i in ids)
    bucket.down = True  # the database copy still answers
    assert {i: client.get(f"/api/attachments/{i}").content for i in ids} == shown
    bucket.down = False
    bucket.kept.clear()
    assert move_photos.run(check=True)["failed"] == 2


def test_only_an_encrypted_address_is_used(bucket, monkeypatch):
    monkeypatch.setenv("B2_ENDPOINT", "http://s3.example.com")
    with pytest.raises(objects.Unavailable, match="https"):
        objects.get("x")
    assert bucket.requests == []


def test_boto3_is_not_in_the_vercel_function():
    path = os.path.join(os.path.dirname(__file__), "../../../api/requirements.txt")
    assert "boto" not in open(path).read()


@pytest.mark.skipif(not os.getenv("B2_TEST_ENDPOINT"), reason="needs an S3 server in B2_TEST_ENDPOINT, with B2_TEST_BUCKET, B2_TEST_KEY_ID and B2_TEST_APPLICATION_KEY")
def test_against_a_real_s3_server(client, monkeypatch):
    for name in ("ENDPOINT", "BUCKET", "KEY_ID", "APPLICATION_KEY"):
        monkeypatch.setenv("B2_" + name, os.environ["B2_TEST_" + name])
    old = upload(client, "brown")
    monkeypatch.setenv("B2_PHOTOS", "on")
    new = upload(client, "teal")
    assert move_photos.run(apply=True)["copied"] == 1 and move_photos.run(check=True)["failed"] == 0
    for id in (old, new):
        about = record("attachment", id)
        assert hashlib.sha256(client.get(f"/api/attachments/{id}").content).hexdigest() == about["stored_sha256"]
        # The bucket itself gives nothing to a visitor without a key.
        assert httpx.get(f"{os.environ['B2_TEST_ENDPOINT']}/{os.environ['B2_TEST_BUCKET']}/{about['object_key']}").status_code == 403
    monkeypatch.setenv("B2_APPLICATION_KEY", "wrong")
    with pytest.raises(objects.Unavailable, match="403"):
        objects.get(record("attachment", new)["object_key"])
    assert objects.configured()
