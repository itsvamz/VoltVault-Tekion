"""MLflow registry <-> model_registry.json (Turn 10.1, scale profile).

    MLFLOW_TRACKING_URI=http://localhost:5000 .venv-scale/bin/python -m scripts.ml.mlflow_sync push
    MLFLOW_TRACKING_URI=... .venv-scale/bin/python -m scripts.ml.mlflow_sync pull [--check]

push: every entry in apps/api/app/data/model_registry.json becomes an MLflow run (params,
      held-out metrics, its report and model file as artefacts) and a version of the
      registered model "voltvault-<id>", aliased "in_use" or "challenger".
pull: model_registry.json stays the serving source (the Vercel function reads it). pull
      sets each entry's status from the MLflow alias, so a promotion made in MLflow becomes
      a reviewed change to the JSON, then a deploy. --check only reports differences and
      exits 1 if there are any.
"""

import argparse
import json
import sys
from pathlib import Path

from scripts.ml import tracking

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "apps/api/app/data/model_registry.json"
MODEL_FILES = {"H": "apps/api/app/data/health_model.json", "reading_correction": "apps/api/app/data/health_model.json",
               "L-kalman": "apps/api/app/data/model_l.json", "P-hedonic": "apps/api/app/data/model_p.json"}
ALIASES = ("in_use", "challenger")


def name(entry_id):
    return "voltvault-" + entry_id.replace("_", "-")


def alias_for(status):
    return "in_use" if status == "in_use" else "challenger"


def push(registry=None):
    import mlflow
    from mlflow import MlflowClient

    reg = registry or json.loads(REGISTRY.read_text())
    client = MlflowClient()
    mlflow.set_experiment(tracking.EXPERIMENT)
    out = {}
    for m in reg["models"]:
        held = m.get("held_out") or {}
        with mlflow.start_run(run_name=f"{m['id']} {m['version']}") as run:
            mlflow.log_params({"id": m["id"], "version": m["version"], "status": m["status"], "method": str(m.get("method"))[:500]})
            metrics = {k: float(held[k]) for k in ("mean_abs_error", "coverage", "mean_width", "rows") if isinstance(held.get(k), (int, float))}
            if metrics:
                mlflow.log_metrics(metrics)
            for path in (m.get("report"), MODEL_FILES.get(m["id"])):
                if path and (ROOT / path).exists():
                    mlflow.log_artifact(str(ROOT / path))
            mlflow.log_text(json.dumps(m, indent=1, default=str), "registry_entry.json")
            run_id = run.info.run_id
        rm = name(m["id"])
        try:
            client.get_registered_model(rm)
        except Exception:  # noqa: BLE001 - not registered yet
            client.create_registered_model(rm, description=m.get("role") or "")
        mv = client.create_model_version(rm, source=f"runs:/{run_id}/registry_entry.json", run_id=run_id,
                                         tags={"registry_version": m["version"], "status": m["status"]})
        client.set_registered_model_alias(rm, alias_for(m["status"]), mv.version)
        out[m["id"]] = {"model": rm, "version": mv.version, "alias": alias_for(m["status"])}
    return out


def pull(check=False, registry=None):
    from mlflow import MlflowClient

    client = MlflowClient()
    reg = registry or json.loads(REGISTRY.read_text())
    changes = []
    for m in reg["models"]:
        rm = name(m["id"])
        try:
            in_use = client.get_model_version_by_alias(rm, "in_use")
        except Exception:  # noqa: BLE001 - no in_use alias
            in_use = None
        want = "in_use" if in_use is not None and in_use.tags.get("registry_version") == m["version"] else None
        if want == "in_use" and m["status"] != "in_use":
            changes.append({"id": m["id"], "from": m["status"], "to": "in_use"})
            m["status"] = "in_use"
        elif want is None and m["status"] == "in_use":
            changes.append({"id": m["id"], "from": "in_use", "to": "challenger"})
            m["status"] = "challenger"
    if changes and not check and registry is None:
        REGISTRY.write_text(json.dumps(reg, indent=1) + "\n")
    return changes


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["push", "pull"])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if not tracking.enabled():
        raise SystemExit("Set MLFLOW_TRACKING_URI (the scale profile's MLflow server)")
    if args.action == "push":
        print(json.dumps(push(), indent=1))
        return 0
    changes = pull(check=args.check)
    print(json.dumps({"changes": changes}, indent=1))
    return 1 if (args.check and changes) else 0


if __name__ == "__main__":
    sys.exit(main())
