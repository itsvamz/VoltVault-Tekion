"""Shared plumbing for the Model H challenger scripts (Turn 9).

- Tekion service tests: rows exported by scripts/ml/export_service_tests.py (consented,
  locked-test cars removed) join the training folds of the no-reading challengers. They
  never enter a Zenodo test fold, so every reported number stays on Zenodo cars.
- run(): every candidate goes through the Turn 4 harness (scripts/ml/evaluate.py) and is
  judged by rule 9 on both the development test and grouped cross-validation.
"""

import json
from pathlib import Path

from scripts.ml import evaluate as E
from scripts.ml import tracking

ROOT = Path(__file__).resolve().parents[2]
SERVICE_TESTS = ROOT / "data/ml/service_tests.json"
KM = 1.609344


def band_of(kwh):
    if not kwh:
        return None
    return 0 if kwh < 40 else 1 if kwh < 60 else 2 if kwh < 80 else 3


def tekion_rows(path=SERVICE_TESTS):
    """Consented Tekion service tests in harness form (no BMS reading). [] until they exist."""
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    if data.get("synthetic"):
        return []  # synthetic rows never train a model that reports performance (rule 10)
    out = []
    for r in data["rows"]:
        band = band_of(r.get("pack_kwh"))
        if band is None or r.get("age_years") is None or r.get("km") is None:
            continue
        out.append({"x": [r["age_years"], r["km"] / 10000, band], "y": r["value"], "bms": None,
                    "reg_year": r.get("year") or 0, "source": "tekion"})
    return out


def decide(report):
    """Rule 9, applied automatically: the candidate must pass on the development test and
    in grouped cross-validation."""
    dev = report["selection"].get("passes")
    cv = (report.get("selection_cv") or {}).get("passes")
    return bool(dev and cv)


def run(name, write=True, **kw):
    report = E.evaluate(name, **kw)
    report["passes_rule_9"] = decide(report)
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
