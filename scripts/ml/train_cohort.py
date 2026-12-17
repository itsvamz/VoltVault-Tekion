"""Train the cohort fade model from the readings that sharing dealers loaded (TECH_PLAN rule 11).

    DATABASE_URL=<local database> .venv/bin/python -m scripts.ml.train_cohort

Reads clean rows of dealers with an active ledger consent, through the bulk connector's tables. One
car in five is kept out of the fit, by a hash of its VIN, to set the range (split conformal).
Writes apps/api/app/data/cohort_model.json and a cohort_model_version row.

The shape is a straight line. The square-root shape failed rule 9 on the real held-out cars
(docs/finals/PROOFS.md, section 3), so it is not used."""

import hashlib
import json
import sys
from datetime import date

from sqlalchemy import text

from apps.api.app.ml import cohort
from apps.api.app.network import tables
from apps.api.app.store import engine, now, today

DATASETS = []  # no outside data set: synthetic dealers only, see main()
HOLDOUT = 5


def held_out(vin):
    return int(hashlib.sha256(vin.encode()).hexdigest(), 16) % HOLDOUT == 0


def dealers():
    with engine.connect() as c:
        return [r[0] for r in c.execute(text("SELECT dealer_id FROM ledger_consent WHERE revoked_at IS NULL ORDER BY 1"))]


def years(a, b):
    return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days / 365.25


def read_cars(which):
    """{vin: car} over these dealers, readings merged by VIN, oldest first."""
    cars, synthetic = {}, False
    for d in which:
        with tables.writer(d) as c:
            for v in tables.rows(c, "SELECT vin, make, model, year, pack_kwh, in_service, odometer_km, modified_at, synthetic FROM vehicles WHERE dealer_id=:d AND source='bulk_export'", d=d):
                car = cars.setdefault(v["vin"], {"make": v["make"], "model": v["model"], "year": v["year"], "kwh": v["pack_kwh"], "in_service": v["in_service"] or f"{v['year']}-07-01", "km": 0, "seen": "", "synthetic": True, "dated": set()})
                car["synthetic"] = car["synthetic"] and bool(v["synthetic"])
                if (v["odometer_km"] or 0) >= car["km"]:
                    car.update(km=v["odometer_km"] or 0, seen=v["modified_at"])
                synthetic = synthetic or bool(v["synthetic"])
            for r in tables.rows(c, "SELECT vin, date, value, kind FROM battery_readings WHERE dealer_id=:d AND source='bulk_export' AND state='confirmed'", d=d):
                cars[r["vin"]]["dated"].add((r["date"], r["value"], r["kind"]))
    for car in cars.values():
        car["dated"] = sorted(car["dated"])
        car["km_per_year"] = car["km"] / max(0.5, years(car["in_service"], car["seen"]))
        car["readings"] = [(years(car["in_service"], d), h, s) for d, h, s in car["dated"]]
    return cars, synthetic


def synthetic_only(cars):
    return all(c["synthetic"] for c in cars.values())


def train(cars):
    """Fit on four cars in five; set the range on the others' last reading, lab tests first."""
    params = cohort.fit([c for v, c in cars.items() if not held_out(v)])
    cases = []
    for v, c in cars.items():
        if held_out(v) and c["readings"]:
            labs = [r for r in c["readings"] if r[2] == "lab_test"]
            if labs:
                age, health, source = labs[-1]
                cases.append((dict(c, readings=[r for r in c["readings"] if r[0] < age]), age, health, source))
    return cohort.calibrate(params, cases)


def main():
    if engine.url.host not in (None, "", "localhost", "127.0.0.1"):
        sys.exit("This database is not on this machine. Stopping.")
    cars, synthetic = read_cars(dealers())
    if not cars or not synthetic_only(cars):
        sys.exit("Synthetic dealers only. Sharing in the ledger is not consent to train: real dealers' readings go through governance.training_rows first.")
    params = train(cars)
    for kind in ("cohorts", "makes"):
        params[kind] = {k: {a: round(b, 4) for a, b in g.items()} for k, g in params[kind].items()}
    params["factor"] = round(params["factor"], 4)
    big = sum(g["cars"] >= cohort.MIN_CARS for g in params["cohorts"].values())
    out = {
        "version": ("cohort-v1-synthetic-" if synthetic else "cohort-v1-") + str(today()),
        "synthetic": synthetic,
        "note": "Learned from synthetic dealers with fictional makes. It tests the method and says nothing about real cars" if synthetic else "Learned from consenting dealers",
        "shape": "line", "min_cars": cohort.MIN_CARS, "dealers": len(dealers()), "cohorts_of_30_or_more": big, **params,
    }
    body = json.dumps(out, indent=1) + "\n"
    cohort.PARAMS.write_text(body)
    with tables.writer("demo") as c:
        c.execute(
            text("INSERT INTO cohort_model_version (version, trained_at, synthetic, cars, readings, cohorts, sha256, report) VALUES (:v, :t, :s, :c, :r, :n, :h, :p) "
                 "ON CONFLICT (version) DO UPDATE SET trained_at=excluded.trained_at, cars=excluded.cars, readings=excluded.readings, cohorts=excluded.cohorts, sha256=excluded.sha256, report=excluded.report"),
            {"v": out["version"], "t": now(), "s": int(synthetic), "c": out["cars"], "r": out["readings"], "n": len(out["cohorts"]), "h": hashlib.sha256(body.encode()).hexdigest(),
             "p": json.dumps({"factor": out["factor"], "calibration_cars": out["calibration_cars"], "cohorts_of_30_or_more": big})})
    print({k: out[k] for k in ("version", "cars", "readings", "dealers", "factor", "calibration_cars", "cohorts_of_30_or_more")}, len(out["cohorts"]), "cohorts", len(body), "bytes")



if __name__ == "__main__":
    main()
