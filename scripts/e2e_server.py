"""Run browser checks against a disposable database, never the working demo."""

import os
import shutil
import subprocess
import tempfile
import time
import signal
import sys
from pathlib import Path

# --network: a second pair of servers with the Battery Network on and its samples in place.
NETWORK = "--network" in sys.argv
API, WEB = ("8002", "5176") if NETWORK else ("8001", "5175")

with tempfile.TemporaryDirectory(prefix="battery-e2e-") as directory:
    env = dict(
        os.environ,
        # scripts/e2e_core.py names a throwaway PostgreSQL schema here.
        DATABASE_URL=os.getenv("E2E_DATABASE_URL") or "sqlite:///" + str(Path(directory) / "e2e.db"),
        DEMO_MODE="true",
        DATA_MODE="fixture",
        ASSESSMENT_DATE="2026-11-16",
        PUBLIC_BASE_URL=f"http://127.0.0.1:{WEB}",
        VITE_API_TARGET=f"http://127.0.0.1:{API}",
    )
    for name in ("FEATURE_BULK_CONNECTOR", "FEATURE_BATTERY_LEDGER", "FEATURE_COHORT_MODEL", "FEATURE_TEKION_LEARN"):
        env[name] = "on" if NETWORK else ""
    if NETWORK:
        samples = Path(directory) / "store/battery-network/samples"
        samples.mkdir(parents=True)
        for f in Path("tests/fixtures/network").iterdir():
            shutil.copy(f, samples / f.name)
        env.update(NETWORK_STORE_DIR=str(Path(directory) / "store"), LEDGER_SALT="browser-test-salt-only")
    processes = []

    def stop(*args):
        for p in reversed(processes):
            if p.poll() is None:
                p.terminate()
        for p in reversed(processes):
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        processes.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "apps.api.app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    API,
                ],
                env=env,
            )
        )
        processes.append(
            subprocess.Popen(
                ["node", "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", WEB],
                env=env,
            )
        )
        while all(p.poll() is None for p in processes):
            time.sleep(0.5)
    finally:
        stop()
