"""Scale-profile pieces that run without the scale services (Turn 10.1): job schedule
shared by cron and Airflow, lakehouse row mapping, MLflow switch, drift report gating."""

import json
import re
import types
from datetime import datetime, timezone

import pytest

from scripts import jobs
from scripts.ml import drift_report, tracking
from scripts.platform import lakehouse_export as lake


def test_every_scheduled_job_has_a_valid_cron_and_known_upstreams():
    cron = re.compile(r"^(\*/\d+|\d+|\*) (\d+|\*) \* \* (\*|\d)$")
    for name, (schedule, cmd, what, after) in jobs.JOBS.items():
        assert what and cmd[1] == "-m"
        assert schedule is None or cron.match(schedule), name
        for up in after:
            assert up in jobs.JOBS
            # an Airflow sensor waits for the upstream's run of the same day, so it runs first
            h = lambda s: int(s.split()[1]) * 60 + int(s.split()[0])  # noqa: E731
            assert h(schedule) > h(jobs.JOBS[up][0]), (name, up)
    assert {"backfill", "reconcile", "nightly_training", "drift", "ro_extraction_eval"} <= set(jobs.JOBS)


def test_pilot_crontab_runs_the_same_jobs_without_scale_services():
    tab = jobs.crontab("/srv/vv")
    assert "scripts.jobs run drift" in tab and "scripts.jobs run reconcile" in tab and "scripts.jobs run ro_extraction_eval" in tab
    assert "lakehouse_export" not in tab and "mlflow_sync" not in tab and ".venv-scale" not in tab
    assert jobs.command("backfill", dealer="d1")[-2:] == ["--dealer", "d1"]


def test_lakehouse_row_keeps_the_payload_and_partitions_by_dealer_and_day():
    raw = {"id": "r1", "dealer_id": "d1", "source": "apc", "event_id": "e1", "type": "inventory.updated", "occurred_at": None,
           "received_at": "2026-12-14T23:59:59+00:00", "payload": json.dumps({"synthetic": True, "data": {"vin": "X"}}),
           "status": "done", "attempts": "2", "processed_at": "2026-12-15T00:00:01+00:00"}
    row = lake.to_row(raw)
    assert row["received_date"].isoformat() == "2026-12-14" and row["received_at"].tzinfo == timezone.utc
    assert row["synthetic"] is True and row["attempts"] == 2 and row["payload"] == raw["payload"]
    assert set(row) == set(lake.COLUMNS)
    naive = lake.to_row(dict(raw, received_at="2026-12-14T10:00:00", payload="not json"))
    assert naive["received_at"] == datetime(2026, 12, 14, 10, tzinfo=timezone.utc) and naive["synthetic"] is False


def test_mlflow_logging_is_off_unless_configured(monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    assert tracking.log_run("x", report={"a": 1}) is None
    assert tracking.flat_metrics({"dev_test": {"coverage": 0.8, "ci": [1, 2], "label": "t"}, "passes": True}) == {
        "dev_test.coverage": 0.8, "passes": 1.0}


def test_drift_report_never_claims_drift_from_synthetic_or_too_few_tests():
    vehicles = [{"id": "v1", "year": 2021, "in_service": "2021-03-01", "stock": "DEMO-1", "synthetic": True},
                {"id": "v2", "year": 2020, "in_service": "2020-06-01", "stock": "A1"}]
    readings = [{"vehicle": "v1", "date": "2026-11-01", "value": 90, "miles": 30000, "source": "OEM diagnostic tool",
                 "status": "confirmed", "synthetic": True},
                {"vehicle": "v2", "date": "2026-11-02", "value": 88, "miles": 40000, "source": "OEM diagnostic tool", "status": "confirmed"}]
    out = drift_report.build(vehicles, readings, ref=[], write=False, day="2026-12-15")
    assert out["real"]["status"] == "Not yet evaluated" and out["real"]["needed"] == drift_report.MIN_ROWS
    assert "columns" not in out["real"] and "columns" not in out["pipeline_test_synthetic"]
    real = drift_report.current_rows(vehicles, readings, real=True)
    synth = drift_report.current_rows(vehicles, readings, real=False)
    assert len(real) + len(synth) <= 2 and all(r["health"] != 90 for r in real)


def test_mlflow_pull_follows_the_in_use_alias_without_writing(monkeypatch):
    from scripts.ml import mlflow_sync

    class Client:
        def get_model_version_by_alias(self, name, alias):
            if name == "voltvault-H":
                return types.SimpleNamespace(tags={"registry_version": "2"})
            raise LookupError

    monkeypatch.setitem(__import__("sys").modules, "mlflow", types.SimpleNamespace(MlflowClient=Client))
    reg = {"models": [{"id": "H", "version": "2", "status": "challenger"}, {"id": "h_lgbm", "version": "1", "status": "in_use"}]}
    changes = mlflow_sync.pull(registry=reg)
    assert changes == [{"id": "H", "from": "challenger", "to": "in_use"}, {"id": "h_lgbm", "from": "in_use", "to": "challenger"}]


@pytest.mark.parametrize("status,alias", [("in_use", "in_use"), ("challenger", "challenger"), ("listed", "challenger")])
def test_registry_status_maps_to_an_mlflow_alias(status, alias):
    from scripts.ml import mlflow_sync

    assert mlflow_sync.alias_for(status) == alias and mlflow_sync.name("reading_correction") == "voltvault-reading-correction"

