"""Synthetic data for the APC sandbox, and the labelled repair-order note set.

Every record is synthetic and says so (`synthetic: true`). Nothing here is real dealer,
vehicle or customer data, and nothing generated here is ever reported as model
performance (CLAUDE.md rule 10).

    .venv/bin/python -m scripts.sandbox.generate             # writes both files below
    .venv/bin/python -m scripts.sandbox.generate --check     # fails if the files are stale

data/sandbox/apc_sandbox.json        3 dealers: EV and non-EV inventory, repair orders with
                                     free-text battery notes (and some tool reports), trade-ins
                                     and their later retail or wholesale outcomes, plus the
                                     webhook event stream (with later updates of some records)
data/sandbox/ro_notes_labelled.jsonl 500 templated repair-order notes with their labels
                                     (value, unit, tool, date, measurement type)
"""

import argparse
import json
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "sandbox"
SANDBOX_FILE = OUT / "apc_sandbox.json"
NOTES_FILE = OUT / "ro_notes_labelled.jsonl"
SEED = 20261216
BASE_DATE = date(2026, 11, 16)  # the demo's assessment date
DEALERS = [
    ("demo", "Northline Motors (sandbox)", "America/Chicago"),
    ("lakeside", "Lakeside Auto (sandbox)", "America/New_York"),
    ("harbor", "Harbor EV Center (sandbox)", "America/Los_Angeles"),
]
EV_MODELS = [
    ("Chevrolet", "Bolt EV", "LT", 65.0, "NMC", 1.8),
    ("Nissan", "Leaf", "SV Plus", 62.0, "NMC", 2.6),
    ("Hyundai", "Ioniq 5", "SEL", 77.4, "NMC", 1.5),
    ("Ford", "Mustang Mach-E", "Premium", 88.0, "NMC", 1.6),
    ("Kia", "EV6", "Wind", 77.4, "NMC", 1.5),
]
# US model years each EV was really sold in, within the years drawn here, and the pack that
# trim had when it differs from the figure above (docs/finals/DEMO_DATA_AUDIT.md).
DRAWN_YEARS = [2019, 2020, 2021, 2022]
REAL_YEARS = {"Ioniq 5": [2022], "Mustang Mach-E": [2021, 2022], "EV6": [2022]}
PACK_BY_YEAR = {("Bolt EV", 2019): 60.0, ("Mustang Mach-E", 2022): 91.0}
# GM did not sell a 2026 Bolt, so that buyer drives home in its stablemate.
NEW_CAR = {"Bolt EV": "Equinox EV"}
# The other makers' own tools do not test a car: a Ford tool reads Fords, LeafSpy reads Leafs.
MAKER_TOOL = {"GM MDI": "Chevrolet", "Hyundai GDS": "Hyundai", "LeafSpy": "Nissan", "Ford FDRS": "Ford", "Kia KDS": "Kia"}
OWN_TOOL = {
    "Chevrolet": ("GM MDI 2", "GM MDI"), "Hyundai": ("Hyundai GDS", "Hyundai GDS"), "Nissan": ("LeafSpy", "LeafSpy"),
    "Ford": ("Ford FDRS", "Ford FDRS"), "Kia": ("Kia KDS", "Kia KDS"),
}
GAS_MODELS = [("Toyota", "Camry", "LE", "GASOLINE"), ("Honda", "CR-V", "EX", "GASOLINE"), ("Toyota", "RAV4 Hybrid", "XLE", "HYBRID")]
# (display name in a note, canonical tool name in the label)
TOOLS = [
    ("Midtronics EV battery tester", "Midtronics"), ("Midtronics", "Midtronics"), ("GM MDI 2", "GM MDI"),
    ("MDI 2", "GM MDI"), ("Hyundai GDS", "Hyundai GDS"), ("LeafSpy", "LeafSpy"), ("Leaf Spy Pro", "LeafSpy"),
    ("Ford FDRS", "Ford FDRS"), ("Autel MaxiSys", "Autel"), ("Kia KDS", "Kia KDS"), ("AVILOO box", "AVILOO"),
]
FIRST = ["Alex", "Priya", "Jordan", "Maria", "Wei", "Sam", "Aisha", "Diego", "Hannah", "Omar"]
LAST = ["Rivera", "Shah", "Kim", "Okafor", "Novak", "Haddad", "Larsen", "Mehta", "Brooks", "Silva"]


