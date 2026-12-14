"""Reset a deployed demo to its seeded state after a rehearsal.

Usage: ADMIN_TOKEN=... .venv/bin/python scripts/reset_remote.py https://volt-vault-tekion.vercel.app

Deletes dealer `demo` records, report tokens and rate-limit rows, then reseeds the
whole demo fleet and the six published reports. Seeded report links and QR codes keep working.
"""

import os
import sys

import httpx


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: scripts/reset_remote.py BASE_URL")
    token = os.getenv("ADMIN_TOKEN", "")
    if not token:
        sys.exit("Set ADMIN_TOKEN in the environment (the same value as on the server).")
    base = sys.argv[1].rstrip("/")
    try:
        r = httpx.post(
            base + "/api/admin/reset-demo", headers={"X-Admin-Token": token}, timeout=120
        )
    except httpx.HTTPError as error:
        sys.exit(f"Could not reach {base}: {error}")
    if r.status_code == 404:
        sys.exit("Reset is disabled on this server: ADMIN_TOKEN is not set there (or DEMO_MODE is off).")
    if r.status_code == 403:
        sys.exit("The server rejected ADMIN_TOKEN. Check it matches the deployment's value.")
    if r.status_code != 200:
        sys.exit(f"Reset failed: HTTP {r.status_code} {r.text[:300]}")
    body = r.json()
    print(f"Reset {base}: {body['vehicles']} vehicles, {body['reports']} published reports, as of {body['as_of']}.")


if __name__ == "__main__":
    main()
