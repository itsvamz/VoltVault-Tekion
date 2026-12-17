"""Measured battery tests that staff entered in the app, as clean rows for training.

Tekion readings reach the clean tables through the worker. A test typed in by staff lives in the
app's records, so governance.training_rows adds it here, at the moment it is read: withdrawn
consent, a correction or a deletion counts at once, and nothing is stored twice.

Only a confirmed test with a real method (measurement.LABEL_METHODS) on a car with a VIN is
passed on, with that car and its mileage that day. No price, name, note or photo goes with it.
"""

from sqlalchemy.orm import Session

from ..circularity import capacity
from ..measurement import app_method, is_label
from ..store import all_records, engine
from . import contracts
from .apc import KM_PER_MILE
from .schema import scoped

SOURCE = "voltvault_app"
TABLES = ("battery_readings", "vehicles", "odometer_events")


def rows(table, dealer, clean):
    """Rows for one clean table, with all of its columns. `clean` is what the table already has."""
    if table not in TABLES:
        return []
    from .worker import _columns

    with scoped(dealer, write=False) as c:
        columns = _columns(c, table)
    with Session(engine) as s:
        return build(table, dealer, clean, columns, all_records(s, "vehicle", dealer), all_records(s, "reading", dealer))


def build(table, dealer, clean, columns, vehicles, readings):
    """The same, from records already read (also used with the training views, platform/roles.py)."""
    if table not in TABLES:
        return []
    from ..ml.drift import is_real

    blank = dict.fromkeys(columns)
    cars = {v["id"]: v for v in vehicles}
    tests = [r for r in readings if r.get("state") == "confirmed" and r.get("measurement") == "health" and is_label(app_method(r))]
    have = {r["vin"] for r in clean} if table == "vehicles" else set()
    out = []
    for r in tests:
        v = cars.get(r["vehicle"]) or {}
        vin, km = v.get("vin"), None if r.get("miles") is None else round(r["miles"] * KM_PER_MILE, 1)
        if not vin or vin in have:
            continue
        common = {"dealer_id": dealer, "source": SOURCE, "received_at": r["created_at"], "modified_at": r["created_at"], "synthetic": int(not is_real(r, v)), "vin": vin}
        if table == "vehicles":
            have.add(vin)
            # A published pack size, only when the model and trim leave one possibility. Without
            # one, the dataset leaves the car out (scripts/ml/datasets.py).
            size = capacity(v)
            row = {"pack_kwh": size[0] if size and size[0] == size[1] else None, "year": v.get("year"), "make": v.get("make"), "model": v.get("model"), "trim": v.get("trim"), "in_service": v.get("in_service"), "stock": v.get("stock")}
        elif table == "odometer_events":
            row = {"id": "app:" + r["id"], "date": r["date"], "km": km}
        else:
            row = {"id": "app:" + r["id"], "date": r["date"], "value": r["value"], "unit": "%", "kind": "staff_test", "measurement": "health", "tool": r["source"], "confirmed_by": r.get("actor"),
                   "state": "confirmed", "method": app_method(r), "pack": "original" if r["pack"] == "original" else "replacement"}
        if contracts.problem(table, {**common, **row}) is None:
            out.append({**blank, **common, **row})
    return out
