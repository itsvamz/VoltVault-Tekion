"""dbt parity check (Turn 10.1): dbt and the Python worker must build identical clean tables
from the same raw events.

    DATABASE_URL=postgresql+psycopg://... DBT_PG_USER=... DBT_PG_PASSWORD=... \
      .venv-scale/bin/python -m scripts.scale.dbt_parity [--load-sandbox]

--load-sandbox first fills the database with the synthetic APC sandbox for two dealers
(backfill through the real pull and worker path). Then it runs `dbt build` (models and
tests) and compares every APC-sourced row, column by column. Technician-note readings are
excluded: they need the LLM extractor and stay in Python. Prints a JSON summary; exits 1 on
any difference or dbt failure.
"""

import argparse
import json
import os
import struct
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]
COLUMNS = {
    "vehicles": ("dealer_id", "vin", "stock", "year", "make", "model", "trim", "pack_kwh", "chemistry", "in_service", "odometer_km", "acv",
                 "fuel_type", "status", "modified_at"),
    "service_visits": ("dealer_id", "ro_id", "vin", "date", "op_codes", "battery_result", "odometer_km", "pack_replaced", "modified_at"),
    "battery_readings": ("dealer_id", "id", "vin", "date", "value", "unit", "kind", "measurement", "tool", "confirmed_by", "repair_order_id",
                         "state", "method", "pack", "modified_at"),
    "deals": ("dealer_id", "deal_id", "vin", "date", "deal_type", "trade_vin", "trade_acv", "trade_allowance", "recon_cost", "trade_odometer_km",
              "trade_year", "trade_make", "trade_model", "trade_fuel_type", "disposal_price", "sale_price", "modified_at"),
    "odometer_events": ("dealer_id", "id", "vin", "date", "km", "modified_at"),
}
FILTER = {"battery_readings": "kind = 'diagnostic_test'"}


def replace_some_packs(data):
    """The sandbox has no pack replacements, so turn the middle repair order of every car with
    three visits into one. Its readings then fall before, on and after the replacement."""
    for d in data["dealers"]:
        by_vin = {}
        for ro in d["repair_orders"]:
            by_vin.setdefault(ro["vin"], []).append(ro)
        for ros in by_vin.values():
            if len(ros) == 3:
                sorted(ros, key=lambda r: r["closedDate"])[1]["operations"].append({"opCode": "EVBAT09", "description": "HV battery pack - replaced"})


def load_sandbox(dealer_ids=("parity-a", "parity-b")):
    from fastapi.testclient import TestClient

    from apps.apc_sandbox import main as sbx
    from apps.api.app import store
    from apps.api.app.platform import dealers, pull, schema, worker
    from scripts.sandbox import generate as gen

    store.migrate()
    schema.migrate()
    data = gen.generate(dealers=[(d, d, "America/Chicago") for d in dealer_ids])
    replace_some_packs(data)
    sbx.state.reset(data)
    sbx.state.sleep = lambda s: None
    sbx.state.rate_limit = 1000
    os.environ.setdefault("TEKION_APC_BASE_URL", "http://sandbox")
    os.environ.setdefault("TEKION_APC_CLIENT_ID", "voltvault-sandbox")
    os.environ.setdefault("TEKION_APC_CLIENT_SECRET", "sandbox-secret")
    client = TestClient(sbx.app, base_url="http://sandbox")
    stored = 0
    for d in dealer_ids:
        if not dealers.get(d):
            dealers.connect(d, timezone="America/Chicago")
        stored += pull.pull(d, client=client, sleep=lambda s: None, page_size=100, drain=False)["stored"]
        while worker.drain(d, limit=5000)["processed"]:
            pass
    return stored


def norm(v):
    # The worker's tables store REAL (float4); dbt computes double precision. Compare at
    # float4 precision, so a stored 48280.3 and a computed 48280.3 are the same value.
    if isinstance(v, (float, Decimal)):
        return struct.unpack("f", struct.pack("f", float(v)))[0]
    if isinstance(v, str) and v.startswith("[") and v.endswith("]"):
        try:
            return json.dumps(json.loads(v))
        except ValueError:
            return v
    return v


def rows(conn, schema, table, cols):
    where = "source = 'apc'" + (f" AND {FILTER[table]}" if table in FILTER else "")
    q = f"SELECT {', '.join(cols)} FROM {schema}.{table} WHERE {where}"
    return {tuple(norm(x) for x in r) for r in conn.execute(text(q))}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--load-sandbox", action="store_true")
    args = ap.parse_args()
    if args.load_sandbox:
        print("stored sandbox events:", load_sandbox())
    env = dict(os.environ, DBT_PROFILES_DIR=str(ROOT / "dbt"), DBT_TARGET_PATH=str(ROOT / "data/dbt/target"), DBT_LOG_PATH=str(ROOT / "data/dbt/logs"))
    dbt = Path(sys.executable).with_name("dbt")
    build = subprocess.run([str(dbt), "build", "--project-dir", str(ROOT / "dbt")], env=env, capture_output=True, text=True)
    tail = "\n".join(build.stdout.strip().splitlines()[-6:])
    summary = {"dbt_build": "passed" if build.returncode == 0 else "failed", "dbt_tail": tail, "tables": {}}
    engine = create_engine(os.environ["DATABASE_URL"])
    schema = os.getenv("DBT_SCHEMA", "dbt_clean")
    ok = build.returncode == 0
    with engine.connect() as conn:
        for table, cols in COLUMNS.items():
            py, sql = rows(conn, "public", table, cols), rows(conn, schema, table, cols)
            diff = {"python_rows": len(py), "dbt_rows": len(sql), "only_python": len(py - sql), "only_dbt": len(sql - py)}
            if py != sql:
                ok = False
                diff["examples"] = {"only_python": [list(map(str, r)) for r in sorted(py - sql, key=str)[:2]],
                                    "only_dbt": [list(map(str, r)) for r in sorted(sql - py, key=str)[:2]]}
            summary["tables"][table] = diff
    summary["identical"] = ok
    print(json.dumps(summary, indent=1))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
