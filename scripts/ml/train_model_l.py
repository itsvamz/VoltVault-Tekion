"""Train Model L's parameters (Turn 7.2, build order task 5).

    .venv-ml/bin/python -m scripts.ml.train_model_l

Reads the `life-rwth` dataset from ML_DATABASE_URL (labelled capacity tests only, rule 1) and writes
apps/api/app/data/model_l.json for the pure-Python filter in apps/api/app/ml/model_l.py:
- noise: capacity-test noise R and process noise Q, learned with OKF (the
  Optimized-Kalman-Filter package): its SPD parameterisation of Q and R, optimised by
  gradient descent. The loop is our own because readings are irregularly spaced (F and Q
  scale with the gap), and the loss is the Gaussian likelihood of each next reading, not
  plain MSE, so the learned noise also sets calibrated ranges.
- rate prior: mean and spread of per-car least-squares slopes.
- usage adjuster: LightGBM on km a year, fast-charge share and mean temperature, predicting
  a car's slope. Parameters fixed before the run (PARAMS_LGBM). It ships only if it passed
  rule 9 in docs/ml/reports/model_l.json (evaluate_model_l.py); otherwise "adjuster" is null.
Version 2 (step 4) writes apps/api/app/data/model_l2.json. Its wear rate and the spread between
cars come from 1,645 used EVs (train_wear_rate.py) instead of these 9. Only the test noise R is
learned here: 18 steps between tests cannot also pin down how a car's wear rate wanders (in
version 1, leaving one car out moved that number from 0.002 to 57), so v2 keeps each car's rate
constant.
Also writes apps/api/tests/fixtures/lgbm_parity.json: a LightGBM model trained on synthetic
data, its JSON dump and its predictions, for the tree-walker parity test.
"""

import json
import math
import os

# LightGBM and torch each bring an OpenMP runtime; two in one process crash on macOS
# (exit 139) unless OpenMP runs single-threaded. The data is tiny, so nothing is lost.
os.environ.setdefault("OMP_NUM_THREADS", "1")
from datetime import date
from pathlib import Path

import lightgbm as lgb
import numpy as np
import torch
from okf import OKF

from apps.api.app.domain import ALLOWANCE
from apps.api.app.forecast import MODEL_NOISE
from scripts.ml import datasets
from scripts.ml.fetch_field_data import register, require_train

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ["bev-commercial-fleets"]
OUT = ROOT / "apps/api/app/data/model_l.json"
REPORT = ROOT / "docs/ml/reports/model_l.json"
PARITY = ROOT / "apps/api/tests/fixtures/lgbm_parity.json"
VERSION = "model-l-v1"
OUT2 = ROOT / "apps/api/app/data/model_l2.json"
WEAR = ROOT / "docs/ml/reports/wear_rate.json"
VERSION2 = "model-l-v2"
BAND = 0  # every RWTH car (Smart, iMiEV, iOn) has a pack under 40 kWh
SEED = 20261215
MAX_STEPS = 5000
TOLERANCE = 1e-7  # stop when the loss moves less than this over 50 steps
FEATURES = ["km_per_year", "fast_charge_share", "mean_temp_c"]
PARAMS_LGBM = {
    "objective": "regression", "num_leaves": 4, "min_data_in_leaf": 3, "learning_rate": 0.1,
    "n_estimators": 50, "min_data_in_bin": 1, "verbose": -1, "seed": SEED, "deterministic": True,
}


def load(records=None):
    """{vehicle: its capacity tests, oldest first} from the training database."""
    cars = {}
    for r in records if records is not None else datasets.load("life-rwth")[1]:
        cars.setdefault(r["extra"]["vehicle_id"], []).append(r)
    out = {}
    for car, rs in cars.items():
        rs.sort(key=lambda r: r["test_date"])
        d0 = rs[0]["test_date"]
        out[car] = [{"t": (r["test_date"] - d0).days / 365.25, "value": r["measured_health"], "date": r["test_date"].isoformat(),
                     "km": r["odometer_km"], "model": r["model"], "kind": "capacity_test"} for r in rs]
    return out


