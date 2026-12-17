"""Delete everything a leaving dealer has here (apps/api/app/platform/deletion.py).

    .venv/bin/python -m scripts.platform.delete_dealer --dealer <id> --no-lakehouse         # count only
    ... --dealer <id> --no-lakehouse --by "<who asked>" --yes                                # delete

With the Iceberg copy in use, set ICEBERG_CATALOG_URI and run it with .venv-scale instead of
passing --no-lakehouse. It cannot be undone. On the live database it needs a yes from both of us.
"""

import argparse
import json
import os
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dealer", required=True)
    ap.add_argument("--by", help="who asked for it; kept on the receipt")
    ap.add_argument("--no-lakehouse", action="store_true", help="the Iceberg copy was never used")
    ap.add_argument("--yes", action="store_true", help="delete")
    args = ap.parse_args(argv)
    if bool(os.getenv("ICEBERG_CATALOG_URI", "").strip()) == args.no_lakehouse:
        ap.error("Set ICEBERG_CATALOG_URI, or pass --no-lakehouse if the Iceberg copy was never used")
    if args.yes and not args.by:
        ap.error("--yes needs --by")
    from apps.api.app.platform import deletion

    lakehouse = None
    if not args.no_lakehouse:
        from scripts.platform import lakehouse_export as lakehouse
    if not args.yes:
        print(json.dumps({k: n for k, n in deletion.count(args.dealer, lakehouse=lakehouse).items() if n}, indent=1))
        print("Nothing was deleted; add --by and --yes to do it")
        return 0
    try:
        print(json.dumps(deletion.run(args.dealer, args.by, lakehouse), indent=1))
    except deletion.NotDone as e:
        print(f"Not done: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
