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
