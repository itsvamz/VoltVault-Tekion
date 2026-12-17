"""Record every evaluated model in ml.model_version: which cars it learned from, its held-out
scores and whether it is in use.

    .venv-ml/bin/python -m scripts.ml.register_models

Reads model_registry.json and the reports it names, so nothing is typed by hand. Run it after
build_registry. ml.model_version links offer > model version > dataset version > original file.
"""

import json

from sqlalchemy import text

from scripts.ml import db, tracking
from scripts.ml.build_registry import OUT, ROOT

STATUS = {"in_use": "in_use", "retired": "retired"}


def rows(registry):
    out = []
    for m in registry["models"]:
        if not m.get("report") or not (ROOT / m["report"]).exists():
            continue
        report = json.loads((ROOT / m["report"]).read_text())
        version = tracking.dataset_version(report)
        if not version or not m.get("held_out"):
            continue
        metrics = {k: m["held_out"].get(k) for k in ("mean_abs_error", "mean_abs_error_ci", "coverage", "coverage_ci", "mean_width")}
        out.append({"model": m["id"], "version": m["version"], "dataset": version, "status": STATUS.get(m["status"], "candidate"),
                    "metrics": json.dumps(dict(metrics, label=m["held_out"]["label"])), "run_name": (ROOT / m["report"]).stem})
    return out


def last_run(mlflow, run_name, version):
    found = mlflow.search_runs(experiment_names=[tracking.EXPERIMENT], output_format="list", max_results=1,
                               filter_string=f"attributes.run_name = '{run_name}' and tags.dataset_version = '{version}'")
    return found[0].info.run_id if found else None


def main():
    mlflow = tracking.connect()
    with db.engine().begin() as c:
        known = set(c.execute(text("SELECT id FROM ml.dataset_version")).scalars())
        for r in rows(json.loads(OUT.read_text())):
            if r["dataset"] not in known:
                raise SystemExit(f"{r['model']}: dataset {r['dataset']} is not in the training database")
            c.execute(text("UPDATE ml.model_version SET status = 'retired' WHERE model = :model AND status = 'in_use' "
                           "AND (version, dataset_version) <> (:version, :dataset)"), r)
            c.execute(text(
                "INSERT INTO ml.model_version (model, version, dataset_version, mlflow_run, metrics, status) "
                "VALUES (:model, :version, :dataset, :run, :metrics, :status) ON CONFLICT (model, version, dataset_version) DO UPDATE SET "
                "mlflow_run = coalesce(excluded.mlflow_run, model_version.mlflow_run), metrics = excluded.metrics, status = excluded.status"),
                dict(r, run=last_run(mlflow, r["run_name"], r["dataset"])))
            print(f"{r['model']} {r['version']}: {r['status']}, {r['dataset']}")


if __name__ == "__main__":
    main()
