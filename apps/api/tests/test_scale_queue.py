"""Queue interface (Turn 10.1): Postgres by default, Kafka/Redpanda by configuration.
Unit tests use fakes; the Redpanda round trip runs only when KAFKA_BOOTSTRAP_SERVERS is set
(docker-compose.scale.yml), so the default suite needs no broker."""

import os
import uuid

import pytest

from apps.api.app.platform import queue, worker


class Recording(queue.PostgresQueue):
    name = "recording"

    def __init__(self, signals=None):
        self.published, self.signals, self.commits = [], signals, 0

    def publish(self, dealer, event_id):
        self.published.append((dealer, event_id))

    def signalled_dealers(self, max_messages=500, timeout_ms=1000):
        return self.signals

    def commit(self):
        self.commits += 1


@pytest.fixture(autouse=True)
def fresh_queue():
    queue.reset(None)
    yield
    queue.reset(None)


def test_backend_comes_from_configuration(monkeypatch):
    monkeypatch.delenv("QUEUE_BACKEND", raising=False)
    assert queue.backend().name == "postgres"
    monkeypatch.setenv("QUEUE_BACKEND", "kafka")
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "broker:9092")
    q = queue.backend()
    assert q.name == "kafka" and q.bootstrap == "broker:9092" and q.topic == "voltvault.raw-events"
    monkeypatch.setenv("QUEUE_BACKEND", "sqs")
    with pytest.raises(ValueError, match="postgres or kafka"):
        queue.backend()


def test_kafka_signal_failure_is_logged_not_raised(caplog):
    class Broken:
        def send(self, *a, **k):
            raise ConnectionError("broker down")

    q = queue.KafkaQueue(producer=Broken())
    q.publish("d1", "e1")  # the event is already durable; the fallback drain will process it
    assert "fallback drain will pick it up" in caplog.text


def test_kafka_signals_are_keyed_by_dealer_and_offsets_commit_after_the_drain():
    sent = []

    class Producer:
        def send(self, topic, key, value):
            sent.append((topic, key, value["dealer"], value["id"]))

        def flush(self, timeout):
            pass

    class Msg:
        def __init__(self, dealer):
            self.value = {"dealer": dealer, "id": "x"}

    class Consumer:
        commits = 0

        def poll(self, timeout_ms, max_records):
            return {"p0": [Msg("b"), Msg("a")], "p1": [Msg("b")]}

        def commit(self):
            Consumer.commits += 1

    q = queue.KafkaQueue(topic="t", producer=Producer(), consumer=Consumer())
    q.publish("a", "e1")
    assert sent == [("t", "a", "a", "e1")]
    assert q.signalled_dealers() == ["a", "b"]
    q.commit()
    assert Consumer.commits == 1


def test_worker_drains_only_signalled_dealers_then_falls_back_to_all(monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "drain", lambda dealer=None, limit=200, **k: calls.append(dealer) or {"processed": 1, "outcomes": {"done": 1}})
    worker._LAST_FULL[0] = 0.0
    q = Recording(signals=["a", "b"])
    clock = [1000.0]
    first = worker.drain_queue(q, clock=lambda: clock[0])
    assert first["fallback"] and calls == [None]  # the first pass is a full drain
    calls.clear()
    clock[0] += 10
    second = worker.drain_queue(q, clock=lambda: clock[0])
    assert not second["fallback"] and calls == ["a", "b"] and second["processed"] == 2 and q.commits == 2
    calls.clear()
    clock[0] += queue.FALLBACK_SECONDS
    assert worker.drain_queue(q, clock=lambda: clock[0])["fallback"] and calls == [None]
    calls.clear()
    assert worker.drain_queue(Recording(signals=None))["fallback"]  # Postgres: always every dealer


def test_receiver_signals_only_after_a_durable_store(monkeypatch):
    import json
    import time

    from apps.api.app import store
    from apps.api.app.platform import apc, dealers, governance, receiver, schema

    store.migrate()
    schema.migrate()
    monkeypatch.setenv("APC_WEBHOOK_SECRET", "s3cret")
    q = Recording()
    queue.reset(q)
    dealer = "q-" + uuid.uuid4().hex[:6]
    dealers.connect(dealer)
    try:
        body = json.dumps({"eventId": "ev-1", "eventType": "inventory.updated", "dealerId": dealer, "occurredAt": "2026-11-01T10:00:00Z",
                           "data": {"id": "i1", "vin": "SBX9EV00000000001", "fuelType": "ELECTRIC", "modifiedTime": "2026-11-01T10:00:00Z"}}).encode()
        stamp = str(int(time.time()))
        headers = {apc.SIGNATURE_HEADER: receiver.sign("s3cret", stamp, body), apc.TIMESTAMP_HEADER: stamp}
        status, out = receiver.receive(dealer, headers, body)
        assert status == 200 and out["status"] == "stored" and q.published == [(dealer, out["id"])]
        assert receiver.receive(dealer, headers, body)[1]["status"] == "duplicate" and len(q.published) == 1
        assert receiver.receive(dealer, {apc.SIGNATURE_HEADER: "sha256=bad", apc.TIMESTAMP_HEADER: stamp}, body)[0] == 401
        assert len(q.published) == 1  # nothing signalled for a rejected request
    finally:
        governance.delete_dealer(dealer, "test")


@pytest.mark.skipif(not os.getenv("KAFKA_BOOTSTRAP_SERVERS"), reason="needs the scale profile's Redpanda broker")
def test_redpanda_round_trip():
    topic = "voltvault.test-" + uuid.uuid4().hex[:6]
    producer = queue.KafkaQueue(topic=topic)
    consumer = queue.KafkaQueue(topic=topic, group="g-" + uuid.uuid4().hex[:6])
    for d in ("dealer-a", "dealer-b", "dealer-a"):
        producer.publish(d, "e")
    seen = set()
    for _ in range(20):
        seen |= set(consumer.signalled_dealers(timeout_ms=1000))
        if seen == {"dealer-a", "dealer-b"}:
            break
    consumer.commit()
    producer.close()
    consumer.close()
    assert seen == {"dealer-a", "dealer-b"}
