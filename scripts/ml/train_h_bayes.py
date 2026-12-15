"""Model H challenger 2: hierarchical Bayesian model in PyMC (Turn 9).

    OMP_NUM_THREADS=1 .venv-ml/bin/python -m scripts.ml.train_h_bayes

The plan's hierarchy is model -> make -> fleet. The Zenodo file has no make or model
(docs/ml/zenodo-columns.md), so the groups are what it does have, as the turn allows:

    fleet -> powertrain (BEV, PHEV) -> pack-size band

health = b0[g] + b_age[g] * age + b_km[g] * odometer/10,000 km + b_reg[g] * (registration
year - 2021) + noise, with noise sd learned per age group (older cars scatter more).
Each band's coefficients are drawn around its powertrain's, and those around the
fleet's (non-centred). The 429 PHEV cars join training only; every reported number is
on BEV cars. Ranges are the posterior predictive 80% interval, with no conformal step,
so the small groups' ranges are the model's own; the report lists them per group.

- `h_bayes`: no reading. `h_bayes_reading`: the posterior prior fused with the car's
  BMS reading by the learned bias and noise (the incumbent's reading model, refitted).
- Settings fixed before evaluation: 2 chains x 1,000 draws after 1,000 tuning steps,
  seed 20261204. target_accept is 0.95: the first fit at 0.9 had 46 divergent draws of
  2,000 (a sampler setting, not a model choice); every report lists r-hat and divergences.
- Exported as posterior summaries (each group's coefficient means and covariance, and
  E[sd^2] per age group) for pure-Python serving (apps/api/app/ml/h_challengers.py).
"""

import json
import math
import os

os.environ.setdefault("OMP_NUM_THREADS", "1")

from apps.api.app.ml import h_challengers as C  # noqa: E402
from scripts import train_health_model as T  # noqa: E402
from scripts.ml import evaluate as E  # noqa: E402
from scripts.ml import h_common  # noqa: E402

DATASETS = ["zenodo-22643868", "tekion-service-tests"]
CONSENT_GATED = True  # Tekion rows come only through governance.training_rows (pooled consent)
SEED = 20261204
DRAWS, TUNE, CHAINS, TARGET_ACCEPT = 1000, 1000, 2, 0.95
PHEV_BANDS = {"do 9 kWh": 0, "10 - 19 kWh": 1, "20 a více kWh": 2}
BEV_LABELS = {0: "<40 kWh", 1: "40-59 kWh", 2: "60-79 kWh", 3: "80+ kWh"}
PHEV_LABELS = {0: "PHEV <10 kWh", 1: "PHEV 10-19 kWh", 2: "PHEV 20+ kWh"}
GROUP_KEYS = [f"BEV:{b}" for b in range(4)] + [f"PHEV:{b}" for b in range(3)]
OUT = h_common.ROOT / "apps/api/app/data/h_bayes.json"
FIXTURE = h_common.ROOT / "apps/api/tests/fixtures/h_bayes_parity.json"
_CACHE = {}


def phev_rows():
    """The 429 PHEV cars from the original file (data/raw, gitignored). [] if it is absent."""
    from datetime import timedelta

    from scripts.ml import prepare_zenodo as Z

    if not Z.RAW.exists():
        return []
    out = []
    for r in Z.read_rows()[1]:
        if r["typ_pohonu"] != "PHEV" or not r["odo_km"] or not r["BMS_SoH"]:
            continue
        days = int(float(r["stáří_vozidla_k_datu_testu_ve_dnech"]))
        tested = Z.excel_date(r["date_of_test"])
        out.append({"x": [days / 365.25, float(r["odo_km"]) / 10000, PHEV_BANDS[r["baterka_PHEV"]]],
                    "y": float(r["Aviloo_SoH"]), "bms": float(r["BMS_SoH"]),
                    "reg_year": (tested - timedelta(days=days)).year, "powertrain": "PHEV"})
    return out


def key(r):
    return f"{r.get('powertrain', 'BEV')}:{int(r['x'][2])}"


def xs(r):
    return C.features(r["x"][0], r["x"][1], r["x"][2], r["reg_year"])


