"""Check that Neon and file storage answer. Prints no keys and no addresses.

    .venv-ml/bin/python -m scripts.ml.check_services
"""

import os
import sys
import uuid

from sqlalchemy import text

from scripts.ml import db, settings, storage


def database():
    with db.engine().connect() as c:
        version = c.execute(text("SHOW server_version")).scalar()
        c.execute(text("CREATE TEMP TABLE check_write (x int)"))  # gone when this closes
    return f"PostgreSQL {version}, can write"


def files():
    if not os.getenv("ML_STORE_URL", "").startswith("s3://"):
        raise SystemExit("ML_STORE_URL is not an s3:// address")
    s = storage.store()
    key = s._full(f"check/{uuid.uuid4().hex}")
    s.client.put_object(Bucket=s.bucket, Key=key, Body=b"ok")
    try:
        same = s.client.get_object(Bucket=s.bucket, Key=key)["Body"].read() == b"ok"
    finally:
        s.client.delete_object(Bucket=s.bucket, Key=key)
    if not same:
        raise SystemExit("The file came back different")
    return f"bucket {s.bucket}, can write, read and delete"


def main():
    settings.load()
    failed = False
    for name, check in (("Neon", database), ("File storage", files)):
        try:
            print(f"{name}: OK, {check()}")
        except SystemExit as e:
            failed = True
            print(f"{name}: not ready. {e}")
        except Exception as e:  # the message can hold the address, so only its type is shown
            failed = True
            print(f"{name}: failed ({type(e).__name__})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
