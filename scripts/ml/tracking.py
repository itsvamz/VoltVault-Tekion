"""MLflow logging for training and evaluation scripts.

Runs go to the training database (schema `mlflow`) and their files to the training bucket, when
ML_DATABASE_URL is set. MLFLOW_TRACKING_URI overrides that, for the scale profile's own server.
With neither, nothing is logged. Each call logs one run: parameters, the dataset version, flat
numeric metrics and the given files.
"""

import json
import logging
import os
import sys

from scripts.ml import settings

log = logging.getLogger("voltvault.tracking")
EXPERIMENT = "voltvault-models"
SCHEMA = "mlflow"


def server():
    return os.getenv("MLFLOW_TRACKING_URI", "").strip()


def enabled():
    settings.load()
    return bool(server() or (os.getenv("ML_DATABASE_URL") and "pytest" not in sys.modules))


def connect():
    """mlflow, pointed at the right place, with our experiment selected."""
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    place = None
    if not server():
        from sqlalchemy import text

        from scripts.ml import db

        with db.engine().begin() as c:
            c.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        uri = db.url().update_query_dict({"options": f"-csearch_path={SCHEMA}"})
        mlflow.set_tracking_uri(uri.render_as_string(hide_password=False))
        if os.getenv("ML_STORE_URL", "").startswith("s3://"):
            place = os.environ["ML_STORE_URL"].rstrip("/") + "/mlflow"
            for theirs, ours in (("MLFLOW_S3_ENDPOINT_URL", "ML_S3_ENDPOINT"), ("AWS_ACCESS_KEY_ID", "ML_S3_KEY_ID"), ("AWS_SECRET_ACCESS_KEY", "ML_S3_SECRET")):
                os.environ[theirs] = os.environ[ours]
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        mlflow.create_experiment(EXPERIMENT, artifact_location=place)
    mlflow.set_experiment(EXPERIMENT)
    return mlflow


def flat_metrics(report, prefix=""):
    """Numeric leaves of a report as metric names (a.b.c), skipping lists."""
    out = {}
    for k, v in (report or {}).items():
        name = f"{prefix}{k}"
        if isinstance(v, bool):
            out[name] = float(v)
        elif isinstance(v, (int, float)):
            out[name] = float(v)
        elif isinstance(v, dict):
            out.update(flat_metrics(v, name + "."))
    return {k.replace(" ", "_")[:250]: v for k, v in out.items()}


def dataset_version(report):
    report = report or {}
    return report.get("dataset_version") or (report.get("dataset") or {}).get("version")


def log_run(name, params=None, report=None, artifacts=()):
    if not enabled():
        return None
    try:
        mlflow = connect()
    except ImportError:
        log.warning("mlflow is not installed (requirements-ml.txt); run %s not logged", name)
        return None
    with mlflow.start_run(run_name=name) as run:
        version = dataset_version(report)
        if version:
            mlflow.set_tag("dataset_version", version)
        mlflow.log_params({k: str(v)[:500] for k, v in (params or {}).items()})
        metrics = flat_metrics(report)
        if metrics:
            mlflow.log_metrics(metrics)
        for path in artifacts:
            if path and os.path.exists(path):
                mlflow.log_artifact(str(path))
        if report is not None:
            mlflow.log_text(json.dumps(report, indent=1, default=str), "report.json")
        return run.info.run_id