# --- notes -------------------------------------------------------------------------------

HEALTH = [
    "Ran {tool} battery test on {date}. SOH {v}%. No faults stored.",
    "Customer concern: reduced range. Performed pack capacity test with {tool}, state of health {v} percent. Advised customer.",
    "HV battery health check {date}: {v}% capacity retention per {tool} report.",
    "Battery health reads {v}% on {tool}. Cells balanced within spec.",
    "Pack SOH: {v}% ({tool}, {date})",
    "{v}% SOH measured {date}, cells within spec. Rotated tires.",
    "Did annual EV inspection. Battery health {v}%. Replaced wiper blades.",
    "State-of-health test with {tool}: {v} pct. Customer informed.",
]
CHARGE = [
    "Vehicle arrived with battery at {c}% charge. Charged overnight.",
    "SOC {c}% on arrival {date}. Washed vehicle.",
    "Customer states car only charged to {c}% at home. Checked charge port, no fault found.",
    "State of charge {c}% at drop off. Performed multipoint inspection.",
    "Charge level {c}% when received. Updated infotainment software.",
]
BOTH = [
    "Battery at {c}% charge on arrival. {tool} test {date}: SOH {v}%.",
    "SOC {c}% when tested; state of health {v}% per {tool}.",
    "Arrived at {c}% SOC. Ran {tool} pack test on {date}, battery health {v}%.",
]
CAPACITY = [
    "Measured usable capacity {k} kWh with {tool} on {date}.",
    "{tool} capacity test {date}: {k} kWh usable.",
]
NONE = [
    "Replaced cabin air filter. Rotated tires.",
    "12V battery tested good. Software update applied.",
    "Customer reports noise from front suspension. Replaced sway bar link.",
    "Brake fluid flush. Adjusted charge port door.",
    "Recall campaign completed. No other concerns.",
    "Inspected HV cables and coolant level, no leaks. No battery test requested.",
]


def _fmt_date(rng, d):
    style = rng.choice(["iso", "us", "month", "none"])
    if style == "iso":
        return str(d), str(d)
    if style == "us":
        return f"{d.month}/{d.day}/{d.year}", str(d)
    if style == "month":
        return d.strftime("%b ") + f"{d.day}, {d.year}", str(d)
    return None, None


def note(rng, kind, health=None, when=None, tool=None):
    """One note and its labels. `health`, `when` and `tool` are drawn when not given."""
    health = health if health is not None else round(rng.uniform(68, 99), rng.choice([0, 1]))
    when = when or BASE_DATE - timedelta(days=rng.randint(5, 700))
    display, canonical = tool or rng.choice(TOOLS)
    shown, label_date = _fmt_date(rng, when)
    charge = rng.randint(15, 100)
    v = f"{health:g}"
    labels = {"value": None, "unit": None, "tool": None, "date": None, "measurement_type": None}
    if kind == "none":
        return rng.choice(NONE), labels
    template = rng.choice({"health": HEALTH, "charge": CHARGE, "both": BOTH, "capacity": CAPACITY}[kind])
    if "{date}" in template and shown is None:
        for gap in ("({tool}, {date})", ", {date}", " on {date}", " {date}"):
            template = template.replace(gap, "({tool})" if gap.startswith("(") else "")
        label_date = None
    if "{date}" not in template:
        label_date = None
    kwh = round(rng.uniform(40, 80), 1)
    text = template.format(tool=display, date=shown, v=v, c=charge, k=kwh)
    labels["tool"] = canonical if "{tool}" in template else None
    labels["date"] = label_date
    if kind in ("health", "both"):
        labels.update(value=float(v), unit="%", measurement_type="health")
    elif kind == "charge":
        labels.update(value=float(charge), unit="%", measurement_type="charge_level")
    else:
        labels.update(value=kwh, unit="kWh", measurement_type="capacity")
    return text, labels


