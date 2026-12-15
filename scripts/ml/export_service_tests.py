"""Export consented Tekion service tests for Model H training (Turn 9).

    DATABASE_URL=... .venv/bin/python -m scripts.ml.export_service_tests

Writes data/ml/service_tests.json (gitignored): one first test per car, read through
governance.training_rows (pooled consent). Removed before training:
- synthetic rows (sandbox), never training data for a reported model (rule 10);
- the locked US test's cars, and, while that set is still filling, every US test that
  could still join it (rules 6 and 7: the locked test never trains or selects a model).
No VIN or dealer id is written; the car id is a hash.
"""

import json
from pathlib import Path

from apps.api.app.ml import service_tests
from apps.api.app.platform import schema
from scripts.ml import locked_test

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/ml/service_tests.json"
DATASETS = ["tekion-service-tests"]
CONSENT_GATED = True
KEEP = ("car_id", "date", "value", "age_years", "km", "year", "make", "model", "pack_kwh")


def training_rows(rows, state):
    reserved = set(state["car_ids"])
    if state["status"] != "locked":
        reserved |= {r["car_id"] for r in service_tests.locked_candidates(rows)}
    keep = [r for r in rows if not r["synthetic"] and r["car_id"] not in reserved]
    return [{k: r[k] for k in KEEP} for r in keep], {
        "tests": len(rows), "synthetic_dropped": sum(r["synthetic"] for r in rows),
        "reserved_for_locked_test": sum(1 for r in rows if not r["synthetic"] and r["car_id"] in reserved),
    }


def main():
    schema.migrate()
    rows = service_tests.load()
    keep, counts = training_rows(rows, locked_test.read())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"synthetic": False, "rows": keep, "counts": dict(counts, training=len(keep))}, indent=1) + "\n")
    print(f"{len(keep)} service tests for training; {counts}")


if __name__ == "__main__":
    main()
