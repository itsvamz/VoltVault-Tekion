"""Do adverts show what battery capacity is worth? The one retry (data plan, Model P).

    .venv-ml/bin/python -m scripts.ml.evaluate_pack_value

The same model is often sold with two pack sizes. If buyers pay for capacity, the bigger pack
should ask more for the same age and mileage. The plan was to use the range on a spec sheet. The
open spec sheet (ev-specs-2025) lists only cars on sale in 2025, so it can
compare only the models named in `spec_sheet`. The pack size in the advert's own title is used instead: within
one model, range follows pack size.

Fixed before the first result: models with two or more pack sizes (sizes within 8% are one
size) and at least 5 adverts of each; log price on an effect per model, log capacity, age, age
squared, mileage, log power, country and snapshot; a 90% interval that resamples whole models.
If that interval includes zero, the idea stops here. Report: docs/ml/reports/pack_value.json.
"""

import csv
import json
import math
import random
import re
import sys
from pathlib import Path
from statistics import median

from scripts.ml import car_value as V
from scripts.ml import datasets
from scripts.ml.train_car_value import cars

DATASETS = ["autoscout24-2025-11", "germany-used-cars-2023", "ev-specs-2025"]
ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs/ml/reports/pack_value.json"
SAME_SIZE, MIN_EACH, BOOT, SEED = 1.08, 5, 2000, 20261217


def sizes(values):
    """Group the stated capacities: 93, 93.4 and 94 kWh are one pack."""
    groups = []
    for v in sorted(values):
        if groups and v <= groups[-1][0] * SAME_SIZE:
            groups[-1].append(v)
        else:
            groups.append([v])
    return groups


def two_packs(data):
    """Adverts of models sold with two or more pack sizes, each with its size's middle value."""
    by = {}
    for c in data:
        if c["pack_kwh"] and c["power_kw"]:
            by.setdefault(V.key(c["make"], c["model"]), []).append(c)
    out = []
    for k, cs in sorted(by.items()):
        kept = [g for g in sizes([c["pack_kwh"] for c in cs]) if len(g) >= MIN_EACH]
        if len(kept) > 1:
            out += [dict(c, group=k, capacity=g[len(g) // 2]) for c in cs for g in kept if g[0] <= c["pack_kwh"] <= g[-1]]
    return out


def effect(rows, power=True):
    """Percent of price per 1% of capacity, inside models."""
    import numpy as np

    countries = sorted({r["country"] for r in rows} - {"DE"})
    X = np.array([[math.log(r["capacity"]), r["age_years"], r["age_years"] ** 2, r["odometer_km"] / 10000, float(r["late"])]
                  + ([math.log(r["power_kw"])] if power else []) + [float(r["country"] == c) for c in countries] for r in rows])
    y = np.array([r["y"] for r in rows])
    groups = np.array([r["unit"] for r in rows])
    for g in set(groups.tolist()):  # an effect per model: compare a car with others of its model only
        at = groups == g
        X[at] -= X[at].mean(axis=0)
        y[at] -= y[at].mean()
    return float(np.linalg.lstsq(X, y, rcond=None)[0][0])


def interval(rows, power=True, level=0.9):
    by = {}
    for r in rows:
        by.setdefault(r["group"], []).append(r)
    names, rng, found = sorted(by), random.Random(SEED), []
    for _ in range(BOOT):
        pick = [rng.choice(names) for _ in names]
        found.append(effect([dict(r, unit=f"{i}:{g}") for i, g in enumerate(pick) for r in by[g]], power))
    found.sort()
    at = int((1 - level) / 2 * BOOT)
    return [round(found[at], 3), round(found[-at - 1], 3)]


def on_spec_sheet(found, path):
    """Models with at least two of their pack sizes on the sheet, within 5%: what a comparison needs."""
    with open(path, newline="") as f:
        sheet = [(V.key(r["brand"], r["model"]), float(r["battery_capacity_kWh"])) for r in csv.DictReader(f) if r["battery_capacity_kWh"]]
    # "e-tron GT" is another car than "e-tron".
    near = lambda g, size: any(re.match(re.escape(g) + r"(?! gt)\b", s) and abs(k / size - 1) <= 0.05 for s, k in sheet)  # noqa: E731
    return sorted(g for g in {r["group"] for r in found} if sum(near(g, size) for size in {r["capacity"] for r in found if r["group"] == g}) > 1)


def main(sheet):
    version, rows = datasets.load("adverts-ev")
    found = [dict(r, unit=r["group"]) for r in two_packs(cars(rows))]
    by = {}
    for r in found:
        by.setdefault(r["group"], {}).setdefault(str(r["capacity"]), 0)
        by[r["group"]][str(r["capacity"])] += 1
    value, ci = effect(found), interval(found)
    stated = sum(1 for r in rows if r["health"])
    report = {
        "question": "How many percent more do sellers ask for 1% more battery capacity, inside one model?",
        "dataset": version, "adverts": len(found), "models": by,
        "spec_sheet": {"source": "ev-specs-2025", "models_with_two_sizes_listed": on_spec_sheet(found, sheet), "used": False},
        "estimate": round(value, 3), "interval_90": ci, "includes_zero": ci[0] <= 0 <= ci[1],
        "without_power": {"estimate": round(effect(found, False), 3), "interval_90": interval(found, False)},
        # The app's rule prices lost capacity at $108 per kWh, as a lower bound. This is the same thing in euros.
        "euros_per_kwh": {k: round(median(v * r["price"] / r["capacity"] for r in found)) for k, v in (("estimate", value), ("low", ci[0]), ("high", ci[1]))},
        "leaving_out_one_model": [round(f(effect([r for r in found if r["group"] != g]) for g in by), 3) for f in (min, max)],
        "adverts_that_state_battery_health": stated,
        "limits": ["A bigger pack usually comes with a better trim, so part of any effect is the trim",
                   "New-pack size is not the same as capacity lost with age", "Asking prices"],
    }
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ROOT / "data/raw/listings/electric_vehicles_spec_2025.csv.csv")