def note_set(n=500, seed=SEED):
    rng = random.Random(seed + 1)
    kinds = ["health"] * 40 + ["charge"] * 20 + ["both"] * 12 + ["capacity"] * 8 + ["none"] * 20
    out = []
    for i in range(n):
        text, labels = note(rng, rng.choice(kinds))
        out.append({"id": f"note-{i + 1:03d}", "note": text, "labels": labels, "synthetic": True})
    return out


# --- sandbox data --------------------------------------------------------------------------


def _ts(d, rng):
    return datetime.combine(d, time(rng.randint(8, 18), rng.randint(0, 59)), timezone.utc).isoformat().replace("+00:00", "Z")


def _vin(dealer_index, kind, n):
    return f"SBX{dealer_index}{kind}{n:011d}"  # 17 characters, valid VIN alphabet


def _customer(rng):
    first, last = rng.choice(FIRST), rng.choice(LAST)
    return {
        "name": f"{first} {last}",
        "phone": f"555-01{rng.randint(10, 99)}",
        "email": f"{first.lower()}.{last.lower()}@example.com",
        "address": f"{rng.randint(10, 999)} Synthetic Ave, Springfield",
    }


def ev_records(index, dealer_id, n, rng, years_offered):
    """One electric car with its repair orders and deals."""
    make, model, trim, kwh, chem, fade = EV_MODELS[n % len(EV_MODELS)]
    vehicles, ros, deals = [], [], []
    year = rng.choice(years_offered)
    kwh = PACK_BY_YEAR.get((model, year), kwh)
    in_service = date(year, rng.randint(1, 12), rng.randint(1, 28))
    years = (BASE_DATE - in_service).days / 365.25
    miles = int(years * rng.randint(9000, 14000))
    vin = _vin(index, "EV", n + 1)
    acv = int(round((34000 - 3200 * years - miles * 0.05 + rng.gauss(0, 900)) / 50) * 50)
    modified = BASE_DATE - timedelta(days=rng.randint(3, 40))
    vehicles.append({
        "vehicleId": f"{dealer_id}-veh-{n + 1:03d}", "vin": vin, "stockNumber": f"S{index}{n + 1:03d}",
        "year": year, "make": make, "model": model, "trim": trim, "fuelType": "ELECTRIC",
        "batteryCapacityKwh": kwh, "batteryChemistry": chem, "odometer": {"value": miles, "unit": "MI"},
        "inServiceDate": str(in_service), "acv": acv, "status": "IN_STOCK", "modifiedTime": _ts(modified, rng),
        "synthetic": True,
    })
    # Repair orders over the car's life: a tool report on some, a free-text note on all.
    visits = sorted(rng.sample(range(60, max(61, int(years * 365) - 30)), k=min(3, max(1, int(years)))), reverse=True)
    for j, days_ago in enumerate(visits):
        when = BASE_DATE - timedelta(days=days_ago)
        age = (when - in_service).days / 365.25
        health = round(100 - fade * age + rng.gauss(0, 0.6), 1)
        tool = rng.choice(TOOLS)
        if MAKER_TOOL.get(tool[1], make) != make:
            tool = OWN_TOOL[make]
        reports = []
        if rng.random() < 0.6:
            reports.append({"tool": tool[1], "measurementType": "SOH", "value": health, "unit": "%", "testedAt": str(when)})
        if rng.random() < 0.2:
            reports.append({"tool": tool[1], "measurementType": "SOC", "value": rng.randint(20, 95), "unit": "%", "testedAt": str(when)})
        kind = rng.choice(["health", "health", "charge", "both", "none"])
        text, _ = note(rng, kind, health=health, when=when, tool=tool)
        ro_mod = when + timedelta(days=1)
        ros.append({
            "repairOrderId": f"{dealer_id}-RO-{n + 1:03d}-{j + 1}", "vin": vin,
            "vehicle": {"vin": vin, "fuelType": "ELECTRIC", "year": year, "make": make, "model": model},
            "openedDate": str(when), "closedDate": str(when),
            "odometer": {"value": int(miles * (1 - days_ago / max(1, years * 365))), "unit": "MI"},
            "operations": [{"opCode": "EVBAT01", "description": "EV battery inspection"}],
            "technicianNotes": text, "diagnosticReports": reports, "customer": _customer(rng),
            "modifiedTime": _ts(ro_mod, rng), "synthetic": True,
        })
    # A third of the EVs came in as trade-ins; most of those have since sold.
    if n % 3 == 0:
        trade_day = BASE_DATE - timedelta(days=rng.randint(40, 120))
        deals.append({
            "dealId": f"{dealer_id}-D-{n + 1:03d}-in", "dealType": "RETAIL", "contractDate": str(trade_day),
            "vin": _vin(index, "NW", n + 1), "vehicle": {"vin": _vin(index, "NW", n + 1), "fuelType": "ELECTRIC", "year": 2026, "make": make, "model": NEW_CAR.get(model, model)},
            "salePrice": 41000 + rng.randint(-2000, 4000),
            "tradeIn": {"vin": vin, "fuelType": "ELECTRIC", "year": year, "make": make, "model": model,
                        "odometer": {"value": miles, "unit": "MI"},
                        "acv": acv + rng.choice([-500, -250, 0, 250]), "allowance": acv + 500, "reconCost": rng.choice([300, 600, 900])},
            "customer": _customer(rng), "modifiedTime": _ts(trade_day, rng), "synthetic": True,
        })
        if rng.random() < 0.75:
            sold = trade_day + timedelta(days=rng.randint(14, 35))
            channel = rng.choice(["RETAIL", "RETAIL", "WHOLESALE"])
            price = acv + (rng.randint(1500, 3500) if channel == "RETAIL" else rng.randint(-800, 600))
            deals.append({
                "dealId": f"{dealer_id}-D-{n + 1:03d}-out", "dealType": channel, "contractDate": str(sold),
                "vin": vin, "vehicle": {"vin": vin, "fuelType": "ELECTRIC", "year": year, "make": make, "model": model},
                "salePrice": price, "customer": _customer(rng), "modifiedTime": _ts(sold, rng), "synthetic": True,
            })
    return vehicles, ros, deals


