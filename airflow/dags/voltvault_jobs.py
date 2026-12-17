"""VoltVault jobs as Airflow DAGs (scale profile; TECH_PLAN "Scheduling" row).

Generated from scripts/jobs.py JOBS, the same list the pilot crontab uses, so each job and
its schedule are defined once. Each DAG runs `python -m scripts.jobs run <job>` in the
repository mounted at VOLTVAULT_HOME (docker-compose.scale.yml mounts it at /opt/voltvault).
Upstream jobs ("after") become ExternalTaskSensors on the upstream's run of the same day.

`voltvault_chain` is the same daily jobs as one DAG, started by hand: to run everything once, in
order, without waiting for each schedule. It also holds the empty slots for the training jobs.
"""

import os
import sys
from datetime import datetime, timedelta

HOME = os.environ.get("VOLTVAULT_HOME", "/opt/voltvault")
sys.path.insert(0, HOME)

from airflow import DAG  # noqa: E402

try:  # Airflow 3
    from airflow.providers.standard.operators.bash import BashOperator  # noqa: E402
    from airflow.providers.standard.sensors.external_task import ExternalTaskSensor  # noqa: E402
except ImportError:  # Airflow 2
    from airflow.operators.bash import BashOperator  # noqa: E402
    from airflow.sensors.external_task import ExternalTaskSensor  # noqa: E402

from scripts.jobs import JOBS, chain  # noqa: E402

PYTHON = os.environ.get("VOLTVAULT_PYTHON", "python")
DEFAULTS = {"owner": "voltvault", "retries": 2, "retry_delay": timedelta(minutes=5)}


def minutes(cron):
    """Minute of the day of a daily 'M H * * *' schedule."""
    m, h = cron.split()[:2]
    return int(h) * 60 + int(m)


def delta(job, upstream):
    """How far the upstream daily run's logical date sits before this one's."""
    return timedelta(minutes=minutes(JOBS[job][0]) - minutes(JOBS[upstream][0]))


for name, (schedule, _, what, after) in JOBS.items():
    with DAG(
        dag_id=f"voltvault_{name}",
        description=what,
        schedule=schedule,
        start_date=datetime(2026, 12, 1),
        catchup=False,
        max_active_runs=1,
        default_args=DEFAULTS,
        tags=["voltvault"],
        params={"dealer": ""} if name == "backfill" else {},
    ) as dag:
        dealer = " --dealer '{{ params.dealer }}'" if name == "backfill" else ""
        run = BashOperator(task_id="run", bash_command=f"cd {HOME} && {PYTHON} -m scripts.jobs run {name}{dealer}")
        for upstream in after:
            ExternalTaskSensor(task_id=f"wait_for_{upstream}", external_dag_id=f"voltvault_{upstream}", external_task_id="run",
                               mode="reschedule", timeout=6 * 3600, allowed_states=["success"],
                               execution_delta=delta(name, upstream)) >> run
    globals()[dag.dag_id] = dag

with DAG(
    dag_id="voltvault_chain",
    description="Every daily job once, in order, with the slots for the training jobs",
    schedule=None,
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    max_active_tasks=1,  # a laptop runs one at a time
    default_args=dict(DEFAULTS, retries=0),
    tags=["voltvault"],
) as chain_dag:
    steps = {name: BashOperator(task_id=name, bash_command=f"cd {HOME} && {PYTHON} -m scripts.jobs run {name}") for name in chain()}
    for name, after in chain().items():
        for upstream in after:
            steps[upstream] >> steps[name]
