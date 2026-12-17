# Airflow with a second Python environment for the jobs, so their packages and Airflow's never mix.
FROM apache/airflow:slim-3.1.5-python3.12
USER root
RUN mkdir /opt/jobs && chown airflow /opt/jobs
USER airflow
COPY api/requirements.txt /tmp/api.txt
COPY deploy/scale/airflow/jobs.txt /tmp/jobs.txt
RUN python -m venv /opt/jobs \
 && /opt/jobs/bin/pip install --no-cache-dir --no-compile -q -r /tmp/api.txt -r /tmp/jobs.txt \
 && PYTHONDONTWRITEBYTECODE=1 /opt/jobs/bin/python -c "import fastapi, pyiceberg, pyarrow, mlflow, evidently, dbt.cli.main, psycopg2"
# Airflow's own drivers for its database.
RUN pip install --no-cache-dir -q psycopg2-binary==2.9.11 asyncpg==0.30.0
