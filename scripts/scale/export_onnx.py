"""Export the quantile LightGBM challenger (Turn 9) to ONNX for the model service
(Turn 10.1, scale profile).

    .venv-scale/bin/python -m scripts.scale.export_onnx [--variant h_lgbm_reading] [--out data/model_service]

Trains on the same split and settings as scripts/ml/train_h_lgbm.py (fixed before any
evaluation), converts each quantile booster with onnxmltools, and writes:
  <out>/<variant>.q10.onnx, .q50.onnx, .q90.onnx   the trees (raw score)
  <out>/<variant>.json                           base per quantile, the conformal margins
                                                 per age group, feature names, and the
                                                 tree walker's export for parity checks
The challenger lost rule 9 (docs/ml/reports/h_challengers.json), so it is served only by
the scale profile's model service and never by the app's default path. Files go to
data/ (gitignored).
"""

import argparse
import json
import os
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")

ROOT = Path(__file__).resolve().parents[2]


def convert(booster, n_features):
    """ONNX graph of a LightGBM booster's raw score. The custom pinball objective is not
    a LightGBM objective name (the model text has no objective line), so it is labelled
    'regression' first, which has no output transform; the
    trees and the raw sum are unchanged (the start value `base` is added by the service)."""
    import lightgbm as lgb
    import onnxmltools
    from onnxmltools.convert.common.data_types import FloatTensorType

    text = booster.model_to_string(num_iteration=booster.best_iteration or None)
    lines = [line for line in text.splitlines() if not line.startswith("objective=")]
    lines.insert(lines.index(next(x for x in lines if x.startswith("max_feature_idx="))) + 1, "objective=regression")
    plain = lgb.Booster(model_str="\n".join(lines) + "\n")
    plain.params["objective"] = "regression"  # onnxmltools reads the objective from the params too
    return onnxmltools.convert_lightgbm(plain, initial_types=[("x", FloatTensorType([None, n_features]))], target_opset=15,
                                        zipmap=False)


def main():
    from scripts import train_health_model as T
    from scripts.ml import train_h_lgbm as L

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--variant", default="h_lgbm_reading", choices=["h_lgbm", "h_lgbm_reading"])
    ap.add_argument("--out", default=str(ROOT / "data/model_service"))
    args = ap.parse_args()
    reading = args.variant == "h_lgbm_reading"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    rows = T.load()
    train, cal, _ = T.split(rows)
    band = L.fit(train, cal, reading=reading)
    params = band.export
    fit_rows = train if reading else train + L.h_common.tekion_rows()
    boosters = L.fit_models(fit_rows, reading)
    n = len(params["features"])
    names = []
    for q, b in zip(L.QUANTILES, boosters):
        name = f"{args.variant}.q{int(q * 100)}.onnx"
        (out / name).write_bytes(convert(b, n).SerializeToString())
        names.append(name)
    meta = {
        "variant": args.variant,
        "status": "challenger",
        "label": L.E.CANDIDATES[args.variant]["label"],
        "features": params["features"],
        "quantiles": list(L.QUANTILES),
        "onnx": names,
        "base": [b.base for b in boosters],
        "conformal": params["conformal"],
        "groups": params["groups"],
        "walker": {"models": [L.dumped(b) for b in boosters], "conformal": params["conformal"], "groups": params["groups"]},
        "report": f"docs/ml/reports/{args.variant}.json",
    }
    (out / f"{args.variant}.json").write_text(json.dumps(meta) + "\n")
    print(json.dumps({"wrote": [str(out / x) for x in names + [f"{args.variant}.json"]], "rounds": [len(m["tree_info"]) for m in meta["walker"]["models"]]}, indent=1))


if __name__ == "__main__":
    main()
