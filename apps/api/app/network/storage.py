"""The bucket that holds exports, clean Parquet and rejected rows.

S3-compatible: Backblaze B2 in production, MinIO locally, with the B2_* settings. Without them a
local folder is used, so the demo and the tests need nothing else. Vercel has no lasting disk, so
there the settings are required."""

import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PREFIX = "battery-network/"
SETTINGS = ("B2_ENDPOINT", "B2_BUCKET", "B2_KEY_ID", "B2_APPLICATION_KEY")
UPLOAD_SECONDS = 900
MAX_UPLOAD_BYTES = 300_000_000  # the function's /tmp holds 512 MB
DEMO_UPLOAD_BYTES = 25_000_000  # anyone may pick a role in the demo, so it takes smaller files


def max_upload():
    return DEMO_UPLOAD_BYTES if os.getenv("DEMO_MODE", "true") == "true" else MAX_UPLOAD_BYTES


class NotConfigured(RuntimeError):
    pass


class Local:
    """Files under data/object-store (gitignored)."""

    def __init__(self, root=None):
        self.root = Path(root or os.getenv("NETWORK_STORE_DIR", "") or "data/object-store") / PREFIX

    def path(self, key):
        p = (self.root / key).resolve()
        if not p.is_relative_to(self.root.resolve()):
            raise ValueError("Bad object key")
        return p

    def upload_url(self, key, size):
        return None  # the browser sends the file to the app itself

    def put(self, key, file):
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, p)

    def get(self, key, file):
        if not self.exists(key):
            raise FileNotFoundError(key)
        shutil.copyfile(self.path(key), file)

    def exists(self, key):
        return self.path(key).is_file()

    def size(self, key):
        return self.path(key).stat().st_size

    def delete(self, key):
        self.path(key).unlink(missing_ok=True)

    def keys(self, prefix):
        base = self.path(prefix)
        return sorted(str(p.relative_to(self.root.resolve())) for p in base.rglob("*") if p.is_file())


class S3:
    def __init__(self):
        import boto3
        from botocore.config import Config

        endpoint = os.environ["B2_ENDPOINT"]
        host = endpoint.split("//")[-1].split(".")
        region = os.getenv("B2_REGION", "").strip() or (host[1] if len(host) > 2 and host[0] == "s3" else "us-east-1")
        self.bucket = os.environ["B2_BUCKET"]
        self.client = boto3.client(
            "s3", endpoint_url=endpoint, region_name=region,
            aws_access_key_id=os.environ["B2_KEY_ID"], aws_secret_access_key=os.environ["B2_APPLICATION_KEY"],
            # B2 and MinIO do not accept boto3's newer default checksums on every call.
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}, max_pool_connections=20,
                          request_checksum_calculation="when_required", response_checksum_validation="when_required"),
        )

    def upload_url(self, key, size):
        """A link for one PUT of exactly `size` bytes to one key."""
        return self.client.generate_presigned_url(
            "put_object", Params={"Bucket": self.bucket, "Key": PREFIX + key, "ContentLength": size}, ExpiresIn=UPLOAD_SECONDS)

    def put(self, key, file):
        self.client.upload_file(str(file), self.bucket, PREFIX + key)

    def get(self, key, file):
        if not self.exists(key):
            raise FileNotFoundError(key)
        self.client.download_file(self.bucket, PREFIX + key, str(file))

    def _head(self, key):
        from botocore.exceptions import ClientError

        try:
            return self.client.head_object(Bucket=self.bucket, Key=PREFIX + key)
        except ClientError as e:
            if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def exists(self, key):
        return self._head(key) is not None

    def size(self, key):
        return self._head(key)["ContentLength"]

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=PREFIX + key)

    def keys(self, prefix):
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=PREFIX + prefix)
        return sorted(o["Key"][len(PREFIX):] for p in pages for o in p.get("Contents", []))


def store():
    if all(os.getenv(k, "").strip() for k in SETTINGS):
        return S3()
    if os.getenv("VERCEL"):
        raise NotConfigured("The bucket is not set up: " + ", ".join(k for k in SETTINGS if not os.getenv(k, "").strip()))
    return Local()


def put_folder(bucket, folder, prefix):
    """Upload every file of a folder, several at a time. Returns the keys."""
    files = [p for p in Path(folder).rglob("*") if p.is_file()]
    keys = [f"{prefix}/{p.relative_to(folder)}" for p in files]
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(bucket.put, keys, files))
    return keys