def dealer_data(index, dealer_id, rng):
    vehicles, ros, deals = [], [], []
    for n in range(14):
        car = ev_records(index, dealer_id, n, rng, DRAWN_YEARS)
        real = REAL_YEARS.get(car[0][0]["model"], DRAWN_YEARS)
        if car[0][0]["year"] not in real:
            # A year that car was never sold in. Draw it again on its own seed, so every
            # other record stays exactly as it was.
            car = ev_records(index, dealer_id, n, random.Random(f"{SEED}-{dealer_id}-{n}"), real)
        for kept, made in zip((vehicles, ros, deals), car):
            kept += made
    for n in range(6):
        make, model, trim, fuel = GAS_MODELS[n % len(GAS_MODELS)]
        vin = _vin(index, "GS", n + 1)
        year = rng.choice(DRAWN_YEARS)
        vehicles.append({
            "vehicleId": f"{dealer_id}-veh-g{n + 1:02d}", "vin": vin, "stockNumber": f"G{index}{n + 1:03d}", "year": year,
            "make": make, "model": model, "trim": trim, "fuelType": fuel, "odometer": {"value": rng.randint(20000, 80000), "unit": "MI"},
            "acv": rng.randint(15000, 26000), "status": "IN_STOCK", "modifiedTime": _ts(BASE_DATE - timedelta(days=rng.randint(3, 40)), rng),
            "synthetic": True,
        })
        when = BASE_DATE - timedelta(days=rng.randint(30, 300))
        ros.append({
            "repairOrderId": f"{dealer_id}-RO-G{n + 1:02d}", "vin": vin, "vehicle": {"vin": vin, "fuelType": fuel},
            "openedDate": str(when), "closedDate": str(when), "odometer": {"value": rng.randint(20000, 80000), "unit": "MI"},
            "operations": [{"opCode": "OIL01", "description": "Oil and filter change"}], "technicianNotes": "Oil and filter changed. 12V battery tested good.",
            "diagnosticReports": [], "customer": _customer(rng), "modifiedTime": _ts(when, rng), "synthetic": True,
        })
    return vehicles, ros, deals


