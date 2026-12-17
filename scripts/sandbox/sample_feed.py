"""Build the sample feed that the "Tekion data integration" page sends.

    .venv/bin/python -m scripts.sandbox.sample_feed

Picks eight synthetic electric cars, their repair orders and some deals from
data/sandbox/apc_sandbox.json, plus one petrol car (which the receiver must drop). Both files also
go to apps/api/app/data/, because the Vercel function only carries apps/api/.
"""

import csv
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "sandbox" / "apc_sandbox.json"
SHIPPED = ROOT / "apps" / "api" / "app" / "data"
CARS, DEALS = 8, 5
CSV_ROWS = [
    ("Stock #", "VIN", "Year", "Make", "Model", "Odometer", "ACV", "In-Service Date", "RO #"),
    ("SBX-201", "SBXCSV00000000001", 2022, "Chevrolet", "Bolt EV", "31,400", "$15,900", "04/12/2022", "RO-S201"),
    ("SBX-202", "SBXCSV00000000002", 2021, "Nissan", "Leaf", "44,850", "$11,700", "06/30/2021", "RO-S202"),
    ("SBX-203", "SBXCSV00000000003", 2023, "Hyundai", "Ioniq 5", "22,060", "$24,300", "02/17/2023", "RO-S203"),
    ("SBX-204", "", 2022, "Ford", "Mustang Mach-E", "38,500", "$21,400", "09/09/2022", "RO-S204"),
]


def feed():
    data = json.loads(SOURCE.read_text())
    d = data["dealers"][0]
    cars = [v for v in d["inventory"] if v["fuelType"] == "ELECTRIC"][:CARS]
    vins = {v["vin"] for v in cars}
    petrol = next(v for v in d["inventory"] if v["fuelType"] == "GASOLINE")
    orders = [r for r in d["repair_orders"] if r["vin"] in vins]
    deals = d["deals"][:DEALS]
    return {"synthetic": True, "source": "data/sandbox/apc_sandbox.json", "inventory": cars + [petrol], "repair_orders": orders, "deals": deals}


def sample_csv():
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(CSV_ROWS)
    return out.getvalue()


if __name__ == "__main__":
    (SHIPPED / "tekion_sample_feed.json").write_text(json.dumps(feed(), indent=1) + "\n")
    for folder in (ROOT / "data" / "sandbox", SHIPPED):
        (folder / "tekion_export_sample.csv").write_text(sample_csv())
    print({k: len(v) for k, v in feed().items() if isinstance(v, list)})
