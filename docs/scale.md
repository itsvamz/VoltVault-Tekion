# Scale profile

The pilot path stays the default: one Postgres database, one API, one worker, cron. The
scale profile is the "Scale" column of TECH_PLAN "Layers and tools", runnable locally
with `docker-compose.scale.yml`. Each swap is a configuration change behind an interface,
not a rewrite. The data contracts (raw events, clean tables, the model registry) stay
the same.

None of this runs in the Vercel function. Packages for it are in `requirements-scale.txt`
(own virtual environment, `.venv-scale`), never in `api/requirements.txt`.

## Start it

```bash
python3 -m venv .venv-scale
.venv-scale/bin/pip install -r api/requirements.txt -r requirements-scale.txt
.venv/bin/python -m scripts.scale.env > .env.scale           # random local secrets, gitignored
docker compose -f docker-compose.scale.yml --env-file .env.scale --profile core up -d --wait
```

Profiles start in stages, so a laptop with little disk can run one at a time:

| Profile | Services | Host ports (127.0.0.1 only) |
| --- | --- | --- |
| `core` | Postgres 16, Redpanda (Kafka API) | 55432, 19092 |
| `lake` | Postgres, MinIO, Trino | 59000, 58080 |
| `ml` | Postgres, MinIO, MLflow | 55000 |
| `airflow` | Postgres, Airflow 3 (standalone) | 58081 |
| `serve` | Postgres, ONNX model service | 58100 |

After MinIO starts, create the buckets: `set -a; . ./.env.scale; set +a; .venv-scale/bin/python -m scripts.scale.buckets`.

The upstream `minio/minio` images can no longer be pulled from Docker Hub or quay.io;
the compose file uses Chainguard's build of the same server, pinned by digest.

## Each swap, its trigger and how to flip it

### Queue: Postgres to Kafka or Redpanda
- **Move when:** worker lag above 5 minutes at peak (alert `VoltVaultEventDelay`, docs/runbook.md).
- **Flip:** `QUEUE_BACKEND=kafka`, `KAFKA_BOOTSTRAP_SERVERS`, optional `KAFKA_TOPIC` (default `voltvault.raw-events`).
- **How it works:** `apps/api/app/platform/queue.py`. The raw events table stays the
  source of truth. The receiver and the APC pull publish a small signal (dealer and event
  ID) after the event is stored, keyed by dealer. The worker (`worker.drain_queue`) drains
  only the signalled dealers, commits offsets after the drain, and still drains every
  dealer every 5 minutes. So a lost signal delays an event; it never loses it.
- **Back:** unset `QUEUE_BACKEND`.
- **Measured on 17 Dec 2026:** not needed. Postgres stays (see "Load test" below).

### Storage: raw copy to an Iceberg lakehouse with Trino
- **Move when:** training queries slow down the app database.
- **Flip:** run `scripts/platform/lakehouse_export.py` (job `lakehouse_export`) with
  `ICEBERG_CATALOG_URI` (a Postgres database for the Iceberg SQL catalog),
  `ICEBERG_WAREHOUSE`, `OBJECT_STORE_ENDPOINT` and S3 credentials.
- **How it works:** table `voltvault.raw_events`, partitioned by dealer and received
  date; each (dealer, day) is overwritten whole, so reruns never duplicate. Trino's
  Iceberg connector reads the same JDBC catalog (`deploy/scale/trino/catalog/iceberg.properties`).
- **Back:** stop the job; the nightly JSON-lines copy (`archive.py`) keeps running.

### Transforms: Python mapping to dbt
- **Move when:** more than about 20 clean tables, or analysts join.
- **Flip:** `scripts/scale/dbt_build.py` (job `dbt_build`) with the `DBT_PG_*` variables.
- **How it works:** `dbt/` builds `vehicles`, `service_visits`, `battery_readings`
  (tool reports), `deals` and `odometer_events` from `raw_events` with the same rules as
  `apps/api/app/platform/apc.py`: EV-only, VIN check, miles to km, newest modified time
  wins. dbt tests mirror the mapping tests (unique keys, EV-only, no customer columns,
  health in range, valid VINs, miles converted). `scripts/scale/dbt_parity.py` checks dbt
  and the Python worker build identical tables. Technician-note readings need the LLM
  extractor and stay in the worker.
- **Back:** keep using the worker's tables (they are always built).

### Scheduling: cron to Airflow
- **Move when:** more than about 10 jobs with dependencies.
- **Flip:** run Airflow with `airflow/dags/` mounted.
- **How it works:** `scripts/jobs.py` is the one list of jobs and schedules. The pilot
  crontab is generated from it (`python -m scripts.jobs crontab`), and the Airflow DAGs
  are generated from the same list, with sensors for upstream jobs. Every job is
  `python -m scripts.jobs run <job>`, runnable by hand.
- **The whole chain in one run:** the DAG `voltvault_chain` (started by hand) runs every daily job in
  order, with three marked slots for the training jobs: `ml_rows`, `ml_datasets` and `ml_training`.
  To fill one, put its command in `SLOTS` in `scripts/jobs.py`. An empty slot does nothing and says so.
- **Image:** `deploy/scale/airflow/Dockerfile` adds the packages that the jobs import. Some jobs write
  reports into the repository, so `AIRFLOW_REPO` can name a copy of it. The model jobs need
  `AIRFLOW_ML_DATABASE_URL` (a local copy of the training database), and `mlflow_sync` needs the `ml` profile.

### Model versions: JSON registry to MLflow
- **Move when:** several models retrained on a schedule.
- **Flip:** `MLFLOW_TRACKING_URI`. Training and evaluation scripts then log each run's
  parameters, metrics and reports (`scripts/ml/tracking.py`; nothing happens when unset).
