"""The locked US test for Model H (TECH_PLAN rules 6 and 7; Turn 9).

    DATABASE_URL=... .venv/bin/python -m scripts.ml.locked_test --status
    DATABASE_URL=... .venv/bin/python -m scripts.ml.locked_test --fill
    DATABASE_URL=... .venv/bin/python -m scripts.ml.locked_test --release 2027.1

- The set is the first 200 consented, real US battery tests in the clean tables
  (independent or measured capacity, never a BMS value), one per car, oldest first (apps/api/app/ml/service_tests.py). --fill appends new ones in
  arrival order; at 200 the list is frozen and stays frozen.
- It is stored as car ids (a hash of the VIN keyed by CAR_KEY_SECRET,
  never a VIN; changing the secret would orphan the list) plus a SHA-256 of the
  list, in apps/api/app/data/locked_test.json.
- --release X opens it: only once it is full, only if the stored hash still matches, and
  only once per release. The opening is recorded before any number is computed, so a
  crash cannot give a second look. It scores the model in use and writes
  docs/ml/reports/locked_test_<release>.json. It is never used to choose a model.
- Until it fills, the app says "US validation: N of 200 tests" and keeps the European
  development-test label.
"""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "apps/api/app/data/locked_test.json"
REPORTS = ROOT / "docs/ml/reports"
DATASETS = ["tekion-service-tests"]
CONSENT_GATED = True


class Refused(Exception):
    pass


def digest(ids):
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()


def empty(size=200):
    return {"size": size, "status": "filling", "car_ids": [], "hash": digest([]), "openings": []}


def read(path=None):
    path = path or STATE
    return json.loads(path.read_text()) if path.exists() else empty()


def write(state, path=None):
    (path or STATE).write_text(json.dumps(state, indent=1) + "\n")


def fill(state, candidates):
    """Append new candidates in arrival order until the set is full; a full set never changes."""
    if state["status"] == "locked":
        return state
    ids = list(state["car_ids"])
    for r in candidates:
        if len(ids) >= state["size"]:
            break
        if r["car_id"] not in ids:
            ids.append(r["car_id"])
    status = "locked" if len(ids) >= state["size"] else "filling"
    return dict(state, car_ids=ids, hash=digest(ids), status=status)


def open_for(state, release, now=None):
    """Record an opening for `release`. Raises Refused unless it is allowed."""
    if state["status"] != "locked":
        raise Refused(f"US validation: {len(state['car_ids'])} of {state['size']} tests; the locked test is not full yet")
    if digest(state["car_ids"]) != state["hash"]:
        raise Refused("The stored car list no longer matches its hash; the locked test was changed")
    if any(o["release"] == release for o in state["openings"]):
        raise Refused(f"The locked test was already opened for release {release}")
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    return dict(state, openings=state["openings"] + [{"release": release, "opened_at": stamp, "hash": state["hash"]}])


def score(state, rows):
    """The model in use on the locked cars: average error and 80% range coverage."""
    from apps.api.app import health_model
    from apps.api.app.ml.metrics import wilson

    by_id = {r["car_id"]: r for r in rows}
    cars = [by_id[i] for i in state["car_ids"] if i in by_id]
    errs, inside = [], 0
    for r in cars:
        est = health_model.estimate(r["age_years"], r["km"] / health_model.KM_PER_MILE, {k: r.get(k) for k in ("make", "model", "year")})
        errs.append(abs(r["value"] - est["estimate"]))
        inside += est["interval"][0] <= r["value"] <= est["interval"][1]
    n = len(cars)
    return {"cars": n, "missing": len(state["car_ids"]) - n,
            "mean_abs_error": round(sum(errs) / n, 3) if n else None,
            "inside": inside, "coverage": round(inside / n, 3) if n else None,
            "coverage_wilson": wilson(inside, n) if n else None}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--status", action="store_true")
    g.add_argument("--fill", action="store_true")
    g.add_argument("--release")
    args = ap.parse_args()

    from apps.api.app.measurement import car_key_ready
    from apps.api.app.ml import service_tests
    from apps.api.app.platform import schema

    schema.migrate()
    rows = service_tests.load()
    state = read()
    if args.status:
        print(f"{state['status']}: {len(state['car_ids'])} of {state['size']} cars; {service_tests.progress(rows)['label']};"
              f" opened for {[o['release'] for o in state['openings']] or 'no release'}")
        return
    if args.fill:
        cars = service_tests.locked_candidates(rows)
        if cars and not car_key_ready():
            raise SystemExit("Refused: set CAR_KEY_SECRET first; real cars' keys are never stored with the local key")
        state = fill(state, cars)
        write(state)
        print(f"{state['status']}: {len(state['car_ids'])} of {state['size']} cars")
        return
    try:
        state = open_for(state, args.release)
    except Refused as e:
        raise SystemExit(f"Refused: {e}") from None
    write(state)  # recorded before any number exists
    report = dict(score(state, rows), release=args.release, hash=state["hash"],
                  label=f"Locked US test, release {args.release} (opened once; never used to choose a model)")
    out = REPORTS / f"locked_test_{args.release}.json"
    out.write_text(json.dumps(report, indent=1) + "\n")
    print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
