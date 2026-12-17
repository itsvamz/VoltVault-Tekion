"""Write a synthetic, seeded, Tekion-style repair order export with known faults.

    .venv-ml/bin/python -m scripts.synth.tekion_network --size 50k
    .venv-ml/bin/python -m scripts.synth.tekion_network --size 1m --knob km_as_miles=0.02
    .venv-ml/bin/python -m scripts.synth.tekion_network --rows 5000 --tag tiny
    .venv-ml/bin/python -m scripts.synth.tekion_network --size 50k --selfcheck
    .venv-ml/bin/python -m scripts.synth.tekion_network --calibrate-report

Nothing here is a real car, dealer or customer. Makes are fictional, VINs start with SYN and
dealer ids start with synth-. Columns, files and fault names: docs/finals/SCHEMA.md.

How a car fades. health = start - rate * (a * sqrt(years) + b * km / 100,000)
                          - heat * years - late bend
"rate" is the car's own, drawn around its cohort's mean. "heat" depends on the home dealer.
The late bend is for a minority of cars. Age and yearly distance are drawn from the quantiles
of the 2,742 real cars in the Zenodo file; the fade constants in KNOBS were set by a search
so that health matches those cars too. --calibrate-report shows how well that worked.
"""

import argparse
import csv
import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
# Licence register: docs/data-licences.md. Used for calibration only, no row is copied.
DATASETS = ["zenodo-22643868"]
REAL = ROOT / "apps/api/app/data/used_ev_soh_cz_sk_pl.csv"
HEALTH_MODEL = ROOT / "apps/api/app/data/health_model.json"
REPORT = ROOT / "docs/finals/SYNTH_CALIBRATION.md"

SEED = 20261217
SIZES = {"50k": 50_000, "1m": 1_000_000}
KM_PER_MILE = 1.609344
YEAR = 365.25
DAY0 = np.datetime64("2024-11-16")  # day 0 of the export window
END = int((np.datetime64("2026-11-15") - DAY0).astype(int))  # last day
NO_READING = -1
LAB, SCAN, DASH = 0, 1, 2
TEST_TYPES = np.array(["LAB", "SCAN_TOOL", "DASHBOARD", ""])

COLUMNS = [
    "dealerId", "repairOrderId", "vin", "openDate", "closeDate", "odometer", "odometerUnit",
    "opCodes", "fuelType", "make", "model", "modelYear", "packKwh", "inServiceDate",
    "batteryTestAt", "batteryTestType", "batteryTestTool", "batteryTestLabel",
    "batteryHealthPct", "customerName", "customerPhone",
]
DRIFT_NAMES = {"odometer": "mileageIn", "batteryHealthPct": "hvBatterySoh"}
DRIFT_ROWS = 2_000
FAULTS = [
    "duplicate", "out_of_order", "km_as_miles", "charge_as_health", "missing_vin", "junk_dealer",
]

DEALERS = np.array([f"synth-d{i}" for i in range(1, 8)] + ["synth-test"])
DEALER_SHARE = np.array([0.20, 0.17, 0.15, 0.14, 0.13, 0.11, 0.10])
DEALER_HEAT = np.array([0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.05])  # points a year
KM_DEALER, JUNK_DEALER = 6, 7

# make, model, pack kWh, share of cars, how fast the model fades (1 is average)
EV_MODELS = [
    ("Make A", "Model A1", 40, 0.130, 1.18), ("Make A", "Model A2", 62, 0.110, 1.00),
    ("Make A", "Model A3", 77, 0.070, 0.90), ("Make B", "Model B1", 52, 0.100, 1.08),
    ("Make B", "Model B2", 64, 0.120, 0.85), ("Make B", "Model B3", 82, 0.050, 0.95),
    ("Make C", "Model C1", 58, 0.090, 0.92), ("Make C", "Model C2", 75, 0.100, 1.02),
    ("Make C", "Model C3", 95, 0.030, 1.12), ("Make D", "Model D1", 36, 0.060, 1.25),
    ("Make D", "Model D2", 50, 0.050, 0.98), ("Make D", "Model D3", 88, 0.020, 0.88),
    ("Make E", "Model E1", 45, 0.040, 1.10), ("Make E", "Model E2", 70, 0.024, 0.80),
    ("Make E", "Model E3", 100, 0.006, 1.05),
]
ICE_MODELS = [(f"Make {m}", f"Model {m}{i}") for m in "FGHJKLMN" for i in (1, 2, 3)]
OP_CODES = np.array([
    "OIL-FILTER", "TIRE-ROTATE", "BRAKE-INSP", "CABIN-FILTER;TIRE-ROTATE", "RECALL-CHECK",
    "WIPER;MULTI-POINT", "MULTI-POINT", "HV-CHECK", "HV-CHECK;MULTI-POINT", "HV-CHECK;TIRE-ROTATE",
])

KNOBS = {
    # share of EV rows, each
    "duplicate": 0.01, "out_of_order": 0.01, "km_as_miles": 0.01, "charge_as_health": 0.01,
    "missing_vin": 0.01, "junk_dealer": 0.01,
    # shape of the export
    "ev_car_share": 0.02, "ev_row_share": 0.11, "multi_dealer": 0.15,
    "lab": 0.015, "scan": 0.085, "dashboard": 0.12,
    "scan_noise": 1.0, "lab_noise": 0.5,
    # fade, set against the real cars
    "start_sd": 0.5, "sqrt_years": 1.75, "per_100k_km": 4.0, "rate_cv": 0.36, "cohort_sd": 0.04,
    "bend_share": 0.08, "bend_points": 2.0,
}


