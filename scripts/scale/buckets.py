"""Create the scale profile's buckets (lakehouse, mlflow) on the local MinIO.

    set -a; . ./.env.scale; set +a; .venv-scale/bin/python -m scripts.scale.buckets
"""

import os
import time

BUCKETS = ("lakehouse", "mlflow")


def main(attempts=30):
    from pyarrow import fs

    s3 = fs.S3FileSystem(access_key=os.environ["SCALE_S3_KEY"], secret_key=os.environ["SCALE_S3_SECRET"],
                         endpoint_override=os.getenv("OBJECT_STORE_ENDPOINT", "http://127.0.0.1:59000"), region="us-east-1",
                         allow_bucket_creation=True, scheme="http")
    for i in range(attempts):
        try:
            for b in BUCKETS:
                s3.create_dir(b)
            print("buckets:", ", ".join(BUCKETS))
            return
        except OSError as e:
            if i == attempts - 1:
                raise
            print("waiting for MinIO:", str(e)[:80])
            time.sleep(2)


if __name__ == "__main__":
    main()