def posterior(train, draws=DRAWS, tune=TUNE, seed=SEED):
    """Sample the hierarchy; return (export params, diagnostics, draws needed by the fixture)."""
    import numpy as np
    import pymc as pm

    rows = train
    X = np.array([C.bayes_design(xs(r)) for r in rows])
    y = np.array([r["y"] for r in rows])
    g_idx = np.array([GROUP_KEYS.index(key(r)) for r in rows])
    a_idx = np.array([C.age_group(r["x"][0]) for r in rows])
    pt_of_group = np.array([0] * 4 + [1] * 3)
    with pm.Model():
        mu_fleet = pm.Normal("mu_fleet", mu=[100.0, -1.0, -0.5, 0.0], sigma=[10.0, 2.0, 2.0, 2.0])
        tau_pt = pm.HalfNormal("tau_pt", sigma=[5.0, 1.0, 1.0, 1.0])
        z_pt = pm.Normal("z_pt", 0.0, 1.0, shape=(2, 4))
        mu_pt = pm.Deterministic("mu_pt", mu_fleet + tau_pt * z_pt)
        tau_g = pm.HalfNormal("tau_g", sigma=[3.0, 0.5, 0.5, 0.5])
        z_g = pm.Normal("z_g", 0.0, 1.0, shape=(len(GROUP_KEYS), 4))
        beta = pm.Deterministic("beta", mu_pt[pt_of_group] + tau_g * z_g)
        sigma = pm.HalfNormal("sigma", sigma=5.0, shape=len(C.GROUPS))
        mu = (X * beta[g_idx]).sum(axis=1)
        pm.Normal("y", mu=mu, sigma=sigma[a_idx], observed=y)
        trace = pm.sample(draws=draws, tune=tune, chains=CHAINS, cores=1, random_seed=seed,
                          target_accept=TARGET_ACCEPT, progressbar=False, compute_convergence_checks=False)
    post = trace.posterior
    b = post["beta"].values.reshape(-1, len(GROUP_KEYS), 4)
    mpt = post["mu_pt"].values.reshape(-1, 2, 4)
    tg2 = (post["tau_g"].values.reshape(-1, 4) ** 2).mean(axis=0)
    s2 = (post["sigma"].values.reshape(-1, len(C.GROUPS)) ** 2).mean(axis=0)
    counts = {k: int((g_idx == i).sum()) for i, k in enumerate(GROUP_KEYS)}
    groups = {}
    for i, k in enumerate(GROUP_KEYS):
        groups[k] = {"mean": b[:, i, :].mean(axis=0).tolist(), "cov": np.cov(b[:, i, :].T, bias=True).tolist(), "train_cars": counts[k]}
    # A band the model never saw borrows its powertrain's level plus the between-band spread.
    for p, name in ((0, "BEV:new"), (1, "PHEV:new")):
        groups[name] = {"mean": mpt[:, p, :].mean(axis=0).tolist(),
                        "cov": (np.cov(mpt[:, p, :].T, bias=True) + np.diag(tg2)).tolist(), "train_cars": 0}
    import arviz as az

    rhat = az.rhat(trace, var_names=["beta", "sigma"])
    diag = {"max_r_hat": round(float(max(float(rhat[v].max()) for v in rhat.data_vars)), 4),
            "divergences": int(trace.sample_stats["diverging"].values.sum()), "draws": int(b.shape[0])}
    params = {"groups": groups, "fallback": "BEV:new", "sigma": [math.sqrt(v) for v in s2], "age_groups": C.GROUPS,
              "design": ["intercept", "age_years", "odometer_10k_km", "registration_year - 2021"], "diagnostics": diag}
    return params, b, s2


def fit_posterior(train):
    k = tuple(id(r) for r in train)
    if k not in _CACHE:
        rows = train + phev_rows() + h_common.tekion_rows()
        _CACHE[k] = posterior(rows)[0]
    return _CACHE[k]


def fit(train, cal, fine=True):
    params = fit_posterior(train)

    def band(r):
        return C.bayes_band(params, xs(r), key(r))

    band.params = {"diagnostics": params["diagnostics"], "sigma_by_age_group": [round(s, 3) for s in params["sigma"]]}
    band.export = params
    return band


