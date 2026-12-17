"""Explicit development reset. Never called by normal startup."""

import os
import sys
from sqlalchemy import text
from sqlalchemy.orm import Session
from apps.api.app.store import (
    DEMO_VEHICLES,
    dealers,
    delete_all,
    engine,
    migrate,
    seed,
    seed_metadata,
    seed_semifinal_examples,
    seed_warranty_examples,
)

if "--confirm-demo-reset" not in sys.argv or os.getenv("DEMO_MODE", "true") != "true":
    raise SystemExit("Use --confirm-demo-reset with DEMO_MODE=true. This deletes all demo records.")
migrate()
with Session(engine) as c:
    for dealer in dealers(c):
        delete_all(c, dealer)
    c.execute(text("DELETE FROM public_tokens"))
    c.execute(text("DELETE FROM rate_limits"))
    c.commit()
seed()
seed_warranty_examples()
seed_semifinal_examples()
seed_metadata()
print(f"Demo database reset to {DEMO_VEHICLES} synthetic vehicles. Photos stored in the database were removed; legacy files in data/uploads are kept.")
