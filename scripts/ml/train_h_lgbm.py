"""Model H challenger 1: quantile LightGBM (Turn 9).

    OMP_NUM_THREADS=1 .venv-ml/bin/python -m scripts.ml.train_h_lgbm

- Quantiles 10/50/90, monotonic constraints: health never rises with age or odometer
  (and never falls as the BMS reading rises, in the with-reading variant). LightGBM's
  built-in quantile objective refuses monotonic constraints (it re-fits leaf values after
  the split), so the pinball loss is a custom objective (gradient q - 1{y < f}, unit
  hessian), started from the training quantile; that start is stored as `base`.
- Features: age, odometer, pack-size band and registration year (all the Zenodo file
  has; no make, model, chemistry or climate), plus the BMS reading for `h_lgbm_reading`.
- Ranges: conformalised quantile regression, margin per age group (Mondrian), using the
  harness's calibration split rather than MAPIE.
- Settings fixed before any evaluation; boosting rounds by early stopping on an inner
  20% of the training fold, never on test cars.
- Evaluated by the Turn 4 harness (5x3 grouped CV, bootstrap CIs, baselines, rule 9).
  Reports: docs/ml/reports/h_lgbm.json and h_lgbm_reading.json.
- A winner is exported to apps/api/app/data/h_lgbm.json; a loser stays listed only.
- Always writes apps/api/tests/fixtures/h_lgbm_parity.json (a small model on real rows
  with LightGBM's own predictions) for the tree-walker and monotonicity tests.
"""

import json
import os

os.environ.setdefault("OMP_NUM_THREADS", "1")

from apps.api.app.ml import h_challengers as C  # noqa: E402
from scripts import train_health_model as T  # noqa: E402
from scripts.ml import evaluate as E  # noqa: E402
from scripts.ml import h_common  # noqa: E402

DATASETS = ["zenodo-22643868", "tekion-service-tests"]
CONSENT_GATED = True  # Tekion rows come only through governance.training_rows (pooled consent)
SEED = 20261204
QUANTILES = (0.1, 0.5, 0.9)
PARAMS = {
    "learning_rate": 0.1, "num_leaves": 15, "min_data_in_leaf": 40, "lambda_l2": 1.0,
    "max_bin": 63, "verbose": -1, "num_threads": 1, "seed": SEED, "deterministic": True,
    "force_row_wise": True, "monotone_constraints_method": "advanced",
}
MAX_ROUNDS, PATIENCE = 2000, 40
OUT = h_common.ROOT / "apps/api/app/data/h_lgbm.json"
FIXTURE = h_common.ROOT / "apps/api/tests/fixtures/h_lgbm_parity.json"


def xs(r, reading, year=True):
    return C.features(r["x"][0], r["x"][1], r["x"][2], r["reg_year"] if year else None, r["bms"] if reading else None)


def constraints(reading, year=True):
    return [-1, -1, 0] + ([0] if year else []) + ([1] if reading else [])


def fit_models(train, reading, rounds=None, year=True):
    import lightgbm as lgb
    import numpy as np

    cut = int(0.8 * len(train))
    fit_rows, stop_rows = train[:cut], train[cut:]
    X = np.array([xs(r, reading, year) for r in fit_rows])
    y = np.array([r["y"] for r in fit_rows])
    models = []
    for q in QUANTILES:
        base = float(np.quantile(y, q))

        def pinball(preds, data, q=q):
            return np.where(data.get_label() < preds, 1.0 - q, -q), np.ones_like(preds)

        p = dict(PARAMS, objective=pinball, metric="quantile", alpha=q, monotone_constraints=constraints(reading, year))
        train_set = lgb.Dataset(X, y, init_score=np.full(len(y), base))
        if rounds:
            b = lgb.train(p, train_set, num_boost_round=rounds)
        else:
            Xs, ys = np.array([xs(r, reading, year) for r in stop_rows]), np.array([r["y"] for r in stop_rows])
            valid = lgb.Dataset(Xs, ys, init_score=np.full(len(ys), base), reference=train_set)
            b = lgb.train(p, train_set, num_boost_round=MAX_ROUNDS, valid_sets=[valid],
                          callbacks=[lgb.early_stopping(PATIENCE, verbose=False)])
        b.base = base
        models.append(b)
    return models


def dumped(b):
    d = b.dump_model(num_iteration=b.best_iteration or None)
    return {"base": b.base, "tree_info": d["tree_info"]}


def fit(train, cal, fine=True, reading=False, year=True):
    if not reading:
        train = train + h_common.tekion_rows()
    models = [dumped(b) for b in fit_models(train, reading, year=year)]
    raw = {"models": models, "conformal": [0.0] * len(C.GROUPS)}

    def score(r):
        lo, _, hi = C.lgbm_band(raw, xs(r, reading, year))
        return max(lo - r["y"], r["y"] - hi)

    params = {"models": models, "conformal": E._mondrian(cal, score), "groups": C.GROUPS,
              "features": ["age_years", "odometer_10k_km", "pack_band"] + (["registration_year"] if year else []) + (["bms"] if reading else []),
              "rounds": [len(m["tree_info"]) for m in models]}

    def band(r):
        return C.lgbm_band(params, xs(r, reading, year))

    band.params = {"rounds": params["rounds"], "conformal": [round(w, 3) for w in params["conformal"]]}
    band.export = params
    return band


E.CANDIDATES["h_lgbm"] = {"fit": lambda tr, ca, fine=True: fit(tr, ca, fine, False), "uses_reading": False,
                          "label": "Quantile LightGBM, no reading"}
E.CANDIDATES["h_lgbm_reading"] = {"fit": lambda tr, ca, fine=True: fit(tr, ca, fine, True), "uses_reading": True,
                                  "label": "Quantile LightGBM with the BMS reading"}


def parity_fixture(rows):
    import numpy as np

    train = rows[:600]
    probe = rows[600:640]
    models = fit_models(train, True, rounds=25)
    FIXTURE.write_text(json.dumps({
        "label": "25-round quantile LightGBM on 600 Zenodo cars, for tree-walker parity and monotonicity tests. Not model performance.",
        "features": ["age_years", "odometer_10k_km", "pack_band", "registration_year", "bms"],
        "constraints": constraints(True),
        "models": [dumped(b) for b in models],
        "probe": [xs(r, True) for r in probe],
        "lightgbm": [[b.base + float(v) for v in b.predict(np.array([xs(r, True) for r in probe]), raw_score=True)] for b in models],
    }) + "\n")


def main():
    rows = T.load()
    reports = {name: h_common.run(name, rows=rows) for name in ("h_lgbm", "h_lgbm_reading")}
    parity_fixture(rows)
    winners = [n for n, r in reports.items() if r["passes_rule_9"]]
    if winners:
        train, cal, _ = T.split(rows)
        export = {n: E.CANDIDATES[n]["fit"](train, cal).export for n in winners}
        OUT.write_text(json.dumps({"status": "in_use", "variants": export}) + "\n")
    elif OUT.exists():
        OUT.unlink()  # a model that no longer wins is not served
    print("winners:", winners or "none")


if __name__ == "__main__":
    main()