def fit_reading(train, cal, fine=True):
    params = fit_posterior(train)

    def prior_of(r):
        lo, mid, hi = C.bayes_band(params, xs(r), key(r))
        return mid, (hi - lo) / (2 * C.Z80)

    bias, noise = E._learn_reading(train, prior_of, fine)

    def band(r):
        mid, sd = prior_of(r)
        k = sd**2 / (sd**2 + noise**2)
        m = C.fuse(mid, sd, r["bms"], bias, noise)
        s = math.sqrt((1 - k) * sd**2)
        return m - C.Z80 * s, m, m + C.Z80 * s

    band.params = {"bias": bias, "noise_sd": noise, "diagnostics": params["diagnostics"]}
    band.export = dict(params, reading={"bias": bias, "noise_sd": noise})
    return band


E.CANDIDATES["h_bayes"] = {"fit": fit, "uses_reading": False, "label": "Hierarchical Bayesian (powertrain, pack band), no reading"}
E.CANDIDATES["h_bayes_reading"] = {"fit": fit_reading, "uses_reading": True,
                                   "label": "Hierarchical Bayesian with the BMS reading"}


def small_groups(rows):
    """Per BEV band on the development test: cars, coverage with its Wilson interval and range width."""
    from apps.api.app.ml.metrics import wilson

    train, cal, test = T.split(rows)
    band = fit(train, cal)
    out = []
    for b in range(4):
        cars = [r for r in test if int(r["x"][2]) == b]
        if not cars:
            continue
        preds = [band(r) for r in cars]
        inside = sum(lo <= r["y"] <= hi for r, (lo, _, hi) in zip(cars, preds))
        g = band.export["groups"][f"BEV:{b}"]
        out.append({"group": BEV_LABELS[b], "train_cars": g["train_cars"], "test_cars": len(cars), "inside": inside,
                    "coverage": round(inside / len(cars), 3), "coverage_wilson": wilson(inside, len(cars)),
                    "mean_width": round(sum(hi - lo for lo, _, hi in preds) / len(cars), 3),
                    "intercept_sd": round(math.sqrt(g["cov"][0][0]), 3), "age_slope_sd": round(math.sqrt(g["cov"][1][1]), 3)})
    for b, label in PHEV_LABELS.items():
        g = band.export["groups"][f"PHEV:{b}"]
        out.append({"group": label, "train_cars": g["train_cars"], "test_cars": 0,
                    "intercept_sd": round(math.sqrt(g["cov"][0][0]), 3), "age_slope_sd": round(math.sqrt(g["cov"][1][1]), 3)})
    return out


def parity_fixture(rows):
    """A short fit on 400 real cars: exported summaries plus PyMC's own posterior mean and
    predictive sd for 20 probe cars, computed from the draws."""
    import numpy as np

    train, probe = rows[:400], rows[400:420]
    params, b, s2 = posterior(train, draws=300, tune=300, seed=7)
    means, sds = [], []
    for r in probe:
        d = np.array(C.bayes_design(xs(r)))
        mu = b[:, GROUP_KEYS.index(key(r)), :] @ d
        means.append(float(mu.mean()))
        sds.append(float(math.sqrt(mu.var() + s2[C.age_group(r["x"][0])])))
    FIXTURE.write_text(json.dumps({
        "label": "Short PyMC fit on 400 Zenodo cars, for posterior-serving parity. Not model performance.",
        "params": params, "probe": [dict(x=xs(r), group=key(r)) for r in probe],
        "pymc_mean": means, "pymc_predictive_sd": sds,
    }) + "\n")


def main():
    rows = T.load()
    reports = {}
    for name in ("h_bayes", "h_bayes_reading"):
        r = h_common.run(name, rows=rows, write=False)
        if name == "h_bayes":
            r["small_groups"] = small_groups(rows)
        r["hierarchy"] = "fleet -> powertrain (BEV, PHEV) -> pack-size band; no make or model in the data"
        r["phev_training_cars"] = len(phev_rows())
        r["tekion_service_tests"] = len(h_common.tekion_rows())
        (E.REPORTS / f"{name}.json").write_text(json.dumps(r, indent=1) + "\n")
        reports[name] = r
        print(name, "rule 9:", r["passes_rule_9"])
    parity_fixture(rows)
    winners = [n for n, r in reports.items() if r["passes_rule_9"]]
    if winners:
        train, cal, _ = T.split(rows)
        OUT.write_text(json.dumps({"status": "in_use", "variants": {n: E.CANDIDATES[n]["fit"](train, cal).export for n in winners}}) + "\n")
    elif OUT.exists():
        OUT.unlink()
    print("winners:", winners or "none")


if __name__ == "__main__":
    main()
