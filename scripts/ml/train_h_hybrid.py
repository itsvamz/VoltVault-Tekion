"""Model H with a BMS reading: LightGBM under 7 years, today's linear model from 7 (step 3).

    OMP_NUM_THREADS=1 .venv-ml/bin/python -m scripts.ml.train_h_hybrid

- Under 7 years: the quantile LightGBM with the reading (train_h_lgbm.py, same settings),
  ranges calibrated per age group. Registration year is left out on purpose: with the age it
  gives away the test date, and all these tests were done in about two years. A model that
  learns it goes stale as the calendar moves on (evaluate_h_app.py measures this with one extra year).
- From 7 years: the model in use (linear prior fused with the reading). Only 111 of the 2,742
  cars are that old, too few for trees; the app asks for a measured test there.
- The 7-year cut was chosen on these same cars, so only new cars can confirm it.
- Judged by the selection rule in force (apps/api/app/ml/metrics.py RULE) on the development
  test and in 5x3 cross-validation. A winner is written to apps/api/app/data/h_hybrid.json and
  the app uses it from then on (health_model.with_reading). A loser is only listed.
"""

import json
import os

os.environ.setdefault("OMP_NUM_THREADS", "1")

from apps.api.app.ml import h_challengers as C  # noqa: E402
from scripts import train_health_model as T  # noqa: E402
from scripts.ml import evaluate as E  # noqa: E402
from scripts.ml import h_common  # noqa: E402
from scripts.ml import train_h_lgbm as L  # noqa: E402

DATASETS = ["zenodo-22643868"]
SWITCH_YEARS = 7
VERSION = "h_hybrid_reading-v1"
OUT = h_common.ROOT / "apps/api/app/data/h_hybrid.json"


def fit(train, cal, fine=True):
    young = L.fit(train, cal, fine, reading=True, year=False)
    old = E.fit_linear_reading(train, cal, fine)

    def band(r):
        return (young if r["x"][0] < SWITCH_YEARS else old)(r)

    band.params = {"switch_years": SWITCH_YEARS, "under": young.params, "from": old.params}
    band.export = young.export
    return band


E.CANDIDATES["h_hybrid_reading"] = {"fit": fit, "uses_reading": True,
                                    "label": "LightGBM with the BMS reading under 7 years, linear with the reading from 7"}


def export(rows):
    train, cal, _ = T.split(rows)
    return {"status": "in_use", "version": VERSION, "dataset_version": rows.version, "switch_years": SWITCH_YEARS,
            **C.compact(fit(train, cal).export)}


def main():
    rows = T.load()
    report = h_common.run("h_hybrid_reading", rows=rows)
    if report["passes_rule_9"]:
        OUT.write_text(json.dumps(export(rows), separators=(",", ":")) + "\n")
    elif OUT.exists():
        OUT.unlink()  # a model that no longer wins is not served
    print("in use:", report["passes_rule_9"])


if __name__ == "__main__":
    main()
