"""The platform worker: drain raw events, retry write-backs, run due reconciles, copy
raw events nightly and check alert thresholds.

    .venv/bin/python -m scripts.platform.worker             # loop forever (every 30 s)
    .venv/bin/python -m scripts.platform.worker --once      # one pass, then exit
    .venv/bin/python -m scripts.platform.worker reconcile --dealer demo   # pull now (backfill)
    .venv/bin/python -m scripts.platform.worker status      # every dealer's status, as JSON

Uses DATABASE_URL like the API. Reconcile and write-back use the TEKION_APC_* settings.
Scheduling: see docs/data-platform.md ("Scheduling on Vercel").
"""

import argparse
import json
import logging
import sys
import time


def one_pass():
    from apps.api.app.platform import archive, dealers, outbox, pull, status, worker

    result = {"events": worker.drain_queue(limit=1000), "outbox": outbox.run(), "reconcile": pull.run_due(), "archive": archive.nightly()}
    result["alerts"] = {d["dealer_id"]: [a["kind"] for a in status.dealer_status(d["dealer_id"])["alerts"]] for d in dealers.all_dealers()}
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", nargs="?", default="run", choices=["run", "reconcile", "status"])
    p.add_argument("--once", action="store_true")
    p.add_argument("--dealer")
    p.add_argument("--interval", type=float, default=30)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    import apps.api.app.main  # noqa: F401 - runs migrations, as the API does at start

    from apps.api.app.platform import dealers, pull, status

    if args.command == "reconcile":
        targets = [args.dealer] if args.dealer else [d["dealer_id"] for d in dealers.all_dealers()]
        print(json.dumps({d: pull.pull(d) for d in targets}, indent=1, default=str))
        return 0
    if args.command == "status":
        print(json.dumps([status.dealer_status(d["dealer_id"]) for d in dealers.all_dealers()], indent=1, default=str))
        return 0
    while True:
        print(json.dumps(one_pass(), default=str), flush=True)
        if args.once:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
