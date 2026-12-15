"""Appraisal response time under load (Turn 10.3; TECH_PLAN target: under 2 s, models only).

    .venv/bin/python -m scripts.perf.appraisal_load --base http://127.0.0.1:8000 [--requests 300] [--concurrency 8]

Signs in as the demo manager, lists the dealer's vehicles, then requests vehicle detail
pages (Model H, Model L, Model P, warranty and the appraisal; no agent text) round-robin
from `concurrency` threads. Prints p50, p95, p99 and max in ms and whether p95 meets 2 s.
Writes data/perf/appraisal-<date>.json (gitignored). Measures whatever server it is
pointed at: record the server, database and machine with the result.
"""

import argparse
import json
import platform
import statistics
import threading
import time
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
TARGET_SECONDS = 2.0


def pct(sorted_ms, q):
    if not sorted_ms:
        return None
    i = max(0, min(len(sorted_ms) - 1, int(round(q * len(sorted_ms) + 0.5)) - 1))
    return round(sorted_ms[i], 1)


def run(base, requests=300, concurrency=8, role="manager", warmup=5):
    with httpx.Client(base_url=base, timeout=30) as c:
        r = c.post("/api/session", json={"role": role})
        r.raise_for_status()
        cookies = dict(c.cookies)
        ids = [v["id"] for v in c.get("/api/vehicles", params={"limit": 100}).json()["items"]]
    if not ids:
        raise SystemExit("No vehicles: reset the demo data first")
    lock, times, errors = threading.Lock(), [], []
    counter = iter(range(requests + warmup))

    def worker():
        with httpx.Client(base_url=base, timeout=30, cookies=cookies) as c:
            while True:
                with lock:
                    n = next(counter, None)
                if n is None:
                    return
                t = time.perf_counter()
                resp = c.get(f"/api/vehicles/{ids[n % len(ids)]}")
                took = (time.perf_counter() - t) * 1000
                with lock:
                    if n < warmup:
                        continue
                    (times if resp.status_code == 200 else errors).append(took if resp.status_code == 200 else resp.status_code)

    started = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(concurrency)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - started
    ms = sorted(times)
    return {
        "date": str(date.today()), "base": base, "requests": len(ms), "errors": len(errors), "concurrency": concurrency,
        "vehicles": len(ids), "p50_ms": pct(ms, 0.5), "p95_ms": pct(ms, 0.95), "p99_ms": pct(ms, 0.99),
        "max_ms": round(ms[-1], 1) if ms else None, "mean_ms": round(statistics.fmean(ms), 1) if ms else None,
        "throughput_per_s": round(len(ms) / wall, 1) if wall else None,
        "target_ms": TARGET_SECONDS * 1000, "meets_target": bool(ms) and pct(ms, 0.95) < TARGET_SECONDS * 1000 and not errors,
        "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--requests", type=int, default=300)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--note", default="", help="Server and database, recorded with the result")
    args = ap.parse_args()
    result = dict(run(args.base, args.requests, args.concurrency), note=args.note)
    out = ROOT / "data/perf"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"appraisal-{result['date']}.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))
    return 0 if result["meets_target"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