@dataclass
class Network:
    """One generated export. `columns` holds the file in order; blanks are "" or NaN."""

    columns: dict
    manifest: list  # (row_number, fault, detail), row 1 is the first data row
    cars: dict
    truth: dict
    truth_readings: dict
    meta: dict


def reading_model():
    """Bias and noise of a dashboard reading, learned on the real cars."""
    model = json.loads(HEALTH_MODEL.read_text())["reading_model"]
    return model["bias"], model["noise_sd"]


def real_cars():
    """Age in years, km and tested health of the real cars."""
    with REAL.open() as f:
        rows = list(csv.DictReader(f))
    return tuple(
        np.array([float(r[k]) for r in rows]) / div
        for k, div in (("age_days", YEAR), ("odometer_km", 1), ("independent_soh", 1))
    )


def date_of(day):
    """The calendar date of a day number, or of an array of them."""
    return DAY0 + np.asarray(day).astype("timedelta64[D]")


def model_year(start_day):
    """Cars first sold from October on count as the next model year."""
    return date_of(start_day + 92).astype("datetime64[Y]").astype(int) + 1970


def make_vins(rng, n):
    """Unique 17-character VINs: SYN and 14 letters or digits, never I, O or Q."""
    letters = np.array(list("ABCDEFGHJKLMNPRSTUVWXYZ0123456789"))
    vins = np.empty(0, "U17")
    while len(vins) < n:
        block = np.full((n, 17), "S")
        block[:, 1], block[:, 2] = "Y", "N"
        block[:, 3:] = letters[rng.integers(0, len(letters), (n, 14))]
        fresh = np.ascontiguousarray(block).view("U17").ravel()
        vins = np.concatenate([vins, fresh])
        _, first = np.unique(vins, return_index=True)
        vins = vins[np.sort(first)]
    return vins[:n]


def make_ev_cars(rng, n, knobs):
    """Draw EVs: who they are, how old and driven at one resale moment, and how they fade."""
    age_real, km_real, _ = real_cars()
    grid = np.linspace(0, 1, 201)
    age_q = np.quantile(age_real, grid)

    # Oversample, then keep cars first sold between October 2017 and December 2025.
    m = 2 * n + 200
    snap = rng.integers(0, END + 1, m)
    start = snap - np.maximum(np.interp(rng.random(m), grid, age_q) * YEAR, 1).astype(int)
    low = (np.datetime64("2017-10-01") - DAY0).astype(int)
    high = (np.datetime64("2025-12-31") - DAY0).astype(int)
    keep = np.flatnonzero((start >= low) & (start <= high))[:n]
    snap, start = snap[keep], start[keep]
    year = np.clip(model_year(start), 2018, 2025)

    share = np.array([x[3] for x in EV_MODELS])
    # Yearly distance by age band: the oldest real cars drove less a year.
    age = (snap - start) / YEAR
    pace, u = np.empty(n), rng.random(n)
    for low, high in ((0, 1), (1, 3), (3, 4), (4, 5), (5, 6), (6, 99)):
        band = (age_real >= low) & (age_real < high)
        mine = (age >= low) & (age < high)
        pace[mine] = np.interp(u[mine], grid, np.quantile(km_real[band] / age_real[band], grid))

    model = rng.choice(len(EV_MODELS), n, p=share / share.sum())
    speed = np.array([x[4] for x in EV_MODELS])
    speed = speed / (speed * share).sum() * share.sum()
    cohort_mean = speed[:, None] * rng.normal(1, knobs["cohort_sd"], (len(EV_MODELS), 8))
    shape = 1 / knobs["rate_cv"] ** 2
    rate = cohort_mean[model, year - 2018] * rng.gamma(shape, 1 / shape, n)
    home = rng.choice(7, n, p=DEALER_SHARE)
    return {
        "vin": make_vins(rng, n), "model": model, "year": year, "start_day": start,
        "snap_day": snap, "home": home,
        "km_per_year": pace,
        "start_health": np.minimum(rng.normal(100, knobs["start_sd"], n), 101.5),
        "rate": rate, "heat": DEALER_HEAT[home],
        "bend": rng.random(n) < knobs["bend_share"], "bend_at": rng.uniform(2.5, 7, n),
        "a": knobs["sqrt_years"], "b": knobs["per_100k_km"], "c": knobs["bend_points"],
    }


def km_at(cars, i, day):
    """True km of cars `i` on `day`."""
    return cars["km_per_year"][i] * np.maximum(day - cars["start_day"][i], 0) / YEAR


def health_at(cars, i, day):
    """True health of cars `i` on `day`. It never rises with time."""
    years = np.maximum(day - cars["start_day"][i], 0) / YEAR
    late = np.where(cars["bend"][i], np.maximum(years - cars["bend_at"][i], 0), 0)
    loss = (
        cars["rate"][i] * (cars["a"] * np.sqrt(years) + cars["b"] * km_at(cars, i, day) / 1e5)
        + cars["heat"][i] * years
        + cars["c"] * late**1.5
    )
    return np.maximum(cars["start_health"][i] - loss, 45)


