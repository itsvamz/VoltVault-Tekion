"""A hash of every demo car's full answer, for each role, with the Battery Network flags off.

    .venv/bin/python -m scripts.fleet_digest > apps/api/tests/data/fleet_digest.json

The committed file was made from `main` at 0bf7a43 (the version live on 17 Dec 2026), before the Battery Network. A test compares the
branch with it, so no existing figure can move without a failing test.
It was recorded again for the demo-data fixes in docs/finals/DEMO_DATA_AUDIT.md: only the six Bolt EUV
and three "Stale evidence" cars (and the pages that name them) changed, and no quoted figure did."""

import hashlib
import json
import os
import sys
import tempfile

os.environ.update(DATABASE_URL="sqlite:///" + tempfile.mkdtemp() + "/d.db", DEMO_MODE="true", ASSESSMENT_DATE="2026-12-17", DATA_MODE="fixture")
for name in ("FEATURE_BULK_CONNECTOR", "FEATURE_BATTERY_LEDGER", "FEATURE_COHORT_MODEL", "FEATURE_TEKION_LEARN"):
    os.environ.pop(name, None)

from fastapi.testclient import TestClient  # noqa: E402

from apps.api.app.main import app  # noqa: E402

VOLATILE = {"created_at", "at", "saved_at", "recorded_at", "updated_at", "request_id"}


def stable(x):
    if isinstance(x, dict):
        # Activity rows have a random id on every fresh database.
        return {k: [stable(dict(a, id=0)) for a in v] if k == "activity" else stable(v) for k, v in x.items() if k not in VOLATILE}
    return [stable(v) for v in x] if isinstance(x, list) else x


out = {}
for role in ("manager", "technician", "sales"):
    c = TestClient(app)
    c.post("/api/session", json={"role": role})
    ids = [v["id"] for v in c.get("/api/vehicles?limit=100").json()["items"]]
    for path in ["/api/vehicles?limit=100", "/api/forecast/backtest", *(f"/api/vehicles/{i}" for i in sorted(ids))]:
        r = c.get(path)
        out[f"{role} {path}"] = f"{r.status_code} " + hashlib.sha256(json.dumps(stable(r.json()), sort_keys=True).encode()).hexdigest()[:16]
json.dump(out, sys.stdout, indent=0)
print()
