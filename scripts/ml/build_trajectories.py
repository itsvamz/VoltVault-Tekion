"""Build the Model L trajectory table from the field datasets (Turn 7.1, build order task 4).

    .venv-ml/bin/python -m scripts.ml.build_trajectories

Writes:
- docs/ml/trajectories.csv: vehicle_id, dataset, date, km, value, kind, chemistry, model
- docs/ml/trajectories_usage.csv: per vehicle usage features for the usage adjuster
- docs/ml/trajectories.md: counts per dataset, the label rule and every excluded test

Only `bev-commercial-fleets` (RWTH, CC BY 4.0) has data on disk and is cleared to train;
the other Model L datasets are listed with zero rows and the reason (fetch_field_data.py).

Label rule, fixed before any model was fitted (TECH_PLAN rule 1: an independent target):
1. Each capacity-test date gives one reading. The chassis-dynamometer discharge is the
   designed test, so its measured charge throughput (Ah, current integrated over time) is
   the label. If the discharge is missing or partial, the full recharge right after it is
   used instead.
2. A test counts only if it covers a state-of-charge window of at least 85 points (first
   to last logged value). Shorter windows measure less charge for reasons other than
   ageing, so they are excluded and listed. The car's state of charge is used only for
   this check, never as the label.
3. Gaps of more than 60 seconds between samples are not integrated.
4. value = 100 x Ah / reference, where the reference is the highest valid Ah of the same
   model and direction in this dataset. So health is "% of the best tested pack of that
   model in the dataset", not of the nameplate, which the dataset does not give.
"""

import csv
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.ml.fetch_field_data import SOURCES, folder, register, require_train

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "ml"
DATASETS = ["bev-commercial-fleets"]
MIN_WINDOW = 85.0
MAX_GAP_S = 60.0
FAST_CHARGE_W = 11_000  # above an 11 kW three-phase AC wallbox counts as fast charging
COLUMNS = ["vehicle_id", "dataset", "date", "km", "value", "kind", "chemistry", "model"]


def datenum(x):
    """MATLAB datenum (days from year 0) to a Python datetime."""
    return datetime.fromordinal(int(x)) + timedelta(days=float(x) % 1) - timedelta(days=366)


def model_of(vehicle):
    return vehicle.split("-")[0]


def measure(g):
    """One test direction: start time, km, SoC window and integrated Ah."""
    g = g.sort_values("time_num")
    t = g.time_num.to_numpy() * 86400.0
    dt = np.diff(t, prepend=t[0])
    dt[dt > MAX_GAP_S] = 0.0
    ah = float(np.nansum(g.Current.to_numpy() * dt) / 3600.0)
    soc = g.SoC_Real.dropna()
    window = abs(float(soc.iloc[-1]) - float(soc.iloc[0])) if len(soc) >= 2 else None
    km = g.Odometer.dropna()
    return {
        "start": datenum(g.time_num.min()),
        "km": float(km.min()) if len(km) else None,
        "window": window,
        "ah": abs(ah),
    }


def rwth_tests(base):
    tests = []
    for path in sorted((base / "capacity_test").glob("*_capacity_tests.parquet")):
        vehicle = path.name.split("_")[0]
        df = pd.read_parquet(path, columns=["time_num", "Odometer", "Current", "SoC_Real", "test_number", "test_direction"])
        for (number, direction), g in df.groupby(["test_number", "test_direction"]):
            m = measure(g)
            tests.append({"vehicle": vehicle, "test": int(number), "direction": "discharge" if direction < 0 else "charge", **m})
    return tests


def choose(tests):
    """Apply rules 1 and 2. Returns (chosen, excluded) lists of test dicts."""
    chosen, excluded = [], []
    by_test = {}
    for t in tests:
        by_test.setdefault((t["vehicle"], t["test"]), {})[t["direction"]] = t
    for key in sorted(by_test):
        pair = by_test[key]
        pick = None
        for direction in ("discharge", "charge"):
            t = pair.get(direction)
            if t is None:
                continue
            if t["window"] is not None and t["window"] >= MIN_WINDOW and t["ah"] > 0:
                pick = t
                break
            excluded.append(dict(t, reason=f"{direction} window {t['window']:.1f} points" if t["window"] is not None else f"{direction} has no state-of-charge log"))
        if pick:
            chosen.append(pick)
    return chosen, excluded


def rows_from(chosen):
    refs = {}
    for t in chosen:
        k = (model_of(t["vehicle"]), t["direction"])
        refs[k] = max(refs.get(k, 0.0), t["ah"])
    rows = []
    for t in sorted(chosen, key=lambda t: (t["vehicle"], t["start"])):
        rows.append({
            "vehicle_id": "rwth-" + t["vehicle"],
            "dataset": "bev-commercial-fleets",
            "date": t["start"].date().isoformat(),
            "km": "" if t["km"] is None else int(round(t["km"])),
            "value": round(100.0 * t["ah"] / refs[(model_of(t["vehicle"]), t["direction"])], 2),
            "kind": "capacity_test",
            "chemistry": "not recorded",
            "model": model_of(t["vehicle"]),
            "_ah": round(t["ah"], 2),
            "_direction": t["direction"],
            "_window": round(t["window"], 1),
        })
    return rows, {f"{m} {d}": round(v, 2) for (m, d), v in sorted(refs.items())}