def make_visits(rng, start_day, rows):
    """Spread `rows` visits over the cars, at least one each and 3 days apart.

    Returns the car and the day of each visit, by car and then by day.
    """
    n = len(start_day)
    first = np.maximum(start_day + 5, 0)
    weight = (END + 1 - first) * rng.gamma(6, 1 / 6, n)
    cap = (END + 1 - first) // 6
    count = np.minimum(1 + rng.multinomial(rows - n, weight / weight.sum()), cap)
    while (short := rows - count.sum()) > 0:
        count[rng.choice(np.flatnonzero(count < cap), short, replace=short > n)] += 1
        count = np.minimum(count, cap)
    car = np.repeat(np.arange(n), count)
    nth = np.arange(rows) - np.repeat(np.cumsum(count) - count, count)
    room = (END + 1 - first - 3 * (count - 1))[car]
    u = rng.random(rows)
    u = u[np.lexsort((u, car))]
    return car, first[car] + (u * room).astype(int) + 3 * nth, nth, count


def pick(rng, mask, n, what):
    """Choose n rows where mask is true and take them out of `mask`'s pool."""
    pool = np.flatnonzero(mask)
    if len(pool) < n:
        raise ValueError(f"not enough rows for {n} {what} faults: {len(pool)} fit")
    return np.sort(rng.choice(pool, n, replace=False))


def numbered(prefix, numbers, width):
    """Prefix plus a zero-padded number, as a string array."""
    return np.char.add(prefix, np.char.zfill(numbers.astype(f"U{width}"), width))