def load_usage(records=None):
    """{vehicle: usage features}, NaN where the car's log has none."""
    out = {}
    for r in records if records is not None else datasets.load("life-rwth")[1]:
        u = r["extra"]["usage"]
        if u:
            out[r["extra"]["vehicle_id"]] = [float("nan") if u[k] is None else u[k] for k in FEATURES]
    return out


def slope(rs):
    """Least-squares slope (points a year) of a car's readings; None with fewer than 2."""
    if len(rs) < 2:
        return None
    ts = [r["t"] for r in rs]
    ys = [r["value"] for r in rs]
    mt, my = sum(ts) / len(ts), sum(ys) / len(ys)
    sxx = sum((t - mt) ** 2 for t in ts)
    return sum((t - mt) * (y - my) for t, y in zip(ts, ys)) / sxx if sxx > 0 else None


def rate_prior(cars):
    slopes = [s for s in (slope(rs) for rs in cars.values()) if s is not None]
    mean = sum(slopes) / len(slopes)
    sd = (sum((s - mean) ** 2 for s in slopes) / (len(slopes) - 1)) ** 0.5 if len(slopes) > 1 else abs(mean)
    return {"mean": mean, "sd": sd, "cars": len(slopes)}


def first_prior(cars):
    """Health at a car's first test, across cars: the weak prior used before any reading."""
    firsts = [rs[0]["value"] for rs in cars.values()]
    mean = sum(firsts) / len(firsts)
    sd = (sum((v - mean) ** 2 for v in firsts) / (len(firsts) - 1)) ** 0.5
    return {"health": mean, "health_sd": sd}


def _okf():
    """OKF model with a diagonal Q: process noise on health and on the ageing rate, no
    correlation term. With a full 2x2 Q the likelihood on 18 transitions is flat along a
    ridge of strongly anti-correlated noise and the fit never settles (seen on the first
    run, 15 Dec 2026)."""
    torch.manual_seed(SEED)
    model = OKF(
        dim_x=2, dim_z=1, F=torch.eye(2, dtype=torch.double), H=torch.tensor([[1.0, 0.0]], dtype=torch.double),
        Q0=torch.diag(torch.tensor([0.5, 0.5], dtype=torch.double)),
        R0=torch.tensor([[2.6**2]], dtype=torch.double), x0=torch.zeros(2, dtype=torch.double), optimize=True, model_files_path=str(ROOT / "data/ml/okf/"),
    )
    with torch.no_grad():
        model.Q_L.zero_()
    model.Q_L.requires_grad_(False)
    return model


def _nll(model, cars, prior, learn_q=True):
    Q = OKF.get_SPD(model.Q_D, model.Q_L) if learn_q else torch.zeros((2, 2), dtype=torch.double)
    R = OKF.get_SPD(model.R_D, model.R_L)[0, 0]
    loss = torch.zeros((), dtype=torch.double)
    count = 0
    for rs in cars.values():
        own = prior(rs) if callable(prior) else prior
        x = torch.tensor([rs[0]["value"], own["mean"]], dtype=torch.double)
        P = torch.zeros((2, 2), dtype=torch.double)
        P = P + torch.diag(torch.stack([R, torch.tensor(own["sd"] ** 2, dtype=torch.double)]))
        t = rs[0]["t"]
        for r in rs[1:]:
            dt = r["t"] - t
            F = torch.tensor([[1.0, dt], [0.0, 1.0]], dtype=torch.double)
            x = F @ x
            P = F @ P @ F.T + Q * dt
            S = P[0, 0] + R
            v = r["value"] - x[0]
            loss = loss + 0.5 * (torch.log(2 * math.pi * S) + v * v / S)
            count += 1
            K = P[:, 0] / S
            x = x + K * v
            P = P - torch.outer(K, P[0, :])
            t = r["t"]
    return loss / max(count, 1), count


