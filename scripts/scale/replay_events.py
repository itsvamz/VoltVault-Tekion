"""Load test of the Tekion pipeline with synthetic events (FULL_PLAN step 11).

    TEST_DATABASE_URL=postgresql://.../voltvault_test .venv-scale/bin/python -m scripts.scale.replay_events \
        --queue postgres --rate 50 --seconds 600 --dealers 24 --workers 4
    ... --queue kafka --kafka localhost:19092

It starts the real API and the real worker in a new schema of that database, posts signed
webhooks at a fixed rate, waits for the queue to empty, reads the times from `raw_events` and
drops the schema. Every car, repair order and deal is made by scripts/sandbox/generate.py and is
marked synthetic. Non-EV records are left out, because the receiver never queues them.

The rate is fixed: an event is sent when it is due, however slow the answers are, so a slow
server shows up as delay and not as a lower load.

  waiting     stored to fully processed (the queue's own delay: the 5-minute limit applies here)
  end to end  due to be sent, to fully processed

Settings of this shell are not passed on, so no key or live address can reach the test.
"""

import argparse
import asyncio
import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
SECRET = "synthetic-replay-secret"
PORT = 8011
LIMIT_SECONDS = 300  # platform/status.py THRESHOLDS event_delay_seconds: the trigger for Kafka