def events(dealer_id, vehicles, ros, deals, rng):
    """The webhook stream in time order. Some inventory records get a later update
    (new odometer and ACV), so a reordered delivery exercises the modified-time rule."""
    out = []
    for kind, items in (("inventory.updated", vehicles), ("repairOrder.closed", ros), ("deal.closed", deals)):
        for item in items:
            out.append((item["modifiedTime"], kind, item))
    for v in vehicles[:4]:
        later = dict(v, odometer={"value": v["odometer"]["value"] + 120, "unit": "MI"}, acv=v["acv"] - 100)
        later["modifiedTime"] = (datetime.fromisoformat(v["modifiedTime"].replace("Z", "+00:00")) + timedelta(days=2)).isoformat().replace("+00:00", "Z")
        out.append((later["modifiedTime"], "inventory.updated", later))
    out.sort(key=lambda e: (e[0], e[1]))
    return [
        {"eventId": f"evt-{dealer_id}-{i + 1:05d}", "eventType": kind, "dealerId": dealer_id, "occurredAt": at, "data": data, "synthetic": True}
        for i, (at, kind, data) in enumerate(out)
    ]


def generate(seed=SEED, dealers=DEALERS):
    rng = random.Random(seed)
    out = {"synthetic": True, "generator": "scripts/sandbox/generate.py", "seed": seed, "base_date": str(BASE_DATE), "dealers": []}
    for index, (dealer_id, name, tz) in enumerate(dealers, start=1):
        vehicles, ros, deals = dealer_data(index, dealer_id, rng)
        latest = {}
        for v in vehicles:
            latest[v["vehicleId"]] = v
        out["dealers"].append({
            "id": dealer_id, "name": name, "timezone": tz, "synthetic": True,
            "inventory": vehicles, "repair_orders": ros, "deals": deals,
            "events": events(dealer_id, vehicles, ros, deals, rng),
        })
    return out


def _dump_sandbox(data):
    return json.dumps(data, indent=1, sort_keys=True) + "\n"


def _dump_notes(notes):
    return "".join(json.dumps(n, sort_keys=True) + "\n" for n in notes)


def main(argv=None):
    p = argparse.ArgumentParser(description="Write the synthetic APC sandbox data and the labelled note set.")
    p.add_argument("--check", action="store_true", help="fail if the committed files differ from a fresh run")
    args = p.parse_args(argv)
    files = {SANDBOX_FILE: _dump_sandbox(generate()), NOTES_FILE: _dump_notes(note_set())}
    if args.check:
        stale = [str(f.relative_to(ROOT)) for f, body in files.items() if not f.is_file() or f.read_text() != body]
        print("stale: " + ", ".join(stale) if stale else "up to date")
        return 1 if stale else 0
    OUT.mkdir(parents=True, exist_ok=True)
    for f, body in files.items():
        f.write_text(body)
        print(f"wrote {f.relative_to(ROOT)} ({len(body) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
