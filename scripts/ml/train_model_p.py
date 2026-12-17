"""Train Model P and export it for pure-Python serving (Turn 8, step 3 of run_model_p.sh).

    .venv-ml/bin/python -m scripts.ml.train_model_p [--data PATH] [--report PATH] [--out PATH]

Reads the exported trade-ins and the evaluation report. Model P goes "in_use" only when
the report says the data-volume gate and the ship rules passed on real trade-ins;
otherwise apps/api/app/data/model_p.json records the status and the reason, carries no
coefficients, and pricing keeps the rule.

When in use: statsmodels WLS (HC1 intervals) of log ACV on the measured trade-ins,
weighted by inverse propensity of being measured, fitted on every month; the 90% range
uses the conformal log-residual quantiles from the report.

Always writes apps/api/tests/fixtures/model_p_parity.json: a fit on synthetic data with
a known health effect, its coefficients and statsmodels' own predictions, so the tests
can check that the JSON serving reproduces statsmodels (synthetic, not performance).
"""

import argparse
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

from apps.api.app.ml import hedonic as H
from scripts.ml.evaluate_model_p import REPORT, VERSION, load

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "apps/api/app/data/model_p.json"
PARITY = ROOT / "apps/api/tests/fixtures/model_p_parity.json"
DATASETS = ["tekion-trade-ins", "tekion-service-tests"]
CONSENT_GATED = True  # reads only rows exported through governance.training_rows
SEED = 20261215


def fit_in_use(rows, report):
    import numpy as np
    import statsmodels.api as sm

    measured = [r for r in rows if r["measured"]]
    spec = H.spec_for(measured)
    w, _, _ = H.ipw_weights(rows)
    X = np.array(H.design(measured, spec))
    y = np.array([math.log(r["acv"]) for r in measured])
    res = sm.WLS(y, X, weights=np.array(w)).fit(cov_type="HC1")
    i = H.names(spec).index("health")
    return {
        "spec": spec, "names": H.names(spec), "beta": [float(b) for b in res.params],
        "health_ci95": [float(x) for x in res.conf_int(0.05)[i]],
        "residual_quantiles_90": report["held_out"]["conformal_log_quantiles"],
        "rows": len(measured),
    }


def synthetic_rows(n=400, seed=SEED, health_effect=0.012):
    """Synthetic trade-ins with a known health effect, for the parity fixture and tests."""
    rng = random.Random(seed)
    models = ["Chevrolet Bolt EV", "Nissan Leaf", "Tesla Model 3"]
    level = {"Chevrolet Bolt EV": 0.0, "Nissan Leaf": -0.25, "Tesla Model 3": 0.35}
    rows = []
    start = date(2025, 1, 1)
    for k in range(n):
        m = models[k % 3]
        age = rng.uniform(1, 8)
        miles = age * rng.uniform(8000, 14000)
        health = 100 - 1.6 * age - miles / 40000 + rng.gauss(0, 3)
        when = start + timedelta(days=rng.randint(0, 540))
        log_acv = 10.4 + level[m] - 0.09 * age - 0.025 * miles / 10000 + health_effect * (health - 90) + rng.gauss(0, 0.05)
        rows.append({
            "trade_id": f"syn-{k}", "vin": f"SYN{k:014d}", "date": when.isoformat(), "model": m, "region": ["a", "b"][k % 2],
            "age_years": age, "miles": miles, "health": health, "health_sd": 1.0, "measured": True, "synthetic": True,
            "acv": math.exp(log_acv),
        })
    return rows


def parity_fixture():
    import numpy as np
    import statsmodels.api as sm

    rows = synthetic_rows()
    spec = H.spec_for(rows)
    X = np.array(H.design(rows, spec))
    y = np.array([math.log(r["acv"]) for r in rows])
    res = sm.OLS(y, X).fit()
    probe = rows[:25]
    PARITY.parent.mkdir(parents=True, exist_ok=True)
    PARITY.write_text(json.dumps({
        "synthetic": True,
        "label": "Synthetic fixture for JSON-serving parity. Not model performance.",
        "params": {"spec": spec, "names": H.names(spec), "beta": [float(b) for b in res.params],
                   "residual_quantiles_90": [-0.08, 0.08], "status": "in_use", "version": "parity-fixture"},
        "rows": probe,
        "statsmodels_predictions": [float(math.exp(v)) for v in res.predict(np.array(H.design(probe, spec)))],
    }, indent=1) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, help="a synthetic file (export_trade_ins --include-synthetic)")
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    data = load(args.data)
    report = json.loads(args.report.read_text())
    if data.get("synthetic") and args.out.resolve() == OUT.resolve():
        raise SystemExit("Refusing to write app parameters from synthetic rows (CLAUDE.md rule 10)")
    model = {
        "version": VERSION, "as_of": date.today().isoformat(), "gate": report["gate"],
        "target": report["target"], "synthetic": bool(data.get("synthetic")), "dataset_version": data.get("dataset_version"),
    }
    ready = report.get("status") == "evaluated" and (report.get("ship") or {}).get("passes")
    if ready:
        model.update(status="in_use" if not data.get("synthetic") else "synthetic_check", reason=None, **fit_in_use(data["rows"], report))
    elif report.get("status") == "evaluated":
        failed = [k.replace("_", " ") for k, v in report["ship"].items() if k != "passes" and not v]
        model.update(status="challenger", reason="it did not pass the ship rules (" + ", ".join(failed) + ")")
    else:
        model.update(status="insufficient_data", reason="it needs more measured trade-ins")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(model, indent=1) + "\n")
    parity_fixture()
    print(model["status"], "-", model["gate"]["label"])


if __name__ == "__main__":
    main()
