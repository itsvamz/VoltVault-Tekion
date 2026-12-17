"""Store the real-car checks the app shows (apps/api/app/realworld.py).

    ML_DATABASE_URL=... .venv/bin/python -m scripts.ml.build_realworld

Runs the checks on the 2,742 cars of the `health-bev` dataset and writes
apps/api/app/data/realworld_validation.json, with the settings they depend on. A test fails if
those settings change without a rerun.
"""

import json

from apps.api.app import realworld
from scripts import train_health_model as T

DATASETS = ["zenodo-22643868"]


def build(rows):
    cars = [{"years": r["x"][0], "independent": r["y"], "bms": r["bms"]} for r in rows]
    return {"dataset_version": rows.version, "inputs": realworld.inputs(), "checks": realworld.checks(cars)}


def main():
    out = build(T.load())
    realworld.DATA.write_text(json.dumps(out, indent=1) + "\n")
    print("wrote", realworld.DATA.name, "from", out["dataset_version"])


if __name__ == "__main__":
    main()
