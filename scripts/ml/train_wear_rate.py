"""How fast batteries wear and how much that differs between cars (step 4, for Model L v2).

    OMP_NUM_THREADS=1 .venv-ml/bin/python -m scripts.ml.train_wear_rate

PyMC regression on the training split of the 2,742 used EVs:

    health = start[band] + (wear[band] + per_km * km_per_year) * age + noise
    noise sd = sqrt(start_sd^2 + (wear_sd[band] * age)^2)

`wear_sd` is how much the yearly wear differs between cars, so the spread grows with age. Pack
bands are drawn around a common value, so a small band borrows from the others. Version 1 of
Model L took this spread from 9 cars (5.34 points a year), which made its ranges too wide.

Limit: these are different cars at one moment, not the same cars over time. Differences between
models and model years sit inside `wear_sd`.

Settings fixed before the run: 2 chains x 1,000 draws after 1,000 tuning steps, target_accept
0.99 (at 0.95, 2 of 2,000 draws diverged; a sampler setting, not a model choice), seed 20261204.
Writes docs/ml/reports/wear_rate.json: posterior means, diagnostics, and the spread checked on the
549 development cars. train_model_l.py puts the means in the app's parameter file.
"""

import json
import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
from datetime import date  # noqa: E402

from apps.api.app.ml import metrics  # noqa: E402
from scripts import train_health_model as T  # noqa: E402
from scripts.ml import h_common, tracking  # noqa: E402

DATASETS = ["zenodo-22643868"]
SEED, DRAWS, TUNE, CHAINS, TARGET_ACCEPT = 20261204, 1000, 1000, 2, 0.99
BANDS = 4
Z80 = 1.2815515655446004
VERSION = "wear-rate-v1"
REPORT = h_common.ROOT / "docs/ml/reports/wear_rate.json"


def sample(train, draws=DRAWS, tune=TUNE, seed=SEED):
    import arviz as az
    import numpy as np
    import pymc as pm

    age, km, band = (np.array([r["x"][i] for r in train]) for i in range(3))
    band = band.astype(int)
    y = np.array([r["y"] for r in train])
    with pm.Model():
        start_mu, start_tau = pm.Normal("start_mu", 100.0, 5.0), pm.HalfNormal("start_tau", 3.0)
        wear_mu, wear_tau = pm.Normal("wear_mu", -1.5, 1.5), pm.HalfNormal("wear_tau", 0.5)
        start = pm.Deterministic("start", start_mu + start_tau * pm.Normal("z_start", 0.0, 1.0, shape=BANDS))
        wear = pm.Deterministic("wear", wear_mu + wear_tau * pm.Normal("z_wear", 0.0, 1.0, shape=BANDS))
        per_km = pm.Normal("per_km", -0.5, 1.0)
        log_mu, log_tau = pm.Normal("log_mu", -0.5, 1.0), pm.HalfNormal("log_tau", 0.5)
        wear_sd = pm.Deterministic("wear_sd", pm.math.exp(log_mu + log_tau * pm.Normal("z_sd", 0.0, 1.0, shape=BANDS)))
        start_sd = pm.HalfNormal("start_sd", 3.0)
        pm.Normal("y", mu=start[band] + wear[band] * age + per_km * km, sigma=pm.math.sqrt(start_sd**2 + (wear_sd[band] * age) ** 2), observed=y)
        trace = pm.sample(draws=draws, tune=tune, chains=CHAINS, cores=1, random_seed=seed, target_accept=TARGET_ACCEPT,
                          progressbar=False, compute_convergence_checks=False)
    names = ["start", "wear", "per_km", "wear_sd", "start_sd"]
    flat = {n: trace.posterior[n].values.reshape(CHAINS * draws, -1) for n in names}
    rhat, ess = az.rhat(trace, var_names=names), az.ess(trace, var_names=names)
    diagnostics = {"draws": CHAINS * draws, "divergences": int(trace.sample_stats["diverging"].values.sum()),
                   "max_r_hat": round(max(float(rhat[n].max()) for n in names), 4), "min_ess": round(min(float(ess[n].min()) for n in names))}
    return flat, diagnostics


def export(train, flat, diagnostics, dataset_version):
    def row(b):
        cars = [r for r in train if int(r["x"][2]) == b]
        years = sum(r["x"][0] for r in cars)
        lo, hi = (float(v) for v in _quantiles(flat["wear_sd"][:, b]))
        return {"start": round(float(flat["start"][:, b].mean()), 4), "wear": round(float(flat["wear"][:, b].mean()), 4),
                "wear_sd": round(float(flat["wear_sd"][:, b].mean()), 4), "wear_sd_90": [round(lo, 3), round(hi, 3)],
                "km_per_year": round(10000 * sum(r["x"][1] for r in cars) / years), "train_cars": len(cars)}

    return {"version": VERSION, "as_of": date.today().isoformat(), "datasets": DATASETS, "dataset_version": dataset_version, "train_cars": len(train),
            "bands": [row(b) for b in range(BANDS)], "per_10k_km": round(float(flat["per_km"].mean()), 4), "start_sd": round(float(flat["start_sd"].mean()), 4),
            "diagnostics": diagnostics,
            "note": f"Learned from {len(train):,} used EVs measured once each: different cars at one moment, not one car over time"}


def _quantiles(values):
    import numpy as np

    return np.quantile(values, [0.05, 0.95])


def predict(p, r):
    b = p["bands"][int(r["x"][2])]
    mid = b["start"] + b["wear"] * r["x"][0] + p["per_10k_km"] * r["x"][1]
    sd = (p["start_sd"] ** 2 + (b["wear_sd"] * r["x"][0]) ** 2) ** 0.5
    return mid - Z80 * sd, mid, mid + Z80 * sd


def main():
    rows = T.load()
    train, _, test = T.split(rows)
    flat, diagnostics = sample(train)
    params = export(train, flat, diagnostics, rows.version)
    report = {
        "model": "wear_rate", "version": VERSION, "dataset": {"id": DATASETS[0], "version": rows.version}, "params": params,
        "spread_check": {"label": "Does the spread fit other cars? 549 held-out cars from Czechia, Slovakia and Poland (development test), no reading",
                         "target_coverage": 0.8, **metrics.summarize([(i, r["y"], *predict(params, r), r["x"][0]) for i, r in enumerate(test)], seed=T.SEED)},
    }
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    tracking.log_run("wear_rate", params={"draws": DRAWS, "tune": TUNE, "chains": CHAINS}, report=report, artifacts=[REPORT])
    print(json.dumps(params, indent=1))
    c = report["spread_check"]
    print(c["mean_abs_error"], c["coverage"], c["mean_width"], [(g["from_years"], g["cars"], g["coverage"]) for g in c["by_age_group"]])


if __name__ == "__main__":
    main()
