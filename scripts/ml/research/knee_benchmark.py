"""Knee research track (Turn 7.4): BatteryML baselines and a PBT/BatteryLife knee prior.

    .venv-ml/bin/python -m scripts.ml.research.knee_benchmark

Research only, never a build step (TECH_PLAN "Model L"). A knee prior may enter Model L
only after it lowers held-out error on the labelled field data (docs/ml/reports/model_l.json).

The script runs nothing on lab data unless its licence allows it. On 15 Dec 2026:
- batterylife (the lab cells) and pbt (the model trained on them) are `not-cleared`:
  BatteryLife states no dataset licence, and each of its 16 source datasets keeps its own
  terms. So no lab data is downloaded or used.
- batteryml is `benchmark-only` code (MIT), with nothing cleared to run it on.
It writes docs/ml/reports/knee_research.json with the status and what would unblock it.
"""

import json
from datetime import date
from pathlib import Path

from scripts.ml.fetch_field_data import register

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "docs/ml/reports/knee_research.json"
NEEDS = {
    "batterylife": "lab cells for the knee prior",
    "pbt": "pretrained knee model",
    "batteryml": "remaining-life baselines (code)",
}
RUNNABLE = {"batterylife": {"train", "benchmark-only"}, "pbt": {"train", "benchmark-only"}, "batteryml": {"train", "benchmark-only"}}


def status(table=None):
    table = table or register()
    uses = {i: table.get(i, "not in register") for i in NEEDS}
    blocked = [i for i, u in uses.items() if u not in RUNNABLE[i] and i != "batteryml"]
    return uses, blocked


def main():
    uses, blocked = status()
    report = {
        "track": "research",
        "as_of": date.today().isoformat(),
        "status": "not_run" if blocked else "ready",
        "datasets": {i: {"use": u, "role": NEEDS[i]} for i, u in uses.items()},
        "blocked_by": blocked,
        "results": None,
        "enters_model_l": False,
        "reason": (
            "Not run: the lab data's licence is not cleared (" + ", ".join(blocked) + "). "
            "Nothing was downloaded or evaluated."
            if blocked else "Licences allow a research run; it has not been run yet."
        ),
        "unblock": "Confirm the terms of each BatteryLife source dataset and update docs/data-licences.md. "
        "Then run the BatteryML baselines and a knee prior, and compare on the field data in "
        "docs/ml/reports/model_l.json. The knee prior enters Model L only if held-out error drops.",
    }
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    print(report["status"], "-", report["reason"])


if __name__ == "__main__":
    main()