def percentile(values, q):
    """Nearest rank: always a delay that really happened."""
    values = sorted(values)
    return values[max(0, -(-len(values) * q // 100) - 1)] if values else None


def summary(values):
    return {"p50": round(percentile(values, 50), 2), "p95": round(percentile(values, 95), 2), "max": round(max(values), 2)} if values else None


def dealer_names(n):
    return [f"replay-{i:02d}" for i in range(1, n + 1)]


def stream(dealers, total):
    """`total` events, dealer by dealer in turn. After a dealer's events are used up they come
    again as newer versions of the same records, as a busy DMS sends them."""
    from scripts.sandbox import generate as gen

    per_dealer = []
    for i, name in enumerate(dealers):
        data = gen.generate(seed=gen.SEED + i, dealers=[(name, f"Synthetic dealer {name}", "America/Chicago")])
        per_dealer.append([e for e in data["dealers"][0]["events"] if electric(e["data"])])
    for n in range(total):
        turn, i = divmod(n, len(dealers))
        own = per_dealer[i]
        version, j = divmod(turn, len(own))
        e = own[j]
        at = (datetime.fromisoformat(e["occurredAt"].replace("Z", "+00:00")) + timedelta(minutes=version)).isoformat().replace("+00:00", "Z")
        yield dict(e, eventId=f"{e['eventId']}-v{version}", occurredAt=at, data=dict(e["data"], modifiedTime=at))


def electric(record):
    return (record.get("fuelType") or record["vehicle"]["fuelType"]) == "ELECTRIC"


async def send(events, rate, base):
    """Post each event when it is due. Returns [(event id, due, answered, status)]."""
    import httpx

    from apps.api.app.platform import apc, receiver

    out = []
    async with httpx.AsyncClient(base_url=base, timeout=60, limits=httpx.Limits(max_connections=200)) as client:
        start = time.time() + 1

        async def one(i, event):
            due = start + i / rate
            body = json.dumps(event).encode()
            await asyncio.sleep(max(0, due - time.time()))
            stamp = int(time.time())
            headers = {apc.SIGNATURE_HEADER: receiver.sign(SECRET, stamp, body), apc.TIMESTAMP_HEADER: str(stamp), "Content-Type": "application/json"}
            try:
                r = await client.post(f"/api/integrations/apc/webhooks/{event['dealerId']}", content=body, headers=headers)
                status = r.json().get("status") if r.status_code == 200 else f"HTTP {r.status_code}"
            except httpx.HTTPError as e:
                status = type(e).__name__
            out.append((event["eventId"], due, time.time(), status))

        tasks = []
        for i, event in enumerate(events):
            while start + i / rate - time.time() > 2:
                await asyncio.sleep(0.5)
            tasks.append(asyncio.create_task(one(i, event)))
        await asyncio.gather(*tasks)
    return out


def machine():
    def ask(*cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip() or None
        except OSError:
            return None

    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    return {"cpu": ask("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor(), "cores": os.cpu_count(), "memory_gb": round(memory, 1), "system": platform.platform(), "python": platform.python_version(),
            "docker_memory": ask("docker", "info", "--format", "{{.MemTotal}}")}


def topic(bootstrap, name, partitions):
    from kafka.admin import KafkaAdminClient, NewTopic

    admin = KafkaAdminClient(bootstrap_servers=bootstrap)
    admin.create_topics([NewTopic(name, num_partitions=partitions, replication_factor=1)])
    return admin


def run(args):
    url = make_url(os.environ["TEST_DATABASE_URL"]).set(drivername="postgresql+psycopg")
    if "test" not in (url.database or ""):
        raise SystemExit("TEST_DATABASE_URL must name a test database")
    name = "replay_" + uuid.uuid4().hex[:12]
    folder = tempfile.TemporaryDirectory(prefix="voltvault-replay-")
    mine = url.update_query_dict({"options": "-csearch_path=" + name})
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
    env |= {"DATABASE_URL": mine.render_as_string(hide_password=False), "APC_WEBHOOK_SECRET": SECRET, "OBJECT_STORE_URL": folder.name, "DEMO_MODE": "true", "DATA_MODE": "fixture",
            "WEBHOOK_DRAIN": args.webhook_drain, "QUEUE_BACKEND": args.queue, "LOG_LEVEL": "WARNING", "PYTHONPATH": str(ROOT)}
    kafka_admin = None
    if args.queue == "kafka":
        env |= {"KAFKA_BOOTSTRAP_SERVERS": args.kafka, "KAFKA_TOPIC": name}
        kafka_admin = topic(args.kafka, name, args.dealers)
    admin = create_engine(url)
    with admin.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{name}"'))
    processes, log = [], open(Path(folder.name) / "log", "w+")
    try:
        names = dealer_names(args.dealers)
        connect = "import apps.api.app.main, json, sys\nfrom apps.api.app.platform import dealers\n[dealers.connect(d, mode='sandbox') for d in json.loads(sys.argv[1])]"
        subprocess.run([sys.executable, "-c", connect, json.dumps(names)], env=env, cwd=ROOT, check=True, stdout=log, stderr=log)
        for command in [[sys.executable, "-m", "uvicorn", "apps.api.app.main:app", "--port", str(PORT), "--workers", str(args.api_workers), "--no-access-log"],
                        *[[sys.executable, "-m", "scripts.platform.worker", "--interval", str(args.interval)]] * args.workers]:
            processes.append(subprocess.Popen(command, env=env, cwd=ROOT, stdout=log, stderr=log, start_new_session=True))
        wait_for(f"http://127.0.0.1:{PORT}/api/health", processes)
        time.sleep(args.settle)
        total = int(args.rate * args.seconds)
        print(f"sending {total} synthetic events for {args.dealers} dealers at {args.rate}/s, {args.queue} queue", file=sys.stderr, flush=True)
        sent = asyncio.run(send(stream(names, total), args.rate, f"http://127.0.0.1:{PORT}"))
        result = collect(mine, sent, args)
    finally:
        for p in processes:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
        for p in processes:
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
        if args.keep_log:
            log.seek(0)
            Path(args.keep_log).write_text(log.read())
        log.close()
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        if kafka_admin:
            kafka_admin.delete_topics([name])
            kafka_admin.close()
        folder.cleanup()
    return result


def wait_for(address, processes):
    import httpx

    for _ in range(120):
        if any(p.poll() is not None for p in processes):
            raise SystemExit("The API or a worker stopped at start-up. Use --keep-log to see why")
        try:
            if httpx.get(address, timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit("The API did not start")


def collect(url, sent, args):
    """Wait for the queue to empty, then read every event's own times."""
    eng = create_engine(url)
    deadline = time.time() + args.wait
    with eng.connect() as c:
        while time.time() < deadline:
            left = c.execute(text("SELECT COUNT(*) FROM raw_events WHERE status IN ('pending', 'processing')")).scalar()
            c.rollback()
            if not left:
                break
            time.sleep(1)
        rows = {e: (r, p, s) for e, r, p, s in c.execute(text("SELECT event_id, received_at, processed_at, status FROM raw_events")).all()}
        size = c.execute(text("SELECT pg_total_relation_size('raw_events')")).scalar()
    eng.dispose()

    def seconds(x):
        return datetime.fromisoformat(str(x)).astimezone(timezone.utc).timestamp()

    done = {e: (seconds(r), seconds(p)) for e, (r, p, _) in rows.items() if p}
    due = {e: d for e, d, _, _ in sent}
    first = min(d for _, d, _, _ in sent)
    statuses, answers = {}, {}
    for _, _, s in rows.values():
        statuses[s] = statuses.get(s, 0) + 1
    for *_, s in sent:
        answers[s] = answers.get(s, 0) + 1
    waiting = summary([p - r for r, p in done.values()])
    return {
        "synthetic": True, "queue": args.queue, "workers": args.workers, "api_workers": args.api_workers, "webhook_drain": args.webhook_drain, "dealers": args.dealers,
        "target_rate": args.rate, "seconds": args.seconds, "sent": len(sent), "answers": answers, "stored": len(rows), "statuses": statuses, "not_processed": len(rows) - len(done),
        "received_per_second": round(len(rows) / (max(r for r, _ in done.values()) - first), 1) if done else None,
        "processed_per_second": round(len(done) / (max(p for _, p in done.values()) - first), 1) if done else None,
        "webhook_answer_seconds": summary([a - d for _, d, a, _ in sent]), "waiting_seconds": waiting,
        "end_to_end_seconds": summary([p - due[e] for e, (_, p) in done.items() if e in due]),
        "raw_events_mb": round(size / 1e6, 1), "within_limit": bool(waiting and waiting["max"] <= LIMIT_SECONDS and len(rows) == len(done)), "machine": machine(),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--queue", choices=["postgres", "kafka"], default="postgres")
    ap.add_argument("--kafka", default="localhost:19092")
    ap.add_argument("--rate", type=float, default=50)
    ap.add_argument("--seconds", type=float, default=600)
    ap.add_argument("--dealers", type=int, default=24)
    ap.add_argument("--workers", type=int, default=4, help="separate worker processes")
    ap.add_argument("--api-workers", type=int, default=2)
    ap.add_argument("--interval", type=float, default=1, help="a worker's pause between passes")
    ap.add_argument("--webhook-drain", choices=["on", "off"], default="off", help="off: only the workers process events")
    ap.add_argument("--settle", type=float, default=15, help="seconds for the workers to start")
    ap.add_argument("--wait", type=float, default=900, help="longest wait for the queue to empty afterwards")
    ap.add_argument("--out", help="also write the result to this file")
    ap.add_argument("--keep-log", help="keep the API's and workers' output here")
    result = run(args := ap.parse_args(argv))
    print(json.dumps(result, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
