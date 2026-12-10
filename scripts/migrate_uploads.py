"""Copy earlier local JPEGs into their existing dealer records before moving hosts."""

import json

from sqlalchemy import text
from sqlalchemy.orm import Session

from apps.api.app.adapters import files
from apps.api.app.store import engine, get, migrate, put, serialize_write


def backfill(database):
    with database.connect() as connection:
        records = connection.execute(
            text("SELECT dealer, id FROM records WHERE kind='attachment' ORDER BY dealer, id")
        ).all()
    totals = {"copied": 0, "already_stored": 0, "missing": 0}
    for dealer, image_id in records:
        with Session(database) as session, session.begin():
            serialize_write(session)
            record = get(session, "attachment", image_id, dealer)
            if record is None:
                continue
            exists = session.execute(
                text("SELECT 1 FROM attachment_images WHERE dealer=:dealer AND id=:id"),
                {"dealer": dealer, "id": image_id},
            ).scalar()
            if exists:
                totals["already_stored"] += 1
                continue
            try:
                content = files.legacy_path(image_id).read_bytes()
            except FileNotFoundError:
                totals["missing"] += 1
                continue
            files.store_bytes(session, dealer, image_id, content)
            put(session, "attachment", image_id, {**record, "storage": "database"}, dealer)
            totals["copied"] += 1
    return totals


if __name__ == "__main__":
    migrate()
    result = backfill(engine)
    print(json.dumps(result))
    raise SystemExit(1 if result["missing"] else 0)
