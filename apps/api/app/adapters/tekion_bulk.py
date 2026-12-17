"""Column names of a bulk Tekion export -> the standard schema (docs/finals/SCHEMA.md).

The names are ours until Tekion gives the real ones; then only this file changes. A renamed
column is reported with a likely match and stops the file. It is never mapped by guess."""

from difflib import get_close_matches

VERSION = "tekion_export_v1"
COLUMNS = {
    "dealerId": "dealer_id",
    "repairOrderId": "ro_id",
    "vin": "vin",
    "openDate": "open_date",
    "closeDate": "close_date",
    "odometer": "odometer",
    "odometerUnit": "odometer_unit",
    "opCodes": "op_codes",
    "fuelType": "fuel_type",
    "make": "make",
    "model": "model",
    "modelYear": "model_year",
    "packKwh": "pack_kwh",
    "inServiceDate": "in_service",
    "batteryTestAt": "tested_at",
    "batteryTestType": "test_type",
    "batteryTestTool": "tool",
    "batteryTestLabel": "label",
    "batteryHealthPct": "health",
}
# Dropped on read: these columns are never selected, so they cannot be stored.
CUSTOMER = ("customerName", "customerPhone", "customerEmail", "customerAddress")
# Other words for the same thing, used only to suggest a match to a person.
HINTS = {"odometer": ("mileage", "miles", "kilometers"), "batteryHealthPct": ("soh", "health", "stateofhealth"), "vin": ("chassis",)}


def check(header):
    """What a file's header means: which required columns are missing, which are unknown, and
    the likely match for a person to confirm."""
    missing = [c for c in COLUMNS if c not in header]
    unknown = [h for h in header if h not in COLUMNS and h not in CUSTOMER]
    likely = {}
    for m in missing:
        words = HINTS.get(m, ())
        near = [u for u in unknown if any(w in u.lower() for w in words)] or get_close_matches(m, unknown, 1, 0.6)
        if near:
            likely[m] = near[0]
    return {
        "adapter": VERSION,
        "ok": not missing,
        "missing": missing,
        "unknown": unknown,
        "likely": likely,
        "customer_columns_dropped": [h for h in header if h in CUSTOMER],
    }


def select(header):
    """The SELECT list that renames a checked header. Only known columns are read."""
    return ", ".join(f'"{src}" AS {dst}' for src, dst in COLUMNS.items() if src in header)
