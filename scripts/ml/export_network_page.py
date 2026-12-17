"""Copy the figures the Battery Network page shows out of docs/ml/reports into one small file that
ships with the API. `python -m scripts.ml.export_network_page`; a test checks it is current."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "docs/ml/reports"
OUT = ROOT / "apps/api/app/data/network_page.json"


def build():
    curve = json.loads((REPORTS / "finals_learning_curve.json").read_text())
    synth = json.loads((REPORTS / "finals_synthetic.json").read_text())
    keep = ("cars", "mean_abs_error", "draw_interval_95", "coverage")
    return {
        "learning_curve": {"test_cars": curve["test_cars"], "points": [{k: p.get(k) for k in keep} for p in curve["points"]]},
        "harness": {
            "synthetic": True,
            "pairs": synth["coverage_of_cars"]["cars"],
            "results": {w: {"all": r["all"]["mean_abs_error"], "cold": r["cold"]["mean_abs_error"], "coverage": r["all"]["coverage"]} for w, r in synth["results"].items()},
            "reading_coverage": synth["coverage_of_cars"],
            "faults": {k: synth["faults"][k] for k in ("faults", "injected", "caught", "recall", "precision", "good_rows", "good_rows_stopped", "good_rows_changed")},
        },
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), indent=1) + "\n")
