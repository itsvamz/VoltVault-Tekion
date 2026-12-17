"""Copy photos from the database to the private bucket. Run by hand, never by the app.

    .venv/bin/python -m scripts.platform.move_photos            # count what would be copied
    .venv/bin/python -m scripts.platform.move_photos --yes      # copy, read back, record where
    .venv/bin/python -m scripts.platform.move_photos --check    # read every copied photo again

Needs the B2_ settings (docs/semifinal/DEPLOY.md). Each photo is read back and compared before
its record says it is in the bucket. The database copy stays: removing it needs a separate yes.
Safe to stop and run again. Prints counts only.
"""

import argparse
import base64
import json
import sys

from sqlalchemy import text
from sqlalchemy.orm import Session

from apps.api.app.adapters import files, objects
from apps.api.app.store import dealers, engine, get, put, serialize_write


def run(apply=False, check=False):
    if not objects.configured():
        raise SystemExit("Set " + ", ".join(objects.NEEDED) + " first")
    out = {"to_copy": 0, "copied": 0, "already_there": 0, "failed": 0, "without_a_record": 0}
    with Session(engine) as s:
        photos = [(d, id) for d in dealers(s) for id in s.execute(text("SELECT id FROM records WHERE kind=:k AND dealer=:d ORDER BY id"), {"k": files.KIND, "d": d}).scalars()]
    for dealer, id in photos:
        with Session(engine) as s:  # a short transaction each: the desk keeps working
            about = get(s, "attachment", id, dealer)
            if about is None:
                out["without_a_record"] += 1
            elif about.get("object_key"):
                good = not check or files.fetch(about) is not None
                out["already_there" if good else "failed"] += 1
            elif not apply:
                out["to_copy"] += 1
            else:
                serialize_write(s, dealer=dealer)
                about = get(s, "attachment", id, dealer)
                stored = files.send(s, id, base64.b64decode(get(s, files.KIND, id, dealer)["jpeg"]), dealer)
                if stored and files.fetch(stored) is not None:
                    put(s, "attachment", id, {**about, **stored}, dealer)
                    s.commit()
                    out["copied"] += 1
                else:
                    out["failed"] += 1
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--yes", action="store_true", help="copy the photos")
    parser.add_argument("--check", action="store_true", help="read every copied photo again")
    args = parser.parse_args()
    result = run(args.yes, args.check)
    print(json.dumps(result))
    sys.exit(1 if result["failed"] else 0)
