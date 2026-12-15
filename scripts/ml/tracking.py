"""Optional MLflow logging for training and evaluation scripts (Turn 10.1, scale profile).

Does nothing unless MLFLOW_TRACKING_URI is set, so the pilot path is unchanged. When set,
each call logs one run: parameters, flat numeric metrics and the given files as artefacts.
"""

import json
import logging
import os

log = logging.getLogger("voltvault.tracking")
EXPERIMENT = "voltvault-models"


def enabled():
    return bool(os.getenv("MLFLOW_TRACKING_URI", "").strip())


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


def log_run(name, params=None, report=None, artifacts=()):
    if not enabled():
        return None
    try:
        import mlflow
    except ImportError:
        log.warning("MLFLOW_TRACKING_URI is set but mlflow is not installed (requirements-scale.txt); run %s not logged", name)
        return None
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=name) as run:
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
