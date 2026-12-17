"""Load test and job chain (FULL_PLAN step 11). Every event is synthetic."""

import subprocess
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text

from apps.api.app import main
from apps.api.app.platform import queue, schema, worker
from scripts import jobs


def test_a_broker_problem_holds_a_webhook_for_seconds_not_a_minute(monkeypatch):
    made = {}
    kafka = type("kafka", (), {"KafkaProducer": lambda **kw: made.update(kw)})
    monkeypatch.setitem(__import__("sys").modules, "kafka", kafka)
    queue.KafkaQueue(bootstrap="x").producer()
    assert made["max_block_ms"] == 5000


def test_the_webhook_can_leave_the_work_to_the_workers(monkeypatch):
    from apps.api.tests.test_platform import SECRET as hook, inventory, send

    monkeypatch.setenv("APC_WEBHOOK_SECRET", hook)
    from apps.api.app.platform import dealers

    d = "drain-" + uuid.uuid4().hex[:8]
    dealers.connect(d)
    client = TestClient(main.app)

    def waiting():
        with schema.scoped(d, write=False) as c:
            return c.execute(text("SELECT COUNT(*) FROM raw_events WHERE dealer_id=:d AND status='pending'"), {"d": d}).scalar()

    assert send(client, d, inventory(d, "e1")).status_code == 200
    assert waiting() == 0  # as today
    monkeypatch.setenv("WEBHOOK_DRAIN", "off")
    send(client, d, inventory(d, "e2", modified="2026-11-02T10:00:00Z"))
    assert waiting() == 1 and worker.drain(d)["processed"] == 1
    schema.purge(d)


def test_the_chain_has_every_daily_job_and_marked_slots(monkeypatch):
    chain = jobs.chain()
    assert {"reconcile", "learning_loop", "nightly_training"} <= set(chain) and set(jobs.SLOTS) <= set(chain)
    assert "worker_pass" not in chain and all(up in chain for after in chain.values() for up in after)
    out = subprocess.run(jobs.command("ml_training"), capture_output=True, text=True)
    assert out.returncode == 0 and "not filled yet" in out.stdout
    assert not any(slot in jobs.crontab() for slot in jobs.SLOTS)
    monkeypatch.setenv("VOLTVAULT_PY", "/opt/jobs/bin/python")
    assert jobs.command("reconcile")[0] == "/opt/jobs/bin/python" and jobs.command("dbt_build")[0] == jobs.SCALE
