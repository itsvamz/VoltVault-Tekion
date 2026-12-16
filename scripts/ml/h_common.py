"""Shared plumbing for the Model H challenger scripts (Turn 9).

- Tekion service tests: the `health-tekion` dataset (scripts/ml/sources/tekion.py: consented,
  locked-test cars removed) join the training folds of the no-reading challengers. They
  never enter a Zenodo test fold, so every reported number stays on Zenodo cars.
- run(): every candidate goes through the Turn 4 harness (scripts/ml/evaluate.py) and is
  judged by rule 9 on both the development test and grouped cross-validation.
"""

import json
from functools import lru_cache
from pathlib import Path

from apps.api.app.ml import metrics
from scripts import train_health_model as T
from scripts.ml import datasets, tracking
from scripts.ml import evaluate as E

ROOT = Path(__file__).resolve().parents[2]
USED = {}  # other dataset versions that joined the training folds, for the report


@lru_cache(maxsize=4)
def _read(name):
    return datasets.load(name)


def joined(name):
    """Records of a dataset that joins the training folds, noted for the report."""
    version, records = _read(name)
    USED[name] = version
    return records


def tekion_rows():
    """Consented Tekion service tests in harness form (no BMS reading). [] until they exist."""
    if not datasets.exists("health-tekion"):
        return []
    return [{"x": [r["age_years"], r["odometer_km"] / 10000, T.BANDS[r["pack_band"]]], "y": r["measured_health"], "bms": None,
             "reg_year": r["registration_year"] or 0, "source": "tekion"} for r in joined("health-tekion")]


def decide(report):
    """Rule 9, applied automatically: the candidate must pass on the development test and
    in grouped cross-validation."""
    dev = report["selection"].get("passes")
    cv = (report.get("selection_cv") or {}).get("passes")
    return bool(dev and cv)


def run(name, write=True, **kw):
    USED.clear()
    report = E.evaluate(name, **kw)
    report["passes_rule_9"] = decide(report)
    report["rule"] = metrics.RULE
    report["dataset"]["also_trained_on"] = dict(USED)
    report["status"] = "winner" if report["passes_rule_9"] else "challenger"
    if write:
        out = E.REPORTS / f"{name}.json"
        out.write_text(json.dumps(report, indent=1) + "\n")
        t = report["dev_test"]
        print(f"{report['label']}: error {t['mean_abs_error']}, coverage {t['coverage']}, width {t['mean_width']};"
              f" rule 9 {'passed' if report['passes_rule_9'] else 'not passed'} -> {out.relative_to(ROOT)}")
        tracking.log_run(name, params={"candidate": name, **{k: v for k, v in kw.items() if isinstance(v, (int, float, str))}},
                         report=report, artifacts=[out])
    return report