def fit_noise(cars, prior, max_steps=MAX_STEPS, learn_q=True):
    """Learn Q (diagonal, per year) and R (capacity tests) with OKF's parameters and Adam,
    until the loss settles (TOLERANCE over 50 steps) or max_steps."""
    model = _okf()
    if not learn_q:
        model.Q_D.requires_grad_(False)
    opt = torch.optim.Adam([p for p in model.parameters() if p.requires_grad], lr=0.05)
    history = []
    steps = 0
    for steps in range(1, max_steps + 1):
        opt.zero_grad()
        loss, _ = _nll(model, cars, prior, learn_q)
        loss.backward()
        opt.step()
        history.append(float(loss.detach()))
        if len(history) > 50 and abs(history[-51] - history[-1]) < TOLERANCE:
            break
    loss, count = _nll(model, cars, prior, learn_q)
    Q = OKF.get_SPD(model.Q_D, model.Q_L).detach().numpy() if learn_q else np.zeros((2, 2))
    R = float(OKF.get_SPD(model.R_D, model.R_L)[0, 0].detach())
    return {
        "Q": [[float(Q[0][0]), float(Q[0][1])], [float(Q[1][0]), float(Q[1][1])]], "R": R,
        "nll": float(loss.detach()), "transitions": count, "steps": steps, "converged": steps < max_steps,
    }


def wear():
    return json.loads(WEAR.read_text())["params"]


def wear_prior(w, readings):
    """The expected wear rate of one of these cars from the used-EV regression. Uses the car's own
    km a year once two readings show it, otherwise the typical car's."""
    b = w["bands"][BAND]
    km, kmpy = [(r["t"], r["km"]) for r in readings if r["km"] is not None], b["km_per_year"]
    if len(km) > 1 and km[-1][0] > km[0][0]:
        kmpy = (km[-1][1] - km[0][1]) / (km[-1][0] - km[0][0])
    return {"mean": b["wear"] + w["per_10k_km"] * kmpy / 10000, "sd": b["wear_sd"]}


def params_v2(cars, w):
    """Version 2: wear from the regression, test noise from these cars only."""
    noise = fit_noise(cars, lambda rs: wear_prior(w, rs), learn_q=False)
    return {"process_noise": [[0.0, 0.0], [0.0, 0.0]], "first_prior": first_prior(cars), "wear": w,
            "noise_sd": {"capacity_test": noise["R"] ** 0.5, "fallback": noise["R"] ** 0.5},
            "fit": {"nll_per_reading": round(noise["nll"], 4), "transitions": noise["transitions"], "steps": noise["steps"], "converged": noise["converged"]}}


def fit_adjuster(cars, usage):
    """LightGBM: per-car slope from usage features. Returns (booster, rows used)."""
    X, y = [], []
    for car, rs in cars.items():
        s = slope(rs)
        if s is not None and car in usage:
            X.append(usage[car])
            y.append(s)
    params = dict(PARAMS_LGBM)
    n = params.pop("n_estimators")
    booster = lgb.train(params, lgb.Dataset(np.array(X), np.array(y)), num_boost_round=n)
    return booster, len(X)


def params_for(cars, usage=None, with_adjuster=False):
    """Everything the serving filter needs, fitted on these cars only."""
    prior = rate_prior(cars)
    noise = fit_noise(cars, prior)
    out = {
        "rate_prior": prior, "process_noise": noise["Q"], "first_prior": first_prior(cars),
        "noise_sd": {"capacity_test": noise["R"] ** 0.5, "fallback": noise["R"] ** 0.5},
        "fit": {"nll_per_reading": round(noise["nll"], 4), "transitions": noise["transitions"],
                "steps": noise["steps"], "converged": noise["converged"], "optimizer": "Adam, lr 0.05"},
    }
    if with_adjuster:
        booster, n = fit_adjuster(cars, usage)
        out["adjuster"] = {"features": FEATURES, "cars": n, "model": booster.dump_model()}
    return out


def parity_fixture():
    """Synthetic data only (CLAUDE.md rule 10): a LightGBM model and its own predictions."""
    rng = np.random.default_rng(SEED)
    X = np.column_stack([rng.uniform(0, 30000, 200), rng.uniform(0, 1, 200), rng.uniform(-5, 30, 200)])
    X[rng.choice(200, 15, replace=False), 1] = np.nan
    y = -1 - X[:, 0] / 20000 - 2 * np.nan_to_num(X[:, 1]) + 0.03 * X[:, 2] + rng.normal(0, 0.2, 200)
    params = dict(PARAMS_LGBM, min_data_in_leaf=5)
    n = params.pop("n_estimators")
    booster = lgb.train(params, lgb.Dataset(X, y), num_boost_round=n)
    probe = np.vstack([X[:40], [[np.nan, 0.5, 10.0], [12000.0, np.nan, np.nan], [0.0, 0.0, 0.0]]])
    PARITY.parent.mkdir(parents=True, exist_ok=True)
    PARITY.write_text(json.dumps({
        "synthetic": True,
        "label": "Synthetic fixture for tree-walker parity. Not model performance.",
        "model": booster.dump_model(),
        "inputs": [[None if math.isnan(v) else float(v) for v in row] for row in probe],
        "lightgbm_predictions": [float(v) for v in booster.predict(probe)],
    }) + "\n")


