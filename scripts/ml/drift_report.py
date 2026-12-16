"""Nightly Evidently drift report for Model H, next to drift.py (Turn 10.1, scale profile).

    DATABASE_URL=<app database> .venv-scale/bin/python -m scripts.ml.drift_report

Reference: Model H's training data (Zenodo 22643868 used EVs, the training split): age,
odometer and measured health. Current: confirmed diagnostic and independent tests in the
app database, with each car's age and odometer at the test, and Model H's error on it.
- Real tests only make the headline report (drift.is_real). Synthetic readings are run
  through the same pipeline as a separately labelled pipeline test and are never model
  performance (CLAUDE.md rule 10).
- Below MIN_ROWS real tests there is no drift claim: the report says "Not yet evaluated".
drift.py's coverage and error alerts stay the alerting source; this adds per-feature
distribution tests (Evidently's defaults) and an HTML report for people.
Writes data/ml/drift-<date>.html and .json (gitignored).
"""

import json
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/ml"
MIN_ROWS = 30
COLUMNS = ["age_years", "odometer_10k_km", "health"]
KM_PER_MILE = 1.609344


def reference_rows():
    from scripts import train_health_model as T

    train, _, _ = T.split(T.load())
    return [{"age_years": r["x"][0], "odometer_10k_km": r["x"][1], "health": r["y"]} for r in train]


def current_rows(vehicles, readings, real=True):
    """Each eligible test of one provenance as model inputs plus the measured health."""
    from apps.api.app.ml import drift

    by_id = {v["id"]: v for v in vehicles}
    out = []
    for r in readings:
        v = by_id.get(r.get("vehicle"))
        if not v or not drift.eligible(r, v) or drift.is_real(r, v) != real:
            continue
        age = drift._age(v, date.fromisoformat(r["date"]))
        if age is None:
            continue
        out.append({"age_years": age, "odometer_10k_km": float(r["miles"]) * KM_PER_MILE / 10000, "health": float(r["value"])})
    return out


def evidently_report(ref, cur, title):
    import pandas as pd
    from evidently import DataDefinition, Dataset, Report
    from evidently.presets import DataDriftPreset

    definition = DataDefinition(numerical_columns=COLUMNS)
    report = Report([DataDriftPreset()], include_tests=True)
    run = report.run(Dataset.from_pandas(pd.DataFrame(cur), data_definition=definition),
                     Dataset.from_pandas(pd.DataFrame(ref), data_definition=definition), name=title)
    return run


def summarise(run):
    """Per-column drift decision from Evidently's results, as plain JSON."""
    out = {}
    for m in run.dict()["metrics"]:
        name = m.get("metric_name") or m.get("metric_id") or ""
        cfg = m.get("config") or {}
        col = cfg.get("column")
        if col in COLUMNS and "ValueDrift" in name:
            out[col] = {"score": round(float(m["value"]), 4), "method": cfg.get("method"), "threshold": cfg.get("threshold")}
        elif "DriftedColumnsCount" in name:
            out["drifted_share"] = round(float((m.get("value") or {}).get("share", 0.0)), 4)
    return out


def build(vehicles, readings, ref=None, write=True, day=None):
    ref = ref if ref is not None else reference_rows()
    day = day or str(date.today())
    result = {"date": day, "reference": {"label": "Zenodo 22643868 training split", "rows": len(ref)}}
    for kind, real in (("real", True), ("pipeline_test_synthetic", False)):
        cur = current_rows(vehicles, readings, real=real)
        entry = {"rows": len(cur)}
        if len(cur) < MIN_ROWS:
            entry["status"] = "Not yet evaluated" if real else "Too few synthetic rows for a pipeline test"
            entry["needed"] = MIN_ROWS
        else:
            run = evidently_report(ref, cur, f"Model H drift ({kind})")
            entry["status"] = "evaluated" if real else "pipeline test (synthetic, not model performance)"
            entry["columns"] = summarise(run)
            if write:
                OUT.mkdir(parents=True, exist_ok=True)
                html = OUT / f"drift-{day}-{kind}.html"
                run.save_html(str(html))
                entry["html"] = str(html.relative_to(ROOT))
        result[kind] = entry
    return result


def main():
    from apps.api.app.store import all_records, engine

    vehicles, readings = [], []
    with Session(engine) as s:
        from sqlalchemy import text

        for (dealer,) in s.execute(text("SELECT DISTINCT dealer FROM records WHERE kind='vehicle'")):
            vehicles += all_records(s, "vehicle", dealer)
            readings += all_records(s, "reading", dealer)
    result = build(vehicles, readings)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"drift-{result['date']}.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