- **How it works:** `model_registry.json` stays the serving source. `scripts/ml/mlflow_sync.py push`
  registers each entry with an `in_use` or `challenger` alias; `pull` turns an alias
  change made in MLflow into a reviewed change to the JSON, then a deploy. `pull --check`
  exits 1 when the two differ.

### Model serving: in-process JSON to an ONNX Runtime service
- **Move when:** a model can't be exported to JSON.
- **Flip:** `scripts/scale/export_onnx.py`, then run `apps/model_service` (profile `serve`)
  and set `MODEL_SERVICE_URL` and `MODEL_SERVICE_TOKEN` on the API.
- **How it works:** same shape as the in-process models: features in, the 80% range
  (low, mid, high) out. The client (`apps/api/app/ml/model_service.py`) makes one attempt
  with a 2 s timeout. The quantile LightGBM challenger is the example; it lost rule 9, so
  it is served only here, never by the app's default path.
- **Precision:** ONNX Runtime's tree ensemble reads float32 inputs. Given the same
  float32 inputs, ONNX and the tree walker agree within 0.001 points. On raw inputs, a value
  that rounds across a split threshold takes the other branch: measured on the 549
  held-out test cars, 3 differ by more than 0.01 points (worst 0.374).

### Drift: nightly check to Evidently reports
- **Move when:** many models and dealers.
- **Flip:** job `drift_report` (`scripts/ml/drift_report.py`).
- **How it works:** per-feature distribution tests of the cars' age, odometer and measured
  health against Model H's training data, next to `drift.py`'s coverage and error alerts
  (which stay the alerting source). Real tests only. Below 30 real tests it says "Not yet
  evaluated"; synthetic readings are a separately labelled pipeline test.

## Results of the local run (15 Dec 2026)

Recorded in docs/semifinal/PROGRESS.md (Turn 10). Trino 479 read the Iceberg table
pyiceberg wrote, through the same JDBC catalog: 132 rows in 2 partitions (66 each), 132
distinct event IDs, 6 snapshots. Query:
`SELECT dealer_id, received_date, count(*), count(DISTINCT event_id) FROM iceberg.voltvault.raw_events GROUP BY 1, 2`.

## Load test: 50 events a second for 10 minutes (17 Dec 2026)

`scripts/scale/replay_events.py` sent 30,000 **synthetic** Tekion events from 24 synthetic dealers
through the real signed webhook (2 API processes) to 4 real worker processes. The full 10 minutes ran
on each queue, one after the other.

Machine: Apple M1, 8 cores, 8 GB memory, macOS 26.6. Docker had 3.8 GB. Sender, API, workers,
Postgres 17.5 and Redpanda 25.3.4 (one broker) all shared it. `WEBHOOK_DRAIN=off`, so the workers did all the work.

| | Postgres | Redpanda |
| --- | --- | --- |
| Events stored, of 30,000 sent | 30,000 | 29,999 (1 request lost its connection) |
| Left unprocessed | 0 | 0 |
| Processed a second | 49.9 | 48.7 |
| Waiting for a worker: p50, p95, max | 1.24 s, 2.44 s, 5.39 s | 1.08 s, 2.69 s, 11.03 s |
| From due to processed: p50, p95, max | 1.25 s, 2.46 s, 5.95 s | 1.34 s, 24.01 s, 102.7 s |
| Webhook answer: p50, p95, max | 0.01 s, 0.02 s, 2.62 s | 0.01 s, 22.78 s, 101.79 s |

**Postgres wins.** The plan moves to Redpanda only if the Postgres delay passes 5 minutes. The longest
was 5.39 seconds.

- Redpanda did not shorten the wait, and some webhooks stalled while their signal was sent. The cause is not known: nothing was logged, and one broker on a shared laptop is not a fair test of Redpanda. Before any switch, send the signal outside the webhook request and run this again.
- An earlier trial showed one webhook held for 60 seconds by the Kafka client. Each of its waits is now capped at 5 seconds (`queue.PUBLISH_SECONDS`).
- These are numbers for this laptop. Neon adds network time to every call and has not been measured.
- With the default `WEBHOOK_DRAIN=on`, the webhook also processes events itself, as it does today. The 10-minute run did not cover that.

```bash
export TEST_DATABASE_URL=postgresql://battery:local-demo-only@localhost:5432/voltvault_test
.venv-scale/bin/python -m scripts.scale.replay_events --queue postgres --seconds 600
.venv-scale/bin/python -m scripts.scale.replay_events --queue kafka --kafka localhost:19092 --seconds 600
```

## Airflow chain on light data (17 Dec 2026)

`voltvault_chain` ran from start to end in Airflow 3.1.5: 14 of 14 tasks passed in 85 seconds. The app
database held 132 synthetic events from 2 synthetic dealers. The training database was rebuilt
locally from the open files: 2,742 electric cars, 428 plug-in hybrids and 27 lab-tested cars.

| Task | Result |
| --- | --- |
| `reconcile`, `drift`, `learning_loop` | Passed. 198 predictions were saved in the first run |
| `lakehouse_export` | Passed. 132 rows in 2 partitions |
| `dbt_build` | Passed. 41 of 41 steps |
| `nightly_training` | Passed. 0 of 200 real battery tests, so drift is not yet evaluated |
| `drift_report`, `ro_extraction_eval`, `mlflow_sync` | Passed |
| `backup`, `retention` | Passed, but did nothing: both are off by default. Tested apart |
| `ml_rows`, `ml_datasets`, `ml_training` | Empty slots |

Three earlier runs failed and led to fixes: Airflow's `asyncpg` driver and `alembic` were missing
from the image, and the model jobs had no training database or MLflow server.
