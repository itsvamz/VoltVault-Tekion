"""Write apps/api/app/data/model_registry.json from the evaluation reports.

    .venv/bin/python -m scripts.ml.build_registry

Run scripts.ml.evaluate for each health candidate first. Every held-out number here is
copied from a report in docs/ml/reports/, never typed by hand. Models without a held-out
evaluation say so ("Not yet evaluated").
"""

import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "docs/ml/reports"
HEALTH = ROOT / "apps/api/app/data/health_model.json"
OUT = ROOT / "apps/api/app/data/model_registry.json"
AGENT_VERSION = "appraisal-agent-v1"  # apps/api/app/agent/__init__.py VERSION; a test keeps them equal
KEYS = ("mean_abs_error", "mean_abs_error_ci", "coverage", "coverage_ci", "mean_width", "mean_width_ci")


def held_out(name):
    path = REPORTS / f"{name}.json"
    r = json.loads(path.read_text())
    t = r["dev_test"]
    cv = r.get("cross_validation") or {}
    return {
        "report": str(path.relative_to(ROOT)),
        "held_out": {
            "label": "549 held-out cars from Czechia, Slovakia and Poland",
            "kind": "development test (already used to choose a model; not a locked test)",
            "target_coverage": 0.8,
            **{k: t[k] for k in KEYS},
            "by_age_group": [{k: g.get(k) for k in ("from_years", "cars", "coverage", "coverage_ci")} for g in t["by_age_group"]],
        },
        "cross_validation": {"folds": cv.get("folds"), "repeats": cv.get("repeats"), **{k: cv.get(k) for k in KEYS}} if cv else None,
        "selection": r.get("selection"),
        "baselines": [{k: b[k] for k in ("model", "label", "in_use", *KEYS)} for b in r.get("baselines", [])],
    }


def main():
    h = json.loads(HEALTH.read_text())
    d = h["domain"]
    domain = {
        "ages_years": d["age_years"],
        "odometer_km": [0, round(d["odometer_10k_km"][1] * 10000)],
        "markets": ["Czechia", "Slovakia", "Poland"],
        "models": "Not recorded in the data (no make or model column)",
        "powertrain": "Battery-electric only",
    }
    zenodo = {"datasets": ["zenodo-22643868"], "cars": h["split"]["train"] + h["split"]["calibration"] + h["split"]["test"]}
    not_evaluated = {"baselines": None, "report": None, "held_out": None, "cross_validation": None, "selection": None, "note": "Not yet evaluated"}
    models = [
        {
            "id": "H", "name": "Battery health", "role": "Health % today with an 80% range (90% for pricing)",
            "version": h["method"], "status": "in_use", "method": "Linear regression on age, odometer and pack-size band, Mondrian conformal ranges per age group",
            "training": dict(zenodo, rows_used="train + calibration splits, seed 20261204"), "domain": domain,
            **held_out("linear"),
        },
        {
            "id": "reading_correction", "name": "Dashboard reading correction", "role": "Combines Model H's estimate with the car's BMS reading",
            "version": "reading-model-v1", "status": "in_use",
            "method": f"Learned bias ({h['reading_model']['bias']}) and noise ({h['reading_model']['noise_sd']}) of the BMS reading, then conformal ranges",
            "training": dict(zenodo, rows_used="train + calibration splits, seed 20261204"), "domain": domain,
            **held_out("linear_reading"),
        },
        {
            "id": "H-gbm", "name": "Battery health: gradient boosting challenger", "role": "Challenger to Model H on the same inputs",
            "version": "gbm-quantile-v1", "status": "retired", "method": "Quantile gradient boosting with conformal ranges",
            "training": dict(zenodo, rows_used="train split, seed 20261204"), "domain": domain,
            **held_out("gradient_boosting"),
        },
        {
            "id": "L", "name": "Remaining life", "role": "Years and miles to 80% and 70%, with ranges",
            "version": "bayes-v1 / remaining-life-v2", "status": "in_use",
            "method": "Bayesian line: Model H's expectation for this car as the prior, updated by its confirmed readings; life from the forecast's crossing times",
            "training": {"datasets": ["zenodo-22643868"], "note": "The prior comes from Model H. No real repeat-test trajectories yet."},
            "domain": domain,
            **not_evaluated,
            "planned": "State-space degradation model (Turn 7), tested on held-out vehicles with real repeat capacity tests",
        },
        {
            "id": "P", "name": "Fair trade-in price", "role": "Battery adjustment to trade-in value; 90% offer range",
            "version": "forecast-pricing-v2", "status": "in_use",
            "method": "Rule: (forecast health in 3 years - typical car of the same age and mileage) x pack kWh x replacement cost per kWh / 100. Dealer sales calibration after 300 measured sales",
            "training": {"datasets": [], "note": "No training data: a dealer policy rule. BNEF pack price as the default cost per kWh (a lower bound)."},
            "domain": {"note": "Any car with a known pack size; otherwise a flat dealer rate"},
            **not_evaluated,
            "planned": "Hedonic trade-in value model (Turn 8) on Tekion trade-ins joined to measured health",
        },
        {
            "id": "agent", "name": "Appraisal agent", "role": "Runs H, L and P, drafts the explanation and waits for a manager's approval before anything goes to Tekion",
            "version": AGENT_VERSION, "status": "in_use",
            "method": "LangGraph state graph with a checkpoint in the app database and a human approval step; LangChain tools wrap the model functions; an LLM, when configured, drafts text only and every number must match a tool output",
            "training": {"datasets": [], "note": "Not a model: it computes no numbers. Every number comes from H, L or P."},
            "domain": {"note": "Any vehicle; the models it calls apply their own domain guards"},
            **dict(not_evaluated, note="Not a model, so there is nothing to evaluate. Graph paths and the number-match check are tested in apps/api/tests/test_agent.py"),
            "planned": "Repair-order extraction (build order task 11) is built (Turn 6). Its extraction scores are on synthetic notes, upper bound, not real-world performance; 500 hand-labelled real repair orders are still needed",
        },
    ]
    OUT.write_text(json.dumps({"as_of": date.today().isoformat(), "models": models}, indent=1) + "\n")
    print("wrote", OUT.relative_to(ROOT), [m["id"] for m in models])


if __name__ == "__main__":
    main()