def usage(base):
    """Per vehicle: km a year, fast-charge share of charged energy, mean outdoor temperature."""
    out = []
    for path in sorted((base / "field_test").glob("*.parquet")):
        vehicle = path.stem
        df = pd.read_parquet(path, columns=["time_num", "Odometer", "Temp_Ambient", "Power", "Speed"])
        t = df.time_num.to_numpy() * 86400.0
        dt = np.diff(t, prepend=t[0])
        dt[dt > MAX_GAP_S] = 0.0
        power = df.Power.to_numpy()
        charging = (power > 0) & (np.nan_to_num(df.Speed.to_numpy()) == 0)
        energy = np.nansum(np.where(charging, power * dt, 0.0))
        fast = np.nansum(np.where(charging & (power > FAST_CHARGE_W), power * dt, 0.0))
        odo = df.dropna(subset=["Odometer"])
        years = (odo.time_num.max() - odo.time_num.min()) / 365.25
        km = float(odo.Odometer.max() - odo.Odometer.min())
        out.append({
            "vehicle_id": "rwth-" + vehicle,
            "km_per_year": round(km / years) if years > 0 else "",
            "fast_charge_share": round(float(fast / energy), 4) if energy > 0 else "",
            "mean_temp_c": round(float(df.Temp_Ambient.mean()), 1),
            "logged_years": round(float(years), 2),
        })
    return out


def write_csv(path, rows, columns):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main():
    table = register()
    for i in DATASETS:
        require_train(i, table)
    base = folder("bev-commercial-fleets")
    tests = rwth_tests(base)
    chosen, excluded = choose(tests)
    rows, refs = rows_from(chosen)
    write_csv(OUT / "trajectories.csv", rows, COLUMNS)
    use = usage(base)
    write_csv(OUT / "trajectories_usage.csv", use, ["vehicle_id", "km_per_year", "fast_charge_share", "mean_temp_c", "logged_years"])

    per_vehicle = {}
    for r in rows:
        per_vehicle.setdefault(r["vehicle_id"], []).append(r)
    lines = [
        "# Model L trajectories",
        "",
        "Built by `scripts/ml/build_trajectories.py` from the files in `data/raw/field/`. The table is",
        "`docs/ml/trajectories.csv`; usage features per car are in `docs/ml/trajectories_usage.csv`.",
        "",
        "## Counts per dataset",
        "",
        "| Dataset | Allowed use | Kind | Vehicles | Readings | Note |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for i, s in SOURCES.items():
        if i == "bev-commercial-fleets":
            lines.append(f"| `{i}` | {table.get(i)} | tested | {len(per_vehicle)} | {len(rows)} | Chassis-dynamometer capacity tests, 2014 to 2016 |")
        else:
            lines.append(f"| `{i}` | {table.get(i)} | {s['kind']} | 0 | 0 | {s['method']} |")
    lines += [
        "",
        "No BMS-only or estimated dataset is both cleared and on disk, so the prior spread of",
        "ageing rates comes from the tested cars alone.",
        "",
        "## Label rule",
        "",
        "Fixed before any model was fitted. See the docstring of `build_trajectories.py`:",
        "one reading per test date; the dynamometer discharge is preferred, then the recharge;",
        f"a test needs a state-of-charge window of at least {MIN_WINDOW:.0f} points; health is",
        "100 x Ah / the best valid Ah of the same model and direction in this dataset",
        "(\"% of the best tested pack of that model in the dataset\", not of the nameplate).",
        "",
        "Reference Ah: " + "; ".join(f"{k} {v}" for k, v in refs.items()) + ".",
        "",
        "## Readings per vehicle",
        "",
        "| Vehicle | Model | Readings | First | Last | Span (years) | Health first -> last |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for v, rs in per_vehicle.items():
        span = (datetime.fromisoformat(rs[-1]["date"]) - datetime.fromisoformat(rs[0]["date"])).days / 365.25
        lines.append(f"| {v} | {rs[0]['model']} | {len(rs)} | {rs[0]['date']} | {rs[-1]['date']} | {span:.2f} | {rs[0]['value']} -> {rs[-1]['value']} |")
    lines += ["", f"## Excluded test directions ({len(excluded)})", "", "| Vehicle | Test | Direction | Date | Reason |", "| --- | --- | --- | --- | --- |"]
    for t in excluded:
        lines.append(f"| rwth-{t['vehicle']} | {t['test']} | {t['direction']} | {t['start'].date()} | {t['reason']} |")
    lines += [
        "",
        "Attribution: Rücker, Figgener, Schoeneberger and Sauer (RWTH Aachen, 2024), dataset DOI",
        "10.18154/RWTH-2024-01907, CC BY 4.0. Values here are derived (integrated charge throughput).",
        "",
    ]
    (OUT / "trajectories.md").write_text("\n".join(lines))
    print(f"{len(rows)} readings from {len(per_vehicle)} vehicles; {len(excluded)} test directions excluded")
    for v, rs in per_vehicle.items():
        print(f"  {v:16} " + "  ".join(f"{r['date']} {r['km']}km {r['value']}% ({r['_direction'][0]} {r['_window']})" for r in rs))
    print("references", refs)
    for u in use:
        print("  usage", u)


if __name__ == "__main__":
    main()
