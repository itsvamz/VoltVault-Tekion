"""Proof 4: check the network pipeline against synthetic truth. Not real-world accuracy.

    DATABASE_URL=<local, loaded with network_1m> .venv/bin/python -m scripts.synth.harness

For every car a sharing dealer has seen, predict its health on 15 Nov 2026 four ways and compare
with the true value, which the pipeline never reads:
- global: Model H from age and mileage, no readings and no cohorts (a dealer's first day);
- one dealer: cohorts and readings from that dealer only;
- network: cohorts and readings from every sharing dealer;
- shipped: as network, but with the cohort_model.json that ships, learned on the development seed.
Writes docs/ml/reports/finals_synthetic.json and section 4 of docs/finals/PROOFS.md."""

import csv
import json
import sys
from pathlib import Path

from sqlalchemy import text

from apps.api.app import health_model
from apps.api.app.ml import cohort, metrics
from apps.api.app.network import tables
from scripts.ml import train_cohort as T

ROOT = Path(__file__).resolve().parents[2]
EXPORT = ROOT / "data/synthetic/network_fresh"  # --tag fresh, a seed not used while building
REPORT = ROOT / "docs/ml/reports/finals_synthetic.json"
PROOFS = ROOT / "docs/finals/PROOFS.md"
MARK = "## 4."
AS_OF = "2026-11-15"


def model_h(car, age):
    b0, b_age, b_km, b_band = health_model.model()["linear"]["coef"]
    km = car["km_per_year"] * age / 10000
    mid = b0 + b_age * age + b_km * km + b_band * cohort.band_of(car["kwh"])
    half = health_model.model()["linear"]["half_width"][health_model._group(age)]
    return mid - half, mid, mid + half


def predict(params, car, age):
    p = cohort.predict(params, car, age)
    return (p["low"], p["health"], p["high"]) if p else model_h(car, age)


def summary(rows):
    if not rows:
        return None
    s = metrics.summarize(rows, seed=4, n=200)
    return {k: s[k] for k in ("cars", "mean_abs_error", "mean_abs_error_ci", "coverage", "coverage_ci", "mean_width")}


def rescore():
    """After a change to the checks: take the new scorecard, leave the model figures of the one run alone."""
    report = json.loads(REPORT.read_text())
    report.setdefault("faults_before_fix", report["faults"])
    report["faults"] = scorecard()
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    write(report)


def scorecard():
    with tables.reader("demo") as c:
        return json.loads(c.execute(text("SELECT report FROM ingest_run WHERE status='done' ORDER BY rows_in DESC LIMIT 1")).scalar())["scorecard"]


def main():
    truth = {r["vin"]: float(r["true_health"]) for r in csv.DictReader(Path(f"{EXPORT}.truth.csv").open())}
    sharing = T.dealers()
    network, _ = T.read_cars(sharing)
    shared_params = T.train(network)
    shipped = cohort.load()
    ways = ("global", "one_dealer", "network", "shipped")
    rows = {w: {"all": [], "cold": [], "read": []} for w in ways}
    per_dealer = []
    levels = {"one_dealer": {}, "network": {}}
    for d in sharing:
        own, _ = T.read_cars([d])
        own_params = T.train(own)
        mine = {w: [] for w in ways}
        for vin, car in own.items():
            if vin not in truth:
                continue
            age = T.years(car["in_service"], AS_OF)
            y = truth[vin]
            guess = {"global": model_h(car, age), "one_dealer": predict(own_params, car, age), "network": predict(shared_params, network[vin], age), "shipped": predict(shipped, network[vin], age)}
            group = "read" if car["readings"] else "cold"
            for w, (lo, mid, hi) in guess.items():
                row = (f"{d}:{vin}", y, lo, mid, hi, age)
                rows[w]["all"].append(row)
                rows[w][group].append(row)
                mine[w].append(abs(y - mid))
            for w, params, c in (("one_dealer", own_params, car), ("network", shared_params, network[vin])):
                level = cohort.lookup(params, c["make"], c["model"], c["year"], c["kwh"])[0]
                levels[w][level] = levels[w].get(level, 0) + 1
        per_dealer.append({"dealer": d, "cars": len(mine["global"]), "cars_with_own_reading": sum(bool(c["readings"]) for c in own.values()),
                           "cars_with_any_reading": sum(bool(network[v]["readings"]) for v in own), **{w: round(sum(v) / len(v), 3) for w, v in mine.items()}})
    total = sum(p["cars"] for p in per_dealer)
    report = {
        "synthetic": True, "label": "Synthetic. Checks the pipeline, not real-world accuracy", "seed": json.loads(Path(f"{EXPORT}.meta.json").read_text())["seed"], "shipped_model": shipped["version"], "as_of": AS_OF, "dealers": len(sharing),
        "results": {w: {g: summary(r) for g, r in rows[w].items()} for w in ways}, "levels": levels, "per_dealer": per_dealer,
        "coverage_of_cars": {"cars": total, "own_dealer": round(sum(p["cars_with_own_reading"] for p in per_dealer) / total, 4), "any_dealer": round(sum(p["cars_with_any_reading"] for p in per_dealer) / total, 4)},
        "faults": scorecard(),
    }
    REPORT.write_text(json.dumps(report, indent=1) + "\n")
    write(report)
    print(json.dumps({k: report[k] for k in ("results", "levels", "coverage_of_cars")}, indent=1))