def generate(rows, seed=SEED, knobs=None):
    """Make an export of exactly `rows` rows. Same rows, seed and knobs give the same export."""
    unknown = set(knobs or {}) - set(KNOBS)
    if unknown:
        raise ValueError(f"unknown knobs: {sorted(unknown)}")
    k = {**KNOBS, **(knobs or {})}
    rng = np.random.default_rng(seed)
    bias, dash_noise = reading_model()

    # How many rows of each kind, so that the total is exact.
    n_ev_rows = round(rows * k["ev_row_share"])
    n_fault = {f: round(k[f] * n_ev_rows) for f in FAULTS}
    n_dup, n_junk = n_fault["duplicate"], n_fault["junk_dealer"]
    n_sessions = round(n_fault["charge_as_health"] / 9)
    n_unlabelled = round(n_fault["charge_as_health"] / 3)
    n_label = n_fault["charge_as_health"] - n_unlabelled - 3 * n_sessions
    n_base = n_ev_rows - n_dup - n_junk - 2 * n_sessions
    n_ev = round(rows * k["ev_car_share"])
    n_ice_rows = rows - n_ev_rows
    n_ice = round(n_ice_rows / 5.5)
    if n_base < n_ev:
        raise ValueError("too few EV rows for the number of EVs")

    cars = make_ev_cars(rng, n_ev, k)

    # ---- EV repair orders, by car and day
    car, day, nth, count = make_visits(rng, cars["start_day"], n_base)
    dealer = cars["home"][car].copy()
    movers = pick(rng, count >= 2, min(round(k["multi_dealer"] * n_ev), (count >= 2).sum()), "move")
    moved_to = np.full(n_ev, -1)
    moved_to[movers] = (cars["home"][movers] + rng.integers(1, 7, len(movers))) % 7
    moves_at = np.full(n_ev, 10**6)
    moves_at[movers] = 1 + (rng.random(len(movers)) * (count[movers] - 1)).astype(int)
    dealer = np.where(nth >= moves_at[car], moved_to[car], dealer)

    minute = rng.integers(8 * 60, 17 * 60, n_base)
    u = rng.random(n_base)
    test = np.full(n_base, NO_READING)
    test[u < k["lab"] + k["scan"] + k["dashboard"]] = DASH
    test[u < k["lab"] + k["scan"]] = SCAN
    test[u < k["lab"]] = LAB
    truth = health_at(cars, car, day)
    noise = rng.standard_normal(n_base)
    health = np.select(
        [test == LAB, test == SCAN, test == DASH],
        [
            truth + k["lab_noise"] * noise,
            np.minimum(truth + k["scan_noise"] * noise, 100),
            np.minimum(truth + bias + dash_noise * noise, 100),
        ],
        np.nan,
    )
    soc_label = np.zeros(n_base, bool)
    fault = np.full(n_base, "", "U16")
    detail = np.full(n_base, "", "U48")

    # ---- faults on existing rows; `free` keeps it to one fault a row
    free = np.ones(n_base, bool)
    has_next = np.r_[car[1:] == car[:-1], False]
    late = pick(rng, has_next & (np.arange(n_base) % 2 == 0), n_fault["out_of_order"], "out_of_order")
    free[late] = free[late + 1] = False
    fault[late] = "out_of_order"

    charge_fits = free & (test > LAB)
    chosen = pick(rng, charge_fits, n_label + n_unlabelled + n_sessions, "charge_as_health")
    free[chosen] = False
    chosen = rng.permutation(chosen)
    label, unlabelled, session = np.split(chosen, [n_label, n_label + n_unlabelled])
    fault[chosen] = "charge_as_health"
    detail[label], detail[unlabelled], detail[session] = "label", "unlabelled", "session"
    soc_label[label] = True
    health[label] = rng.uniform(15, 100, n_label)
    health[unlabelled] = rng.uniform(15, 95, n_unlabelled)
    test[session] = SCAN
    minute[session] = rng.integers(8 * 60, 11 * 60, n_sessions)
    health[session] = rng.uniform(40, 60, n_sessions)

    source = pick(rng, free, n_dup, "duplicate")
    free[source] = False
    km_rows = pick(rng, free & (dealer != KM_DEALER), n_fault["km_as_miles"], "km_as_miles")
    free[km_rows] = False
    fault[km_rows] = "km_as_miles"
    blank = pick(rng, free, n_fault["missing_vin"], "missing_vin")
    fault[blank] = "missing_vin"
    detail[blank] = np.char.add("vin=", cars["vin"][car[blank]])

    miles = np.rint(km_at(cars, car, day) / KM_PER_MILE).astype(np.int64)
    odometer = np.where(
        dealer == KM_DEALER, np.rint(km_at(cars, car, day)).astype(np.int64), miles
    )
    odometer[km_rows] = np.rint(miles[km_rows] * KM_PER_MILE)
    detail[km_rows] = np.char.add("true_miles=", miles[km_rows].astype("U9"))

    # ---- two more repair orders for each charging session, the same day
    step1 = rng.uniform(8, 18, n_sessions)
    step2 = rng.uniform(8, 18, n_sessions)
    take = np.r_[np.arange(n_base), session, session]
    ev = {
        "car": car[take], "day": day[take], "dealer": dealer[take], "test": test[take],
        "truth": truth[take], "odometer": odometer[take], "soc": soc_label[take],
        "fault": fault[take], "detail": detail[take],
        "minute": np.r_[minute, minute[session] + 45, minute[session] + 90],
        "health": np.r_[health, health[session] + step1, health[session] + step1 + step2],
    }
    n_ev_real = len(take)

    # ---- petrol and hybrid cars
    ice_start = rng.integers(
        (np.datetime64("2012-01-01") - DAY0).astype(int),
        (np.datetime64("2025-12-31") - DAY0).astype(int), n_ice,
    )
    ice_car, ice_day, _, _ = make_visits(rng, ice_start, n_ice_rows)
    ice_home = rng.choice(7, n_ice, p=DEALER_SHARE)
    ice_pace = rng.lognormal(np.log(19_000), 0.4, n_ice)  # km a year, no source, petrol only
    ice_km = ice_pace[ice_car] * (ice_day - ice_start[ice_car]) / YEAR
    ice_dealer = ice_home[ice_car]
    ice_odo = np.rint(np.where(ice_dealer == KM_DEALER, ice_km, ice_km / KM_PER_MILE))

    # ---- junk test dealer: random noise in every field
    junk_day = np.sort(rng.integers(0, END + 1, n_junk))

    # ---- one table: EV rows, petrol rows, junk rows
    n_ice_total = n_ice_rows
    total = n_ev_real + n_ice_total + n_junk
    e, g, j = slice(0, n_ev_real), slice(n_ev_real, n_ev_real + n_ice_total), slice(total - n_junk, total)

    def column(dtype, fill, ev_part=None, ice_part=None, junk_part=None):
        out = np.full(total, fill, dtype)
        for where, part in ((e, ev_part), (g, ice_part), (j, junk_part)):
            if part is not None:
                out[where] = part
        return out

    dealer_code = column(np.int8, JUNK_DEALER, ev["dealer"], ice_dealer)
    close_day = column(np.int64, 0, ev["day"], ice_day, junk_day)
    at_minute = column(
        np.int64, 0, ev["minute"], rng.integers(480, 1020, n_ice_total), rng.integers(480, 1020, n_junk)
    )
    kind = column(np.int64, NO_READING, ev["test"], None, rng.integers(0, 3, n_junk))
    row_fault = column("U16", "", ev["fault"], None, "junk_dealer")
    row_detail = column("U48", "", ev["detail"])
    row_health = column(np.float64, np.nan, ev["health"])
    row_odo = column(np.int64, 0, ev["odometer"], ice_odo)
    car_no = column(np.int64, 0, ev["car"], ice_car + n_ev, np.arange(n_junk) + n_ev + n_ice)
    soc = column(bool, False, ev["soc"])

    names = [x[0] for x in EV_MODELS] + [x[0] for x in ICE_MODELS]
    models = [x[1] for x in EV_MODELS] + [x[1] for x in ICE_MODELS]
    ice_model = rng.integers(0, len(ICE_MODELS), n_ice) + len(EV_MODELS)
    model_code = column(
        np.int64, 0, cars["model"][ev["car"]], ice_model[ice_car], rng.integers(0, len(EV_MODELS), n_junk)
    )
    packs = np.array([float(x[2]) for x in EV_MODELS] + [np.nan] * len(ICE_MODELS))
    years = column(
        np.int64, 0, cars["year"][ev["car"]], np.minimum(model_year(ice_start), 2025)[ice_car],
        rng.integers(2018, 2026, n_junk),
    )
    ice_fuel = np.where(rng.random(n_ice) < 0.15, 2, 1)
    fuel = np.array(["ELECTRIC", "GASOLINE", "HYBRID"])[column(np.int64, 0, None, ice_fuel[ice_car])]
    vin = column("U17", "", cars["vin"][ev["car"]], None)
    ice_vin = make_vins(rng, n_ice + n_junk)
    vin[g] = ice_vin[ice_car]
    vin[j] = ice_vin[n_ice:]
    vin[row_fault == "missing_vin"] = ""
    in_service = column(
        "U10", "", date_of(cars["start_day"]).astype("U10")[ev["car"]],
        date_of(ice_start).astype("U10")[ice_car],
        date_of(-rng.integers(0, 2500, n_junk)).astype("U10"),
    )
    open_day = np.maximum(close_day - rng.choice(4, total, p=[0.6, 0.25, 0.1, 0.05]), 0)
    open_day[row_detail == "session"] = close_day[row_detail == "session"]
    close_text = date_of(close_day).astype("U10")
    open_text = date_of(open_day).astype("U10")
    ops = np.where(kind == NO_READING, rng.integers(0, 7, total), rng.integers(7, 10, total))
    unit = np.where(dealer_code == KM_DEALER, "KM", "MI")

    # Junk: every field is noise. A few rows land inside the normal limits by luck, and say so.
    if n_junk:
        roll = rng.random((n_junk, 4))
        bad = np.c_[roll[:, 0] < 0.6, roll[:, 1] < 0.4, roll[:, 2] < 0.5, roll[:, 3] < 0.2]
        ids = np.array(["TEST", "TESTVIN0000000000", "IOQIOQIOQIOQIOQIO", "11111", "DO NOT USE", "XXXXXXXXX"])
        days = np.array(["2099-12-31", "1900-01-01", "2026-02-31", "00/00/0000", "2031-06-15"])
        vin[j] = np.where(bad[:, 0], ids[rng.integers(0, len(ids), n_junk)], vin[j])
        wild = np.where(rng.random(n_junk) < 0.5, -rng.integers(1, 10**5, n_junk),
                        rng.integers(1_000_001, 10**8, n_junk))
        row_odo[j] = np.where(bad[:, 1], wild, rng.integers(0, 300_000, n_junk))
        row_health[j] = np.where(
            bad[:, 2], rng.choice([-40.0, 0.0, 7.0, 180.0, 999.0], n_junk), rng.uniform(40, 100, n_junk)
        )
        close_text[j] = np.where(bad[:, 3], days[rng.integers(0, len(days), n_junk)], close_text[j])
        what = np.full(n_junk, "", "U48")
        for i, name in enumerate(["vin", "odometer", "health", "date"]):
            what = np.where(bad[:, i], np.char.add(np.char.add(what, " "), name), what)
        what = np.char.lstrip(what)
        row_detail[j] = np.where(what == "", "in_range", what)

    # ---- file order: by close date and time, then the late rows and the copies
    order = np.lexsort((np.arange(total), at_minute, close_day))
    rank = np.empty(total)
    rank[order] = np.arange(total)
    rank[late] = rank[late + 1] + 0.5
    lag = rng.integers(1, max(2, rows // 50), n_dup)
    take = np.r_[np.arange(total), source]
    key = np.r_[rank, rank[source] + lag + 0.75]
    order = np.argsort(key, kind="stable")
    take = take[order]
    place = np.empty(len(order), np.int64)
    place[order] = np.arange(1, rows + 1)  # row number in the file
    row_detail[late] = np.char.add("after_row=", place[late + 1].astype("U9"))

    ro_number = np.empty(total, np.int64)
    ro_number[np.lexsort((at_minute, close_day))] = np.arange(1, total + 1)
    tests = np.datetime_as_string(date_of(close_day).astype("datetime64[m]") + at_minute.astype("timedelta64[m]"), unit="m")
    has_reading = kind != NO_READING
    phone = np.char.add("555-01", np.char.zfill((np.arange(100)).astype("U2"), 2))
    tools = np.array(["Lab bench 1", "Scan tool 2", "Dashboard", ""])
    columns = {
        "dealerId": DEALERS[dealer_code], "repairOrderId": numbered("RO", ro_number, 8), "vin": vin,
        "openDate": open_text, "closeDate": close_text, "odometer": row_odo, "odometerUnit": unit,
        "opCodes": OP_CODES[ops], "fuelType": fuel, "make": np.array(names)[model_code],
        "model": np.array(models)[model_code], "modelYear": years, "packKwh": packs[model_code],
        "inServiceDate": in_service, "batteryTestAt": np.where(has_reading, tests, ""),
        "batteryTestType": TEST_TYPES[kind], "batteryTestTool": tools[kind],
        "batteryTestLabel": np.where(has_reading, np.where(soc, "SOC", "SOH"), ""),
        "batteryHealthPct": np.round(row_health, 1),
        "customerName": numbered("Sample Customer ", car_no + 1, 6), "customerPhone": phone[car_no % 100],
    }
    columns = {name: columns[name][take] for name in COLUMNS}

    # ---- the answer key
    row_fault, row_detail = row_fault[take], row_detail[take]
    copies = place[total:]
    row_fault[copies - 1] = "duplicate"
    row_detail[copies - 1] = np.char.add("copy_of_row=", place[source].astype("U9"))
    bad_rows = np.flatnonzero(row_fault != "")
    manifest = list(
        zip((bad_rows + 1).tolist(), row_fault[bad_rows].tolist(), row_detail[bad_rows].tolist())
    )
    with_reading = np.flatnonzero((take < n_ev_real) & has_reading[take])
    everyone = np.arange(n_ev)
    now = health_at(cars, everyone, END)
    age = (END - cars["start_day"]) / YEAR
    cohort = [
        f"{EV_MODELS[m][0]}|{EV_MODELS[m][1]}|{y}|{EV_MODELS[m][2]}"
        for m, y in zip(cars["model"].tolist(), cars["year"].tolist())
    ]
    variants = {v: sum(1 for m in manifest if m[2] == v) for v in ("label", "session", "unlabelled")}
    sizes = np.unique(cohort, return_counts=True)[1]
    tested = kind[:n_base] != NO_READING
    return Network(
        columns=columns,
        manifest=manifest,
        cars=cars,
        truth={
            "vin": cars["vin"], "cohort": np.array(cohort),
            "true_rate": np.round((cars["start_health"] - now) / age, 4),
            "last_year_loss": np.round(health_at(cars, everyone, END - 365) - now, 4),
            "true_health": np.round(now, 3), "start_health": np.round(cars["start_health"], 3),
            "age_years": np.round(age, 3), "odometer_km": np.rint(km_at(cars, everyone, END)).astype(int),
            "late_bend": cars["bend"].astype(int),
        },
        truth_readings={
            "row_number": with_reading + 1, "vin": cars["vin"][ev["car"][take[with_reading]]],
            "true_health": np.round(ev["truth"][take[with_reading]], 3),
        },
        meta={
            "synthetic": True, "rows": rows, "seed": seed, "knobs": k,
            "dashboard_bias": bias, "dashboard_noise_sd": dash_noise,
            "truth_date": str(date_of(END)),
            "counts": {
                "ev_cars": n_ev, "ev_rows": n_ev_rows, "petrol_and_hybrid_cars": n_ice,
                "petrol_and_hybrid_rows": n_ice_rows, "ev_rows_with_reading": len(with_reading) + n_junk,
                "reading_share_before_faults": round(float(tested.mean()), 4),
                "multi_dealer_ev_cars": len(movers),
                "cohorts": len(sizes), "cohorts_under_30_cars": int((sizes < 30).sum()),
                "smallest_cohort": int(sizes.min()), "largest_cohort": int(sizes.max()),
                "faults": {f: int((row_fault == f).sum()) for f in FAULTS},
                "charge_as_health_variants": variants,
            },
        },
    )


# ---- files


def to_arrow(columns):
    """Arrow table; blank text and NaN become null."""
    import pyarrow as pa

    arrays = {}
    for name, values in columns.items():
        if values.dtype.kind == "U":
            arrays[name] = pa.array(values, pa.string(), mask=values == "")
        else:
            arrays[name] = pa.array(values, from_pandas=True)
    return pa.table(arrays)


def write_csv(table, path):
    """Plain CSV, gzipped when the name ends in .gz. No value needs a quote."""
    import pyarrow as pa
    from pyarrow import csv as pacsv

    with pa.output_stream(str(path), compression="gzip" if path.suffix == ".gz" else None) as out:
        out.write((",".join(table.column_names) + "\n").encode())
        pacsv.write_csv(table, out, pacsv.WriteOptions(include_header=False, quoting_style="none"))


def write(network, out, name):
    """Write all files of one export. Returns their paths."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    out.mkdir(parents=True, exist_ok=True)
    base = f"network_{name}"
    paths = {
        x: out / f"{base}.{x}"
        for x in ("csv.gz", "parquet", "manifest.csv", "truth.csv", "truth_readings.csv", "drift.csv", "meta.json")
    }
    table = to_arrow(network.columns)
    write_csv(table, paths["csv.gz"])
    pq.write_table(table, paths["parquet"], compression="zstd")
    rows, faults, details = zip(*network.manifest) if network.manifest else ((), (), ())
    manifest = {
        "row_number": pa.array(rows, pa.int64()), "fault": pa.array(faults, pa.string()),
        "detail": pa.array(details, pa.string()),
    }
    write_csv(pa.table(manifest), paths["manifest.csv"])
    write_csv(to_arrow(network.truth), paths["truth.csv"])
    write_csv(to_arrow(network.truth_readings), paths["truth_readings.csv"])
    drift = table.slice(0, DRIFT_ROWS)
    write_csv(
        drift.rename_columns([DRIFT_NAMES.get(c, c) for c in drift.column_names]), paths["drift.csv"]
    )
    paths["meta.json"].write_text(json.dumps(network.meta, indent=2) + "\n")
    return list(paths.values())


# ---- checks


def fingerprint(network):
    """One hash of everything in an export."""
    h = hashlib.sha256()
    for part in (network.columns, network.truth, network.truth_readings):
        for name, values in part.items():
            h.update(name.encode() + values.tobytes())
    h.update(repr(network.manifest).encode())
    return h.hexdigest()


def check(network):
    """Compare an export with its own answer key. Returns a list of problems, empty when fine."""
    c, meta, cars = network.columns, network.meta, network.cars
    rows, knobs = meta["rows"], meta["knobs"]
    problems = []

    def expect(ok, message):
        if not ok:
            problems.append(message)

    expect(list(c) == COLUMNS, "columns differ from SCHEMA.md")
    expect(all(len(v) == rows for v in c.values()), "row count is not exact")
    expect(np.char.startswith(c["dealerId"], "synth-").all(), "a dealer is not synth-")
    allowed = {x[0] for x in EV_MODELS} | {x[0] for x in ICE_MODELS}
    expect(set(np.unique(c["make"]).tolist()) <= allowed, "a make is not fictional")
    expect(np.char.startswith(c["customerName"], "Sample Customer ").all(), "a customer looks real")

    fault = np.full(rows, "", "U16")
    detail = np.full(rows, "", "U48")
    seen = [m[0] for m in network.manifest]
    expect(len(seen) == len(set(seen)), "a row has two faults")
    for number, name, text in network.manifest:
        fault[number - 1], detail[number - 1] = name, text
    for name in FAULTS:
        expect((fault == name).sum() == round(knobs[name] * meta["counts"]["ev_rows"]), f"{name} count")
    electric = c["fuelType"] == "ELECTRIC"
    expect(electric[fault != ""].all(), "a fault is on a petrol car")
    expect(np.isnan(c["batteryHealthPct"][~electric]).all(), "a petrol car has a reading")

    junk = c["dealerId"] == "synth-test"
    expect(((fault == "junk_dealer") == junk).all(), "junk rows and the test dealer differ")
    expect(((c["vin"] == "") == (fault == "missing_vin")).all(), "missing_vin does not match blank VINs")
    vins = np.unique(c["vin"][~junk & (c["vin"] != "")])
    codes = np.ascontiguousarray(vins).view("U1").reshape(-1, 17)
    expect((codes != "").all() and np.char.startswith(vins, "SYN").all(), "a VIN is not SYN and 17 long")
    expect(not np.isin(codes, ["I", "O", "Q"]).any(), "a VIN has I, O or Q")
    for name in ("openDate", "closeDate"):
        expect((c[name][~junk] <= "2026-11-16").all(), f"{name} is after the end")
    expect((c["openDate"][~junk] <= c["closeDate"][~junk]).all(), "closed before opened")
    expect((c["inServiceDate"][~junk] <= c["openDate"][~junk]).all(), "a visit before the car was sold")

    for i in np.flatnonzero(fault == "duplicate"):
        first = int(detail[i].split("=")[1]) - 1
        same = all(c[n][i] == c[n][first] or c[n][i] != c[n][i] for n in COLUMNS)
        expect(first < i and same and fault[first] == "", f"row {i + 1} is not a later copy of a clean row")
    for i in np.flatnonzero(fault == "out_of_order"):
        other = int(detail[i].split("=")[1]) - 1
        ok = other < i and c["vin"][other] == c["vin"][i] and c["closeDate"][other] > c["closeDate"][i]
        expect(ok, f"row {i + 1} is not after a later repair order")
    ordered = c["closeDate"][(fault != "duplicate") & (fault != "out_of_order") & ~junk]
    expect((ordered[1:] >= ordered[:-1]).all(), "the other rows are not in date order")
    expect(((c["batteryTestLabel"] == "SOC") == (detail == "label")).all(), "SOC labels do not match")
    session = np.flatnonzero(detail == "session")
    session = session[np.lexsort((c["batteryTestAt"][session], c["vin"][session]))].reshape(-1, 3)
    value = c["batteryHealthPct"][session]
    expect((np.diff(value, axis=1) > 5).all(), "a charging session does not climb")
    for name in ("vin", "closeDate"):
        expect((c[name][session] == c[name][session[:, :1]]).all(), "a session is not one car and day")

    # Odometers: right against the truth everywhere except the km_as_miles rows.
    number = {v: i for i, v in enumerate(cars["vin"].tolist())}
    named = np.flatnonzero(electric & ~junk & (c["vin"] != ""))
    who = np.array([number[v] for v in c["vin"][named].tolist()])
    day = (c["closeDate"][named].astype("datetime64[D]") - DAY0).astype(int)
    km = km_at(cars, who, day)
    factor = np.where(
        (c["odometerUnit"][named] == "KM") | (fault[named] == "km_as_miles"), 1, 1 / KM_PER_MILE
    )
    expect((np.abs(c["odometer"][named] - km * factor) <= 1.5).all(), "an odometer is off")
    expect((c["odometerUnit"][fault == "km_as_miles"] == "MI").all(), "km_as_miles must say MI")
    expect(((c["odometerUnit"] == "KM") == (c["dealerId"] == "synth-d7")).all(), "only synth-d7 uses KM")

    days = np.arange(0, END + 1, 30)
    path = np.array([health_at(cars, np.arange(len(number)), d) for d in days])
    expect((np.diff(path, axis=0) <= 1e-9).all(), "a true health rises")

    pairs = np.unique(np.char.add(np.char.add(c["vin"][named], "|"), c["dealerId"][named]))
    per_car = np.unique(np.char.partition(pairs, "|")[:, 0], return_counts=True)[1]
    share = (per_car > 1).sum() / len(number)
    expect(abs(share - knobs["multi_dealer"]) < 0.02, f"multi-dealer share is {share:.3f}")

    readings = network.truth_readings
    at = readings["row_number"] - 1
    with_reading = np.flatnonzero(electric & ~junk & ~np.isnan(c["batteryHealthPct"]))
    expect(np.array_equal(at, with_reading), "truth readings point at the wrong rows")
    gap = (c["batteryHealthPct"][at] - readings["true_health"])[fault[at] != "charge_as_health"]
    expect(np.abs(gap).max() < 8 * meta["dashboard_noise_sd"], "a reading is far from the truth")
    return problems


# ---- calibration


def snapshot(network_cars, knobs, seed):
    """Each car once, at its resale moment, with a lab test: what the real file holds."""
    everyone = np.arange(len(network_cars["vin"]))
    day = network_cars["snap_day"]
    noise = np.random.default_rng([seed, 1]).normal(0, knobs["lab_noise"], len(everyone))
    age = (day - network_cars["start_day"]) / YEAR
    return age, km_at(network_cars, everyone, day), np.round(health_at(network_cars, everyone, day) + noise, 1)


def compare(real, made):
    """Mean, sd, percentiles and a two-sample KS test for each measure."""
    from scipy.stats import ks_2samp

    def measures(age, km, health):
        old = age >= 1
        return {
            "Age, years": age, "Distance, km": km, "Health, %": health,
            "Yearly fade, points (cars 1 year or older)": (100 - health[old]) / age[old],
        }

    out = []
    for (name, r), m in zip(measures(*real).items(), measures(*made).values()):
        ks = ks_2samp(r, m)
        stats = [[len(x), x.mean(), x.std(ddof=1), *np.percentile(x, [10, 50, 90])] for x in (r, m)]
        out.append((name, stats[0], stats[1], float(ks.statistic), float(ks.pvalue)))
    return out


def calibrate_report(seed, knobs, path=REPORT):
    """Write the real against synthetic table for the cars of the 1m export."""
    k = {**KNOBS, **knobs}
    network = generate(SIZES["1m"], seed, knobs)
    real, made = real_cars(), snapshot(network.cars, k, seed)
    results = compare(real, made)
    pooled = [float((100 - h).sum() / a.sum()) for a, _, h in (real, made)]
    lines = [
        "# Synthetic network: calibration against the real cars", "",
        "Written by `.venv-ml/bin/python -m scripts.synth.tekion_network --calibrate-report`"
        f" with seed {seed}. Do not edit by hand.", "",
        f"Real: {len(real[0]):,} cars tested at resale (Zenodo 10.5281/zenodo.22643868, CC BY 4.0)."
        f" Synthetic: the {len(made[0]):,} EVs of the 1m export, each seen once at a random resale"
        " moment, with lab test noise added. This is about the test data. It is not model performance.", "",
        "| Measure | Cars | Count | Mean | SD | 10th | 50th | 90th |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, r, m, _, _ in results:
        digits = 0 if "km" in name else 2
        for who, s in (("real", r), ("synthetic", m)):
            lines.append(f"| {name} | {who} | {s[0]:,} | " + " | ".join(f"{x:,.{digits}f}" for x in s[1:]) + " |")
    lines += [
        "", f"All lost points divided by all years: real {pooled[0]:.2f} a year, synthetic {pooled[1]:.2f} a year.",
        "", "## Two-sample Kolmogorov-Smirnov test", "",
        "The statistic is the largest gap between the two cumulative curves: 0 is identical, 1 is fully apart.", "",
        "| Measure | Statistic | p-value |", "| --- | --- | --- |",
    ]
    for name, _, _, statistic, p in results:
        lines.append(f"| {name} | {statistic:.3f} | {p:.2g} |")
    low = [name.split(",")[0].lower() for name, *_, p in results if p < 0.05]
    lines.append("")
    if low:
        lines.append(
            f"The p-value is below 0.05 for: {', '.join(low)}. So the two groups are not the same there."
            " With samples this large, small differences also give small p-values, so read the statistic"
            " and the table for the size of the gap."
        )
    else:
        lines.append("No p-value is below 0.05. That does not prove the two groups are the same.")
    whole = float((real[2] % 1 == 0).mean())
    lines += [
        "", "## Known differences", "",
        "- Age and yearly distance are drawn from the real cars' quantiles, so a close match there is by"
        " design. Health comes from the fade formula, with constants set by search against the same cars.",
        "- Model years stop at 2018, so the oldest real cars have no match."
        f" Oldest: real {real[0].max():.1f} years, synthetic {made[0].max():.1f} years.",
        f"- {whole:.0%} of the real health values are whole numbers. The synthetic values are not rounded that way.",
        "- Makes, models, dealers, and how fast each one fades, are made up. None stands for a real brand or place.", "",
    ]
    path.write_text("\n".join(lines))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--size", choices=SIZES, default="50k")
    parser.add_argument("--rows", type=int, help="any row count, instead of --size")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--out", type=Path, default=ROOT / "data/synthetic")
    parser.add_argument("--tag", help="name in the file names, instead of the size")
    parser.add_argument("--knob", action="append", default=[], metavar="NAME=VALUE",
                        help=f"change a rate or constant; names: {', '.join(KNOBS)}")
    parser.add_argument("--selfcheck", action="store_true", help="check an export in memory, write nothing")
    parser.add_argument("--calibrate-report", action="store_true", help=f"write {REPORT.relative_to(ROOT)}")
    args = parser.parse_args()
    knobs = {name: float(value) for name, value in (x.split("=", 1) for x in args.knob)}
    if args.calibrate_report:
        print(calibrate_report(args.seed, knobs))
        return
    rows = args.rows or SIZES[args.size]
    began = time.perf_counter()
    network = generate(rows, args.seed, knobs)
    made = time.perf_counter()
    if args.selfcheck:
        problems = check(network)
        if fingerprint(network) != fingerprint(generate(rows, args.seed, knobs)):
            problems.append("the same seed gave a different export")
        print("\n".join(problems) or f"ok: {rows:,} rows, seed {args.seed}")
        raise SystemExit(bool(problems))
    paths = write(network, args.out, args.tag or (str(args.rows) if args.rows else args.size))
    print(json.dumps(network.meta["counts"], indent=2))
    for path in paths:
        print(f"{path.stat().st_size / 1e6:9.2f} MB  {path}")
    print(f"generated in {made - began:.1f} s, written in {time.perf_counter() - made:.1f} s")


if __name__ == "__main__":
    main()
