"""Work queue for raw events (TECH_PLAN "Layers and tools": Queue row; Turn 10.1).

    QUEUE_BACKEND=postgres   (default, pilot): the raw_events table is the queue; workers
                             claim rows with SELECT ... FOR UPDATE SKIP LOCKED.
    QUEUE_BACKEND=kafka      (scale): Apache Kafka or Redpanda carries a work signal per
                             stored event, keyed by dealer, so a consumer group spreads
                             dealers across worker replicas. KAFKA_BOOTSTRAP_SERVERS,
                             KAFKA_TOPIC (default voltvault.raw-events).

In both, Postgres stays the durable record and the lock: the receiver acknowledges after
one durable write, then signals; a worker that gets a signal drains that dealer with the
same SKIP LOCKED claim. A signal lost in a Kafka outage cannot strand an event: the
fallback drain (FALLBACK_SECONDS) still processes every pending row. Swapping backends is
configuration only; nothing else in the pipeline changes.
"""

import json
import logging
import os
import time

log = logging.getLogger("voltvault.queue")
TOPIC_DEFAULT = "voltvault.raw-events"
FALLBACK_SECONDS = 300
PUBLISH_SECONDS = 5


class PostgresQueue:
    """The pilot queue: nothing to signal; every pass drains every enabled dealer."""

    name = "postgres"

    def publish(self, dealer, event_id):
        return None

    def signalled_dealers(self, max_messages=500, timeout_ms=1000):
        return None  # None means "all dealers"

    def commit(self):
        return None

    def close(self):
        return None


class KafkaQueue:
    name = "kafka"

    def __init__(self, bootstrap=None, topic=None, group="voltvault-workers", producer=None, consumer=None):
        self.bootstrap = bootstrap or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
        self.topic = topic or os.getenv("KAFKA_TOPIC", TOPIC_DEFAULT)
        self.group = group
        self._producer = producer
        self._consumer = consumer

    def producer(self):
        if self._producer is None:
            from kafka import KafkaProducer  # requirements-scale.txt

            self._producer = KafkaProducer(bootstrap_servers=self.bootstrap, acks="all", linger_ms=5,
                                           max_block_ms=PUBLISH_SECONDS * 1000,  # the default holds the webhook for 60 s
                                           key_serializer=str.encode, value_serializer=lambda v: json.dumps(v).encode())
        return self._producer

    def consumer(self):
        if self._consumer is None:
            from kafka import KafkaConsumer

            self._consumer = KafkaConsumer(self.topic, bootstrap_servers=self.bootstrap, group_id=self.group,
                                           enable_auto_commit=False, auto_offset_reset="earliest",
                                           value_deserializer=lambda b: json.loads(b.decode()))
        return self._consumer

    def publish(self, dealer, event_id):
        """Signal after the raw event is committed. A failure is logged, never raised: the
        event is already durable and the fallback drain will process it."""
        try:
            self.producer().send(self.topic, key=dealer, value={"dealer": dealer, "id": event_id, "at": time.time()})
            self.producer().flush(timeout=PUBLISH_SECONDS)
        except Exception as e:  # noqa: BLE001
            log.warning("Kafka signal for dealer %s failed (%s); the fallback drain will pick it up", dealer, type(e).__name__)

    def signalled_dealers(self, max_messages=500, timeout_ms=1000):
        batches = self.consumer().poll(timeout_ms=timeout_ms, max_records=max_messages)
        return sorted({m.value["dealer"] for msgs in batches.values() for m in msgs})

    def commit(self):
        """Commit offsets only after the signalled dealers were drained (at-least-once)."""
        if self._consumer is not None:
            self._consumer.commit()

    def close(self):
        for c in (self._producer, self._consumer):
            if c is not None:
                c.close()


_BACKEND = None
_OVERRIDE = None


def backend():
    """The configured queue, created once per process."""
    global _BACKEND
    if _OVERRIDE is not None:
        return _OVERRIDE
    name = os.getenv("QUEUE_BACKEND", "postgres").strip().lower() or "postgres"
    if _BACKEND is None or _BACKEND.name != name:
        if name not in ("postgres", "kafka"):
            raise ValueError(f"QUEUE_BACKEND must be postgres or kafka, not {name!r}")
        _BACKEND = KafkaQueue() if name == "kafka" else PostgresQueue()
    return _BACKEND


def reset(queue=None):
    """Tests: use `queue` for this process (None restores the configured one)."""
    global _BACKEND, _OVERRIDE
    _BACKEND, _OVERRIDE = None, queue
