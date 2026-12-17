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
AGENT_VERSION = "appraisal-agent-v2"  # apps/api/app/agent/__init__.py VERSION; a test keeps them equal
WILSON = ("inside", "coverage_wilson")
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


def failed(reasons):
    bad = ("not at least", "does not exclude", "is wider", "is lower", "drops more")
    return [r for r in reasons if any(b in r for b in bad)]


def challenger(model_id, name, role, report, method, training, domain):
    """A Turn 9 Model H challenger, judged by rule 9 on the development test and in 5x3 CV."""
    r = json.loads((REPORTS / f"{report}.json").read_text())
    cv = r["selection_cv"]
    why = failed(cv["reasons"]) or failed(r["selection"]["reasons"])
    note = ("Passed rule 9 on the development test and in cross-validation" if r["passes_rule_9"]
            else "Lost rule 9: " + "; ".join(why))
    return {
        "id": model_id, "name": name, "role": role, "version": f"{report}-v1",
        "status": "in_use" if r["passes_rule_9"] else "challenger", "method": method,
        "training": training, "domain": domain, **held_out(report), "selection_cv": cv, "note": note,
    }


def life(method, selection=None):
    """Held-out block for a remaining-life method from docs/ml/reports/model_l.json."""
    path = REPORTS / "model_l.json"
    r = json.loads(path.read_text())
    m = r["methods"][method]
    ho = r["held_out"]
    baselines = [
        {"model": k, "label": b["name"], "in_use": k == r["selection"]["incumbent"], **{x: b[x] for x in KEYS + WILSON}}
        for k, b in r["methods"].items()
        if k != method
    ]
    return {
        "report": str(path.relative_to(ROOT)),
        "held_out": {
            "label": f"{ho['vehicles']} fleet vehicles in Germany with dynamometer capacity tests, 2014 to 2016",
            "sample": f"{ho['vehicles']} cars, 2014 to 2016 European fleet",
            "rows": m["rows"],
            "kind": "leave one vehicle out, each car's last test hidden (not a locked test)",
            "target_coverage": 0.8,
            **{k: m[k] for k in KEYS + WILSON},
            "by_age_group": [{k: g.get(k) for k in ("from_years", "cars", "coverage", "coverage_ci")} for g in m["by_age_group"]],
        },
        "watch": r["watch"],
        "cross_validation": None,
        "selection": r[selection] if selection else None,
        "baselines": baselines,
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
    l_params = json.loads((ROOT / "apps/api/app/data/model_l.json").read_text())
    l2_params = json.loads((ROOT / "apps/api/app/data/model_l2.json").read_text())
    life_report = json.loads((REPORTS / "model_l.json").read_text())
    knee = json.loads((REPORTS / "knee_research.json").read_text())
    p_report = json.loads((REPORTS / "model_p.json").read_text())
    value = json.loads((REPORTS / "car_value.json").read_text())
    new, old = (value["plain"][m]["all"] for m in ("lightgbm", "regression"))
    p_params = json.loads((ROOT / "apps/api/app/data/model_p.json").read_text())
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
        challenger("H-lgbm", "Battery health: quantile LightGBM", "Challenger to Model H, no reading", "h_lgbm",
                   "Quantile LightGBM (10/50/90), monotonic in age and odometer; age, odometer, pack band, registration year; conformal margin per age group",
                   dict(zenodo, rows_used="train split, seed 20261204; consented Tekion service tests when they exist"), domain),
        challenger("H-lgbm-reading", "Battery health: quantile LightGBM with reading", "Challenger to the reading correction", "h_lgbm_reading",
                   "Quantile LightGBM with the BMS reading as a fifth input (monotonic: a higher reading never lowers health); conformal margin per age group",
                   dict(zenodo, rows_used="train split, seed 20261204"), domain),
        challenger("H-hybrid", "Battery health: LightGBM under 7 years, linear from 7, with reading", "Challenger to the reading correction", "h_hybrid_reading",
                   "Quantile LightGBM with the BMS reading for cars under 7 years; the model in use from 7 years, where the data has only 111 cars; conformal margin per age group",
                   dict(zenodo, rows_used="train split, seed 20261204"), domain),
        challenger("H-bayes", "Battery health: hierarchical Bayesian", "Challenger to Model H, no reading", "h_bayes",
                   "PyMC hierarchy fleet, powertrain (BEV, PHEV), pack band (no make or model in the data); noise per age group; posterior predictive 80% range",
                   dict(zenodo, rows_used="train split, seed 20261204, plus the file's 428 usable PHEV cars for training only"), domain),
        challenger("H-bayes-reading", "Battery health: hierarchical Bayesian with reading", "Challenger to the reading correction", "h_bayes_reading",
                   "The Bayesian estimate fused with the BMS reading by a learned bias and noise; posterior 80% range",
                   dict(zenodo, rows_used="train split, seed 20261204"), domain),
        challenger("reading-by-band", "Reading correction per pack band", "Challenger to the reading correction", "reading_by_band",
                   "Learned bias and noise of the BMS reading per pack band (OKF objective, Model L's Kalman update), pooled below 100 cars",
                   dict(zenodo, rows_used="train split, seed 20261204"), domain),
        challenger("reading-by-age", "Reading correction per age group", "Challenger to the reading correction", "reading_by_age",
                   "Learned bias and noise of the BMS reading per age group (OKF objective, Model L's Kalman update), pooled below 100 cars",
                   dict(zenodo, rows_used="train split, seed 20261204"), domain),
        {
            "id": "L", "name": "Remaining life", "role": "Years and miles to 80% and 70%, with ranges",
            "version": "bayes-v1 / remaining-life-v2", "status": "retired" if life_report["selection_v2"]["passes"] else "in_use",
            "method": "Bayesian line: Model H's expectation for this car as the prior, updated by its confirmed readings; life from the forecast's crossing times",
            "training": {"datasets": ["zenodo-22643868"], "note": "The prior comes from Model H. Held-out test on the fleet cars is anchored at each car's first test, because their in-service dates are not in the data"},
            "domain": domain,
            **life("bayes_line"),
            "note": "{inside} of {rows} held-out tests fell inside its 80% range. Nine cars cannot support a model change".format(
                inside=life_report["methods"]["bayes_line"]["inside"], rows=life_report["methods"]["bayes_line"]["rows"]),
            "planned": "Version 2 (below) takes over once it passes the selection rule",
        },
        {
            "id": "L-v2", "name": "Remaining life: wear rate from used EVs", "role": "Challenger to the Bayesian line: the same line, with the spread of wear rates learned",
            "version": l2_params["version"], "status": l2_params["status"],
            "method": "Kalman filter on health and wear rate. The wear rate and how much it differs between cars come from a PyMC regression by pack band, so the range widens with time; test noise learned with OKF on repeat tests",
            "training": {"datasets": l2_params["datasets"], "cars": l2_params["wear"]["train_cars"], "note": l2_params["note"]},
            "domain": domain,
            **life("model_l2", "selection_v2"),
            "note": ("Passed the selection rule" if l2_params["status"] == "in_use" else "Lost rule 9: " + "; ".join(failed(life_report["selection_v2"]["reasons"])))
            + ". Interval score (lower is better) {} against {}".format(life_report["methods"]["model_l2"]["interval_score"], life_report["methods"]["bayes_line"]["interval_score"]),
        },
        {
            "id": "L-kalman", "name": "Remaining life: Kalman filter challenger", "role": "Challenger to the Bayesian line: years and miles to 80% and 70%, route chances",
            "version": l_params["version"], "status": "challenger" if not life_report["selection"]["passes"] else "in_use",
            "method": "Two-state Kalman filter (health, ageing rate). Reading and process noise learned with OKF on labelled capacity tests; prior ageing rate from the same cars",
            "training": {"datasets": l_params["datasets"], "cars": l_params["labelled_vehicles"], "note": l_params["note"]},
            "domain": l_params["domain"],
            **life("model_l", "selection"),
            "planned": "Re-test on Tekion repeat service tests; the usage adjuster (LightGBM) was not kept",
        },
        {
            "id": "L-knee", "name": "Remaining life: knee prior (research)", "role": "Late-life capacity drop from lab cells",
            "version": "knee-research", "status": "research",
            "method": "BatteryML baselines and a PBT/BatteryLife knee prior, compared on the field data",
            "training": {"datasets": [], "note": "Lab data licence not cleared, so nothing was run"},
            "domain": {"note": "Lab cells, not road vehicles"},
            **dict(not_evaluated, note=knee["reason"]),
        },
        {
            "id": "P", "name": "Fair trade-in price", "role": "Battery adjustment to trade-in value; 90% offer range",
            "version": "forecast-pricing-v3", "status": "in_use",
            "method": "Rule: capacity lost in 3 years, down to 70%, x pack kWh x replacement cost per kWh / 100, plus the chance of falling below 70% without warranty cover x the cost of a new pack, minus the same for a typical car. Dealer sales calibration after 300 measured sales",
            "training": {"datasets": [], "note": "No training data: a dealer policy rule. BNEF pack price as the default cost per kWh (a lower bound)."},
            "domain": {"note": "Any car with a known pack size; otherwise a flat dealer rate"},
            **not_evaluated,
            "planned": "Model P (hedonic trade-in value) replaces the rule once it passes its ship rules",
        },
        {
            "id": "P-hedonic", "name": "Trade-in value: hedonic Model P", "role": "Value of one health point for this car and a 90% offer range, from measured trade-ins",
            "version": p_report["version"], "status": "in_use" if p_params.get("status") == "in_use" else "challenger",
            "method": "Log trade-in value (ACV) on age, mileage, model, region, month and health; statsmodels; propensity weighting for which cars get measured; errors-in-variables correction for estimated health; LightGBM as the alternative",
            "training": {"datasets": [], "note": p_report["gate"]["label"] + " (consented Tekion trade-ins joined to readings; synthetic sandbox deals never count)"},
            "domain": {"note": "Not trained"} if p_params.get("status") != "in_use" else {"models": sorted(p_report["gate"]["per_model"])},
            **dict(not_evaluated, note=p_report["reason"].replace("; the plan needs", ". The plan needs")),
            "planned": "Train and test once 300 measured trade-ins arrive; hold out the latest 3 months",
        },
        {
            "id": "P-car-value", "name": "Car value from adverts", "role": "What sellers ask for a car like this one: a possible reference beside the manager's starting value",
            "version": value["version"], "status": "challenger",
            "method": "Quantile LightGBM on the asking price: make, model, age, mileage, power and country; tested against a plain regression",
            "training": {"datasets": ["autoscout24-2025-11", "germany-used-cars-2023"], "note": f"{value['dataset']['used']:,} used electric cars"},
            "domain": {"note": "European asking prices in euros, not US trade-in values"},
            **dict(not_evaluated, report="docs/ml/reports/car_value.json",
                   tested=f"{new['median_error_percent']}% median price error",
                   note=f"{new['median_error_percent']}% median price error against {old['median_error_percent']}% for the regression, on cars it had not seen. "
                        f"Lost rule 9: {'; '.join(failed(value['reasons'])[:1])}"),
            "planned": "Recent prices from the dealer's own country",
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
