"""A write is saved before its reply is sent, so the very next request sees it.

The app runs behind a real server here: Starlette's TestClient waits for the whole request,
cleanup included, and so cannot see a commit that comes after the reply."""

import re
import socket
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest
import uvicorn
from sqlalchemy import event

from apps.api.app import main
from apps.api.app.main import app, reseed_demo
from apps.api.app.store import engine

TIMES = 20


@pytest.fixture(scope="module")
def site():
    reseed_demo()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)
    reseed_demo()


@pytest.fixture
def slow_commit():
    """A database far away: every commit takes a moment, as on the live site."""

    commits = []

    def wait(conn):
        time.sleep(0.05)
        commits.append(time.monotonic())

    event.listen(engine, "commit", wait)
    yield commits
    event.remove(engine, "commit", wait)


def test_a_published_report_opens_at_once(site, slow_commit):
    with httpx.Client(base_url=site, timeout=30) as manager:
        manager.post("/api/session", json={"role": "manager"}).raise_for_status()
        vehicle = next(r["vehicle"] for r in manager.get("/api/reports").json() if r.get("vehicle"))
        seen, listed, late = [], [], 0
        for _ in range(TIMES):
            draft = manager.post(f"/api/vehicles/{vehicle}/reports", json={"operation_id": uuid.uuid4().hex})
            draft.raise_for_status()
            published = manager.post(f"/api/reports/{draft.json()['id']}/publish")
            published.raise_for_status()
            done = len(slow_commit)
            time.sleep(0.1)
            late += len(slow_commit) - done
            seen.append(httpx.get(f"{site}/api/public/reports/{published.json()['token']}", timeout=30).status_code)
            listed.append(next((r["status"] for r in httpx.get(f"{site}/api/reports", cookies=dict(manager.cookies), timeout=30).json() if r["id"] == draft.json()["id"]), "missing"))
    assert late == 0, f"{late} commits came after the reply"
    assert listed == ["published"] * TIMES
    assert seen == [200] * TIMES


def test_every_route_finishes_its_database_work_before_replying():
    """A route added with a plain Depends(db) would commit after its reply."""
    source = "".join(p.read_text() for p in Path(main.__file__).parent.rglob("*.py"))
    uses = re.findall(r"Depends\((?:main\.)?db\b([^)]*)\)", source.replace("Always use it as Depends(db", ""))
    assert len(uses) > 30 and set(uses) == {', scope="function"'}
