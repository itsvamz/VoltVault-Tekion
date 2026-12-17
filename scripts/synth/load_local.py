"""Load synthetic export files end to end on this machine and time them.

    DATABASE_URL=... .venv/bin/python -m scripts.synth.load_local data/synthetic/network_1m.csv.gz [...]
    ... --side-by-side     one process per file, all at once
    ... --place            only copy the samples (and manifests) to the bucket, for the page's buttons

Refuses any database that is not on this machine. Prints one JSON line per run."""

import argparse
import json
import os
import resource
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

LOCAL = {None, "", "localhost", "127.0.0.1"}


def prepare():
    from sqlalchemy import inspect

    from apps.api.app.network import tables
    from apps.api.app.platform import schema
    from apps.api.app.store import engine, migrate

    if engine.url.host not in LOCAL:
        sys.exit("This database is not on this machine. Stopping.")
    migrate()
    schema.migrate()
    with engine.begin() as c:
        if "ingest_run" not in inspect(c).get_table_names():
            tables.apply(c)


def place(path):
    """The file and its manifest, under samples/."""
    from apps.api.app.network import ingest, storage

    b, path = storage.store(), Path(path)
    b.put(ingest.SAMPLE_PREFIX + path.name, path)
    manifest = Path(str(path).removesuffix(ingest.suffix(path.name)) + ".manifest.csv")
    if manifest.exists():
        b.put(ingest.SAMPLE_PREFIX + manifest.name, manifest)
    return ingest.SAMPLE_PREFIX + path.name


def load(path, dealer="demo"):
    os.environ.setdefault("FEATURE_BULK_CONNECTOR", "on")
    from apps.api.app.network import ingest

    key = place(path)
    run = ingest.process(dealer, ingest.create(dealer, key, Path(path).name, synthetic=True))
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 if sys.platform != "darwin" else 1024) / 1024
    r = run["report"]
    return {"file": Path(path).name, "status": run["status"], "rows_in": run["rows_in"], "rows_clean": run["rows_clean"], "duplicates": run["duplicates"], "unit_fixes": run["unit_fixes"],
            "quarantined": run["quarantined"], "readings": r.get("readings"), "readings_added": r.get("readings_added"), "cars_scored": run["cars_scored"], "shared": r.get("shared"),
            "reordered": r.get("reordered"), "not_ev": r.get("not_ev"), "timings": r.get("timings"), "seconds": r.get("seconds"), "rows_per_second": r.get("rows_per_second"),
            "peak_memory_mb": round(peak), "scorecard": r.get("scorecard"), "problem": r.get("problem")}


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("files", nargs="+")
    p.add_argument("--side-by-side", action="store_true")
    p.add_argument("--place", action="store_true")
    p.add_argument("--workers", type=int, default=0)
    args = p.parse_args()
    prepare()
    if args.place:
        print([place(f) for f in args.files])
        return
    started = time.perf_counter()
    if args.side_by_side:
        with ProcessPoolExecutor(args.workers or len(args.files)) as pool:
            for r in pool.map(load, args.files):
                print(json.dumps(r))
    else:
        for f in args.files:
            print(json.dumps(load(f)))
    print(json.dumps({"files": len(args.files), "total_seconds": round(time.perf_counter() - started, 2)}))


if __name__ == "__main__":
    main()
