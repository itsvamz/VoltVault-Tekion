"""Build the two small files behind step 7, "Learn", of the "Tekion data integration" page.

    ML_DATABASE_URL=... .venv/bin/python -m scripts.sandbox.learn_data     both files
    .venv/bin/python -m scripts.sandbox.learn_data --outcomes              the synthetic one only

tekion_sample_outcomes.json   SYNTHETIC. Past trade-ins of the sandbox dealer, each with an independent
                              battery test a few weeks later. Made-up cars, so it tests the steps and
                              says nothing about accuracy on real cars.
zenodo_health_sums.json       The sums a least-squares fit needs, over the real cars Model H trained on.
                              No single car can be read back from them.

Choices, fixed before the result was first seen and not changed after:
- wear per year by model comes from EV_MODELS, the rates the rest of the sandbox already uses
- the spread between cars is the one Model H has on real cars of the same age
"""

import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

from apps.api.app import health_model
from scripts.sandbox.generate import BASE_DATE, DRAWN_YEARS, EV_MODELS, PACK_BY_YEAR, REAL_YEARS

DATASETS = ["zenodo-22643868"]
ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ROOT / "apps" / "api" / "app" / "data"
SEED = 20261218
CARS = 300
TEST_NOISE = 0.5  # points, the independent test's own scatter


def outcomes():
    rng = random.Random(SEED)
    rows = []
    for n in range(CARS):
        make, model, _, kwh, _, fade = EV_MODELS[n % len(EV_MODELS)]
        year = rng.choice(REAL_YEARS.get(model, DRAWN_YEARS))
        in_service = date(year, rng.randint(1, 12), rng.randint(1, 28))
        traded = BASE_DATE - timedelta(days=rng.randint(45, 540))
        tested = traded + timedelta(days=rng.randint(5, 40))
        age = (traded - in_service).days / 365.25
        health = 100 - fade * age + rng.gauss(0, health_model.half_width(age) / health_model.Z80) + rng.gauss(0, TEST_NOISE)
        rows.append({
            "vin": f"SBXLRN{n + 1:011d}", "year": year, "make": make, "model": model, "kwh": PACK_BY_YEAR.get((model, year), kwh),
            "in_service": str(in_service), "traded_in": str(traded), "miles": int(age * rng.randint(9000, 14000)),
            "tested_on": str(tested), "tested_health": round(min(100.0, health), 1), "method": "independent_test", "synthetic": True,
        })
    return {"synthetic": True, "source": "scripts/sandbox/learn_data.py", "seed": SEED, "cars": rows}


def zenodo_sums():
    from scripts import train_health_model as t

    rows = t.load()
    train = t.split(rows)[0]
    x, y = [[1.0] + r["x"] for r in train], [r["y"] for r in train]
    return {
        "source": "Zenodo 10.5281/zenodo.22643868, CC BY 4.0: the cars Model H was trained on", "dataset": rows.version, "cars": len(train),
        "features": ["1", "age_years", "odometer_10k_km", "pack_band"],
        "xtx": [[sum(r[i] * r[j] for r in x) for j in range(4)] for i in range(4)], "xty": [sum(r[i] * v for r, v in zip(x, y)) for i in range(4)],
    }


if __name__ == "__main__":
    (SHIPPED / "tekion_sample_outcomes.json").write_text(json.dumps(outcomes(), separators=(",", ":")) + "\n")
    if "--outcomes" not in sys.argv:
        (SHIPPED / "zenodo_health_sums.json").write_text(json.dumps(zenodo_sums(), indent=1) + "\n")
