"""Small hand-written exports for the Battery Network tests. Synthetic."""

import csv
import io
from datetime import date, timedelta

COLUMNS = ["dealerId", "repairOrderId", "vin", "openDate", "closeDate", "odometer", "odometerUnit", "opCodes", "fuelType", "make", "model", "modelYear",
           "packKwh", "inServiceDate", "batteryTestAt", "batteryTestType", "batteryTestTool", "batteryTestLabel", "batteryHealthPct", "customerName", "customerPhone"]


def vin(n):
    return f"SYN{n:014d}"


def visit(car, n, dealer="synth-d1", health=None, kind="SCAN_TOOL", label="SOH", **change):
    """Visit n (0, 1, 2 ...) of a car: every 90 days, 3,000 miles, from a 40,000 mile start."""
    day = date(2025, 1, 10) + timedelta(days=90 * n)
    row = {
        "dealerId": dealer, "repairOrderId": f"RO-{dealer}-{car}-{n}", "vin": vin(car), "openDate": str(day), "closeDate": str(day),
        "odometer": 40000 + 3000 * n, "odometerUnit": "MI", "opCodes": "MAINT", "fuelType": "ELECTRIC", "make": "Make A", "model": "Model A1",
        "modelYear": 2021, "packKwh": 64, "inServiceDate": "2021-01-10", "customerName": "Sample Customer", "customerPhone": "555-0100",
    }
    if health is not None:
        row.update(batteryTestAt=f"{day}T10:00", batteryTestType=kind, batteryTestTool="Tool", batteryTestLabel=label, batteryHealthPct=health)
    row.update(change)
    return row


def text(rows, columns=COLUMNS, rename=None):
    out = io.StringIO()
    w = csv.DictWriter(out, columns, restval="", lineterminator="\n")
    w.writerow({c: (rename or {}).get(c, c) for c in columns})
    w.writerows(rows)
    return out.getvalue()