def app_source_noise():
    """Reading kinds with no labelled data keep the app's documented noise (not learned)."""
    return {s: round(((a / 2) ** 2 + MODEL_NOISE**2) ** 0.5, 3) for s, a in ALLOWANCE.items()}


def write_v2(cars, report, n):
    w = wear()
    p = params_v2(cars, w)
    OUT2.write_text(json.dumps({
        "version": VERSION2, "as_of": date.today().isoformat(),
        "status": "in_use" if report.get("selection_v2", {}).get("passes") else "challenger",
        "datasets": DATASETS + w["datasets"], "dataset_versions": [datasets.current_id("life-rwth"), w["dataset_version"]],
        "labelled_vehicles": n, "wear": {k: w[k] for k in ("version", "train_cars", "bands", "per_10k_km", "start_sd")},
        "process_noise": p["process_noise"], "capacity_test_sd": round(p["noise_sd"]["capacity_test"], 3), "fit": p["fit"],
        "note": f"Wear rate learned from {w['train_cars']:,} used EVs measured once each; tested on {n} cars with repeat tests",
    }, indent=1) + "\n")


def main():
    for i in DATASETS:
        require_train(i, register())
    cars = load()
    usage = load_usage()
    p = params_for(cars)
    report = json.loads(REPORT.read_text()) if REPORT.exists() else {}
    adjuster_kept = bool(report.get("adjuster", {}).get("passes"))
    n = len(cars)
    model = {
        "version": VERSION,
        "as_of": date.today().isoformat(),
        "status": "in_use" if report.get("selection", {}).get("passes") else "challenger",
        "labelled_vehicles": n,
        "datasets": DATASETS,
        "dataset_version": datasets.current_id("life-rwth"),
        "note": f"Noise learned from {n} labelled vehicles",
        "health_unit": "% of the best tested pack of the same model in the training data",
        "rate_prior": {k: round(v, 4) if isinstance(v, float) else v for k, v in p["rate_prior"].items()},
        "process_noise": [[round(v, 5) for v in row] for row in p["process_noise"]],
        "noise_sd": {
            "capacity_test": round(p["noise_sd"]["capacity_test"], 3),
            "fallback": round(p["noise_sd"]["capacity_test"], 3),
            "app_sources_not_learned": app_source_noise(),
        },
        "first_prior": {k: round(v, 3) for k, v in p["first_prior"].items()},
        "fit": p["fit"],
        "domain": {
            "readings_span_years": [0.0, round(max(rs[-1]["t"] for rs in cars.values()), 2)],
            "odometer_km": [min(r["km"] for rs in cars.values() for r in rs if r["km"] is not None),
                            max(r["km"] for rs in cars.values() for r in rs if r["km"] is not None)],
            "models": sorted({rs[0]["model"] for rs in cars.values()}),
            "markets": ["Germany (care-service fleet, 2014 to 2016)"],
        },
        "adjuster": None,
        "adjuster_note": "Not kept: it did not pass rule 9" if report else "Not evaluated yet",
    }
    if adjuster_kept:
        booster, used = fit_adjuster(cars, usage)
        model["adjuster"] = {"features": FEATURES, "cars": used, "model": booster.dump_model()}
        model["adjuster_note"] = "Kept: passed rule 9"
    OUT.write_text(json.dumps(model, indent=1) + "\n")
    write_v2(cars, report, n)
    parity_fixture()
    print(json.dumps({k: model[k] for k in ("status", "rate_prior", "process_noise", "noise_sd", "fit", "adjuster_note")}, indent=1))


if __name__ == "__main__":
    main()
