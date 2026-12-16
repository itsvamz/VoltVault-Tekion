"""Evaluate repair-order battery extraction on the labelled note set (synthetic).

    .venv/bin/python -m scripts.platform.ro_eval            # writes docs/ml/reports/ro_extraction.json

The 500 notes in data/sandbox/ro_notes_labelled.jsonl are templated and synthetic
(scripts/sandbox/generate.py). The scores measure the extractor on those templates only:
they are not real-world performance, and the rule parser was written alongside the
templates, so its scores are an upper bound for it. TECH_PLAN asks for 500 hand-labelled
real repair orders before extraction runs at scale; that set does not exist yet.

Per field: precision = correct / extracted, recall = correct / labelled (non-null labels).
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTES = ROOT / "data" / "sandbox" / "ro_notes_labelled.jsonl"
REPORT = ROOT / "docs" / "ml" / "reports" / "ro_extraction.json"
FIELDS = ("value", "unit", "tool", "date", "measurement_type")
# CLAUDE.md rule 10: every place these scores appear carries this label.
LABEL = "Synthetic notes, upper bound, not real-world performance"


def _same(field, got, want):
    if field == "value" and got is not None and want is not None:
        return abs(float(got) - float(want)) < 1e-6
    return got == want


def evaluate(notes=None, llm=None):
    from apps.api.app.platform import ro_extract

    notes = notes if notes is not None else [json.loads(line) for line in NOTES.read_text().splitlines() if line.strip()]
    stats = {f: {"extracted": 0, "labelled": 0, "correct": 0} for f in FIELDS}
    extractors, charge_as_health, health_candidates, health_labelled = {}, 0, 0, 0
    for n in notes:
        got = ro_extract.extract(n["note"], llm=llm)
        extractors[got["extractor"]] = extractors.get(got["extractor"], 0) + 1
        want = n["labels"]
        for f in FIELDS:
            if got.get(f) is not None:
                stats[f]["extracted"] += 1
            if want[f] is not None:
                stats[f]["labelled"] += 1
            if got.get(f) is not None and _same(f, got.get(f), want[f]):
                stats[f]["correct"] += 1
        if got["decision"] == "candidate":
            health_candidates += 1
            if want["measurement_type"] == "charge_level":
                charge_as_health += 1
        if want["measurement_type"] == "health":
            health_labelled += 1
    per_field = {
        f: {
            "precision": round(s["correct"] / s["extracted"], 3) if s["extracted"] else None,
            "recall": round(s["correct"] / s["labelled"], 3) if s["labelled"] else None,
            **s,
        }
        for f, s in stats.items()
    }
    return {
        "dataset": "data/sandbox/ro_notes_labelled.jsonl",
        "notes": len(notes),
        "synthetic": True,
        "label": LABEL,
        "extractor": max(extractors, key=extractors.get),
        "extractors": extractors,
        "per_field": per_field,
        "health_candidates": health_candidates,
        "health_labelled": health_labelled,
        "charge_level_accepted_as_health": charge_as_health,
        "caveat": "The rule parser and the note templates were written together, so rule-parser scores are an upper bound. Real performance needs the 500 hand-labelled real repair orders TECH_PLAN asks for.",
    }


def main(argv=None):
    report = evaluate()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(f"Repair-order extraction ({LABEL}):")
    for f, s in report["per_field"].items():
        print(f"{f:17} precision {s['precision']}  recall {s['recall']}")
    print("charge level accepted as health:", report["charge_level_accepted_as_health"])
    print("extractor:", report["extractor"], "| wrote", REPORT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
