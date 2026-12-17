"""Nightly model checks (TECH_PLAN production requirements, pilot footprint).

    DATABASE_URL=<app database> .venv/bin/python -m scripts.ml.nightly [--skip-eval]

1. Drift: for every dealer in the app database, compare Model H's predictions with the
   real confirmed diagnostic and independent tests (apps/api/app/ml/drift.py). Synthetic
   demo readings are reported separately as a pipeline test and never alert. With
   LEARNING_LOOP=on an alert also marks Model H for retraining (retrain_marks).
2. Evaluation: re-run the evaluation report for the models in use and rebuild the model
   registry, so the held-out numbers stay reproducible.
3. Repair-order extraction: re-run the extraction evaluation on the labelled note set
   (synthetic) and rewrite docs/ml/reports/ro_extraction.json (scripts/platform/ro_eval.py).

Writes data/ml/nightly-<date>.json (gitignored) and exits with status 1 when any drift
alert fires, so a scheduler (cron) can email the result.

Schedule: run once a night, off-peak, as a scheduled container job or local cron, e.g.
    15 2 * * *  cd /srv/voltvault && .venv/bin/python -m scripts.ml.nightly
It is not a Vercel Cron job: the evaluation needs the scripts/ folder and runs longer than
a request should, and the plan keeps training and evaluation outside the Vercel function.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

DATASETS = ["zenodo-22643868"]
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/ml"
IN_USE = ["linear", "linear_reading"]


def run_drift():
    from apps.api.app import switches
    from apps.api.app.ml.drift import drift, mark
    from apps.api.app.store import all_records, dealers, engine

    results = {}
    with Session(engine) as s:
        for dealer in dealers(s):
            vehicles = all_records(s, "vehicle", dealer)
            if not vehicles:
                continue
            results[dealer] = drift(
                vehicles,
                all_records(s, "reading", dealer),
            )
            if switches.learning():
                results[dealer]["marked_for_retraining"] = mark(s, dealer, results[dealer])
        s.commit()
    return results


def run_evaluation():
    from scripts.ml import build_registry, evaluate

    summary = {}
    for name in IN_USE:
        report = evaluate.evaluate(name)
        (evaluate.REPORTS / f"{name}.json").write_text(json.dumps(report, indent=1) + "\n")
        t = report["dev_test"]
        summary[name] = {k: t[k] for k in ("mean_abs_error", "mean_abs_error_ci", "coverage", "coverage_ci")}
    build_registry.main()
    return summary


def run_ro_extraction():
    from scripts.platform import ro_eval

    report = ro_eval.evaluate()
    ro_eval.REPORT.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    fields = {f: {k: s[k] for k in ("precision", "recall")} for f, s in report["per_field"].items()}
    return {"label": ro_eval.LABEL, "per_field": fields}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Nightly drift check and evaluation report")
    ap.add_argument("--skip-eval", action="store_true", help="Drift only")
    args = ap.parse_args(argv)
    result = {"date": str(date.today()), "drift": run_drift()}
    if not args.skip_eval:
        result["evaluation"] = run_evaluation()
        result["ro_extraction"] = run_ro_extraction()
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"nightly-{result['date']}.json"
    path.write_text(json.dumps(result, indent=1) + "\n")
    alerts = {d: r["alerts"] for d, r in result["drift"].items() if r["alerts"]}
    for dealer, r in result["drift"].items():
        print(f"{dealer}: {r['headline']}, coverage {r['coverage']}, error {r['mean_abs_error']}, {r['status']}")
        if r["pipeline_test"]:
            print(f"  pipeline test on {r['pipeline_test']['readings']} synthetic readings (not model performance)")
    print("wrote", path)
    return 1 if alerts else 0


if __name__ == "__main__":
    sys.exit(main())
