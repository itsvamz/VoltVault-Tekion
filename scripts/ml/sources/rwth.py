"""RWTH Aachen care-service fleet, 2014 to 2016: repeat capacity tests of 9 small EVs.

The published archive (320 MB) blocks scripts, so build_trajectories.py turns a hand-downloaded
copy into two small tables, and those are the originals stored here. Their labels are measured
charge throughput, as a share of the best tested pack of the same model (docs/ml/trajectories.md).
"""

import csv
from pathlib import Path

DATASETS = ["bev-commercial-fleets"]
ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / "docs/ml/trajectories.csv"
USAGE = ROOT / "docs/ml/trajectories_usage.csv"
SOURCE = {
    "id": DATASETS[0],
    "name": "Battery electric vehicles in commercial fleets: capacity tests (derived table)",
    "url": "https://publications.rwth-aachen.de/record/979878/",
    "licence": "CC BY 4.0",
    "allowed_use": "train",
    "attribution": "Rücker, Figgener, Schoeneberger and Sauer (RWTH Aachen, 2024)",
}
FEATURES = ("km_per_year", "fast_charge_share", "mean_temp_c", "logged_years")


def originals():
    return [(TESTS, TESTS.name, SOURCE["url"]), (USAGE, USAGE.name, SOURCE["url"])]


def rows(tests=TESTS, usage=USAGE):
    with open(usage, newline="") as f:
        used = {r["vehicle_id"]: {k: float(r[k]) if r[k] != "" else None for k in FEATURES} for r in csv.DictReader(f)}
    with open(tests, newline="") as f:
        table = list(csv.DictReader(f))
    return "health_test", [{
        "source": SOURCE["id"], "source_ref": f"{r['vehicle_id']}:{r['date']}", "source_row": i, "car_key": f"{SOURCE['id']}:{r['vehicle_id']}",
        "country": "DE", "synthetic": False, "test_date": r["date"],
        "age_years": None,  # the data gives no registration or in-service date
        "odometer_km": float(r["km"]) if r["km"] else None, "model": r["model"], "powertrain": "BEV",
        "measured_health": float(r["value"]), "measured_method": {"capacity_test": "measured_capacity"}[r["kind"]],
        "health_basis": "best_tested_pack",
        "extra": {"vehicle_id": r["vehicle_id"], "usage": used.get(r["vehicle_id"])},
    } for i, r in enumerate(table)]
