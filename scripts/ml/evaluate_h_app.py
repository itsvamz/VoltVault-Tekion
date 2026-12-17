"""The app's own forecast on the held-out cars: today's path against the hybrid (step 3).

    OMP_NUM_THREADS=1 .venv-ml/bin/python -m scripts.ml.evaluate_h_app

A model can do well on its own and still lose its gain inside the app. So this runs the code a
dealer uses (domain.assess, then forecast.fit) on each of the 549 development-test cars with its
BMS reading on the test day, and compares the 80% range with the independent test. Both models
learn from the training split only. Writes docs/ml/reports/h_app_path.json. It changes nothing.
"""

import json
import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
from datetime import date, timedelta  # noqa: E402

from apps.api.app import circularity, forecast, health_model  # noqa: E402
from apps.api.app.domain import assess  # noqa: E402
from apps.api.app.ml import metrics  # noqa: E402
from scripts import train_health_model as T  # noqa: E402
from apps.api.app.ml import h_challengers as C  # noqa: E402
from scripts.ml import h_common, tracking, train_h_hybrid, train_h_lgbm  # noqa: E402

DATASETS = ["zenodo-22643868"]
OUT = h_common.ROOT / "docs/ml/reports/h_app_path.json"
KWH = {0: 35.0, 1: 50.0, 2: 70.0, 3: 90.0}  # any size inside the band gives the same band


def car(r):
    """The development-test car as the app would hold it."""
    start = date(r["reg_year"], 7, 1)
    today = start + timedelta(days=round(r["x"][0] * 365.25))
    miles = r["x"][1] * 10000 / health_model.KM_PER_MILE
    v = {"id": "c", "pack": "original", "make": "Anonymous", "model": f"band {r['x'][2]}", "year": r["reg_year"], "in_service": start.isoformat(),
         "miles": miles, "registration_year": r["reg_year"]}
    reading = {"id": "r", "vehicle": "c", "pack": "original", "state": "confirmed", "measurement": "health", "basis": "usable capacity",
               "source": "OEM dashboard", "method": "BMS capacity estimate", "value": min(100.0, r["bms"]), "miles": miles, "date": today.isoformat()}
    return v, [reading], today


def through_the_app(rows, params):
    for band, kwh in KWH.items():
        circularity.CAPACITY[("Anonymous", f"band {band}")] = (kwh, kwh)
    before, health_model.hybrid = health_model.hybrid, lambda: params
    try:
        out = []
        for i, r in enumerate(rows):
            v, readings, today = car(r)
            f = forecast.fit(v, readings, assess(readings, "original", today), [], today)
            mid, sd = forecast._band(f["mean"], f["cov"], f["now"], f["noise"])
            out.append((i, r["y"], mid - forecast.Z * sd, mid, mid + forecast.Z * sd, r["x"][0]))
        return out
    finally:
        health_model.hybrid = before


def year_check(train, cal, test):
    """Why the hybrid has no registration year: the same young cars, with and without one year
    added to it, through a LightGBM that does use it. Nothing else about the cars changes."""
    params = train_h_lgbm.fit(train, cal, reading=True, year=True).export
    young = [(i, r) for i, r in enumerate(test) if r["x"][0] < train_h_hybrid.SWITCH_YEARS]

    def score(shift):
        out = [(i, r["y"], *C.lgbm_band(params, C.features(*r["x"], r["reg_year"] + shift, r["bms"])), r["x"][0]) for i, r in young]
        s = metrics.summarize(out, seed=T.SEED)
        return {k: s[k] for k in ("cars", "mean_abs_error", "coverage", "mean_width")}

    return {"label": "LightGBM with the reading and registration year, cars under 7 years", "as_tested": score(0), "one_year_later": score(1)}


def main():
    rows = T.load()
    train, cal, test = T.split(rows)
    now, new = through_the_app(test, None), through_the_app(test, train_h_hybrid.export(rows))
    report = {
        "label": "The app's forecast on 549 held-out cars from Czechia, Slovakia and Poland (development test), one BMS reading each",
        "dataset": {"id": DATASETS[0], "version": rows.version}, "target_coverage": 0.8,
        "in_use": metrics.summarize(now, seed=T.SEED), "hybrid": metrics.summarize(new, seed=T.SEED),
        "improvement": metrics.paired_improvement_ci(now, new, T.SEED),
        "registration_year_check": year_check(train, cal, test),
    }
    OUT.write_text(json.dumps(report, indent=1) + "\n")
    tracking.log_run("h_app_path", report=report, artifacts=[OUT])
    for k in ("in_use", "hybrid"):
        s = report[k]
        print(f"{k}: error {s['mean_abs_error']}, coverage {s['coverage']}, width {s['mean_width']}",
              [(g["from_years"], g["cars"], g["coverage"]) for g in s["by_age_group"]])
    print("improvement", report["improvement"], report["registration_year_check"])


if __name__ == "__main__":
    main()
