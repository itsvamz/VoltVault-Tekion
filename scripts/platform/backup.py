"""Database backups: see apps/api/app/platform/backup.py and docs/runbook.md.

    .venv/bin/python -m scripts.platform.backup run                      # nightly job; BACKUPS=on
    .venv/bin/python -m scripts.platform.backup list
    RESTORE_DATABASE_URL=postgresql://... .venv/bin/python -m scripts.platform.backup restore backups/<name>.vvb

Restore goes only into an empty database named in RESTORE_DATABASE_URL, never into DATABASE_URL.
"""

import argparse
import json
import os
import sys

from apps.api.app.adapters import objects
from apps.api.app.platform import backup


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["run", "list", "restore"])
    ap.add_argument("name", nargs="?")
    args = ap.parse_args(argv)
    try:
        if args.action == "run":
            from apps.api.app.store import engine

            result = backup.nightly(engine.url.render_as_string(hide_password=False))
            print(json.dumps(result) if result else "Backups are off (BACKUPS=on turns them on)")
        elif args.action == "list":
            print("\n".join(backup.names()) or "No backups")
        else:
            url = os.getenv("RESTORE_DATABASE_URL", "").strip()
            if not url or not args.name:
                ap.error("restore needs a backup name and RESTORE_DATABASE_URL")
            print(json.dumps(backup.restore(args.name, url)))
    except (backup.Failed, objects.Unavailable) as e:
        print(f"Failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
