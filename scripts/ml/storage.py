"""Original files, filed by checksum: raw/<source>/<sha256>/<name>.

ML_STORE_URL
  unset               a local folder, data/ml/store (gitignored): for tests
  a path              that folder
  s3://bucket/prefix  an S3-compatible store (Backblaze B2 today), with ML_S3_ENDPOINT,
                      ML_S3_KEY_ID and ML_S3_SECRET. Needs boto3.

A file is written once and never changed. Every read checks the SHA-256 again.
"""

import hashlib
import os
import shutil
from pathlib import Path

from scripts.ml import settings

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/ml/cache"


# The free plan holds 10 GB. Uploads stop well before it.
MAX_BYTES = 8 * 10**9


class Damaged(Exception):
    pass


class Full(Exception):
    pass


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def key(source, digest, name):
    parts = Path(name).parts
    if Path(name).is_absolute() or ".." in parts or not parts:
        raise ValueError("Unsafe file name")
    return f"raw/{source}/{digest}/{Path(name).as_posix()}"


class Folder:
    def __init__(self, root):
        self.root = Path(root)

    def has(self, k):
        return (self.root / k).is_file()

    def upload(self, path, k):
        target = self.root / k
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        shutil.copyfile(path, part)
        part.replace(target)  # a stopped copy never looks like a finished file

    def download(self, k, path):
        shutil.copyfile(self.root / k, path)


class S3:
    def __init__(self, url, client=None):
        self.bucket, _, prefix = url[len("s3://"):].partition("/")
        self.prefix = prefix.strip("/")
        if client is None:
            import boto3  # noqa: PLC0415 - training machines only

            names = ("ML_S3_ENDPOINT", "ML_S3_KEY_ID", "ML_S3_SECRET")
            missing = [n for n in names if not os.getenv(n)]
            if missing:
                raise SystemExit("ML_STORE_URL is s3://, so also set " + ", ".join(missing))
            host = os.environ[names[0]].removeprefix("https://").strip("/")
            # Backblaze: s3.<region>.backblazeb2.com
            region = host.split(".")[1] if host.endswith(".backblazeb2.com") else "auto"
            client = boto3.client("s3", endpoint_url=f"https://{host}", aws_access_key_id=os.environ[names[1]],
                                  aws_secret_access_key=os.environ[names[2]], region_name=region)
        self.client = client

    def _full(self, k):
        return f"{self.prefix}/{k}".lstrip("/")

    def has(self, k):
        from botocore.exceptions import ClientError  # noqa: PLC0415

        try:
            self.client.head_object(Bucket=self.bucket, Key=self._full(k))
            return True
        except ClientError as e:
            if e.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
                return False
            raise  # "no access" must not look like "not there"

    def used(self):
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket)
        return sum(o["Size"] for page in pages for o in page.get("Contents", []))

    def upload(self, path, k):
        if self.used() + Path(path).stat().st_size > MAX_BYTES:
            raise Full(f"Not uploaded: the bucket would pass {MAX_BYTES / 1e9:.0f} GB, close to the free limit")
        self.client.upload_file(str(path), self.bucket, self._full(k))

    def download(self, k, path):
        self.client.download_file(self.bucket, self._full(k), str(path))


def store():
    settings.load()
    url = os.getenv("ML_STORE_URL", "").strip()
    return S3(url) if url.startswith("s3://") else Folder(url or ROOT / "data/ml/store")


def save(source, path, name, to=None):
    """File one original. Returns what ml.raw_object records."""
    to = to or store()
    digest = sha256(path)
    k = key(source, digest, name)
    if not to.has(k):
        to.upload(path, k)
    return {"source": source, "name": name, "object_key": k, "sha256": digest, "bytes": Path(path).stat().st_size}


def fetch(obj, folder=None, of=None):
    """A checked local copy of a stored original, at folder/<name>."""
    folder = Path(folder or CACHE / obj["source"] / obj["sha256"])
    path = folder / obj["name"]
    if path.is_file() and sha256(path) == obj["sha256"]:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    (of or store()).download(obj["object_key"], path)
    if sha256(path) != obj["sha256"]:
        path.unlink()
        raise Damaged(f"{obj['object_key']} does not match its checksum")
    return path