def write(r):
    names = {"global": "Model H only, no readings", "one_dealer": "One dealer's readings", "network": "All sharing dealers", "shipped": "All sharing dealers, shipped model file"}
    lines = [f"{MARK} Synthetic harness", "", "**Synthetic. This checks that the pipeline works. It is not real-world accuracy.**", "",
             f"{r['coverage_of_cars']['cars']:,} car and dealer pairs, {r['dealers']} sharing dealers, fictional makes. Each estimate is compared with the true health the generator wrote, which the pipeline never reads.", "",
             "| Estimate | Error, all cars | Error, cars with no reading at their dealer | 80% range covers | Range width |", "| --- | --- | --- | --- | --- |"]
    for w, name in names.items():
        a, c = r["results"][w]["all"], r["results"][w]["cold"]
        lines.append(f"| {name} | {a['mean_abs_error']:.2f} | {c['mean_abs_error']:.2f} | {a['coverage']:.1%} | {a['mean_width']:.2f} |")
    f = r["faults"]
    cov = r["coverage_of_cars"]
    lines += ["", f"- Cars with a battery reading: {cov['own_dealer']:.1%} at their own dealer, {cov['any_dealer']:.1%} at any sharing dealer.",
              f"- Fault checks on the 1,000,000-row file: {f['caught']:,} of {f['injected']:,} injected faults caught (recall {f['recall']:.1%}, precision {f['precision']:.1%}). {f['good_rows_stopped']} good rows were stopped and {f['good_rows_changed']} were changed by mistake, out of {f['good_rows']:,}.", "",
              "| Fault | Injected | Caught | Missed |", "| --- | --- | --- | --- |"]
    lines += [f"| {x['fault']} | {x['injected']:,} | {x['caught']:,} | {x['missed']:,} |" for x in f["faults"]]
    old = r.get("faults_before_fix")
    if old:
        lines += ["", f"Before one fix to the odometer check, the same file gave {old['caught']:,} caught, {old['good_rows_stopped']} good rows stopped and {old['good_rows_changed']} changed. The fix was found on the development seed: hold the visit that disagrees with the most others, not the ones after it."]
    lines += ["", "What it misses: charge percentages typed under the normal health label with nothing else to give them away, and some km readings, about half of them on cars with only one or two visits to compare. We add no rule that holds every surprisingly low value, because it would also hide packs that are really failing.", "",
              f"Seed {r['seed']}, drawn at random after the method and the shipped model file were frozen, and run once. The shipped row uses a model file learned on the earlier development seed. Development figures are in PROGRESS.md.", "",
              "Commands, on a local database: `python -m scripts.synth.tekion_network --size 1m --seed " + str(r["seed"]) + " --tag fresh`, `python -m scripts.synth.load_local data/synthetic/network_fresh.csv.gz`, `python -m scripts.synth.harness`.", ""]
    lines += ["## 5. What did not work", "",
              "- **A curve instead of a line.** The square root of age did not pass rule 9 on real cars: 2.234 points of error against 2.220 for the straight line (section 3). The line stays.",
              "- **Pooling on the RWTH fleet cars is inconclusive.** Over nine cars it beats each car's own line by 1.86 points, but the interval, -0.50 to 5.01, includes zero. Assuming no change since the last test did better than both (section 2).",
              "- **More cars stop helping at about 500.** Error is 2.23 with 500 real cars and 2.22 with 1,645 (section 1). More cars make the estimate steadier, not much more accurate.",
              "- **Charge typed as health, with no other clue, still gets through:** " + f"{next(x['missed'] for x in f['faults'] if x['fault'] == 'charge_as_health'):,} of 1,100 in the synthetic file (section 4).", ""]
    PROOFS.write_text(PROOFS.read_text().split(MARK)[0] + "\n".join(lines))


if __name__ == "__main__":
    rescore() if "--faults-only" in sys.argv else main()
