"""Reading correction by group (Turn 9; TECH_PLAN Model H "Reading correction").

    .venv/bin/python -m scripts.ml.train_h_reading

Today one learned bias (-0.7) and noise (2.6) correct every car's BMS (dashboard) reading.
This generalises it per group. With no make in the Zenodo file, the groups are the ones it
has, both stated before evaluation:
- `reading_by_band`: per pack-size band;
- `reading_by_age`: per age group (0-3, 3-4, 4-5, 5-7, 7+ years), aimed at the 0-4 year
  with-reading coverage gap.

The objective is the Optimized Kalman Filter's (Greenberg et al. 2023): choose the noise
settings that minimise the squared error of the filtered estimate on training cars. Here
the filter is one update with a bias term and a per-car prior variance, which the OKF
package's API does not express, so the two numbers per group are found by the same exact
grid search the incumbent uses. The update itself is Model L's (`model_l.update`, via
`h_challengers.fuse`). A group with fewer than MIN_GROUP training cars keeps the pooled
values. Ranges: Mondrian conformal per age group, as for the incumbent.

Also writes docs/ml/reports/h_reading_gap.json: BMS minus Aviloo by age group on the
training cars, the evidence for why the 0-4 year with-reading gap is or isn't closed.
"""

import json

from apps.api.app.ml import h_challengers as C
from scripts import train_health_model as T
from scripts.ml import evaluate as E
from scripts.ml import h_common

DATASETS = ["zenodo-22643868"]
MIN_GROUP = 100
OUT = h_common.ROOT / "apps/api/app/data/h_reading.json"


def grid(cases, fine):
    step = 1 if fine else 2
    best = None
    for b10 in range(-30, 31, step):
        for n10 in range(5, 81, step):
            bias, noise = b10 / 10, n10 / 10
            sse = sum((y - C.fuse(mid, sd, bms, bias, noise)) ** 2 for (mid, sd), bms, y in cases)
            if best is None or sse < best[0]:
                best = (sse, bias, noise)
    return {"bias": best[1], "noise_sd": best[2], "train_cars": len(cases)}


def fit_by(group_of):
    def fit(train, cal, fine=True):
        prior_band = E._linear(train, cal)

        def prior_of(r):
            lo, mid, hi = prior_band(r)
            return mid, (hi - lo) / (2 * T.Z80)

        cases = {}
        for r in train:
            cases.setdefault(group_of(r), []).append((prior_of(r), r["bms"], r["y"]))
        pooled = grid([c for v in cases.values() for c in v], fine)
        params = {"pooled": pooled, "groups": {str(g): grid(v, fine) for g, v in cases.items() if len(v) >= MIN_GROUP}}

        def mean(r):
            bias, noise = C.reading_params(params, group_of(r))
            return C.fuse(*prior_of(r), r["bms"], bias, noise)

        half = E._mondrian(cal, lambda r: abs(r["y"] - mean(r)))

        def band(r):
            m, h = mean(r), half[T.group(r["x"][0])]
            return m - h, m, m + h

        band.params = {"pooled": pooled, "groups": params["groups"], "min_group": MIN_GROUP}
        band.export = dict(params, half_width=half)
        return band

    return fit


E.CANDIDATES["reading_by_band"] = {"fit": fit_by(lambda r: int(r["x"][2])), "uses_reading": True,
                                   "label": "Linear + reading correction per pack band"}
E.CANDIDATES["reading_by_age"] = {"fit": fit_by(lambda r: C.age_group(r["x"][0])), "uses_reading": True,
                                  "label": "Linear + reading correction per age group"}


def gap_evidence(rows):
    """BMS minus the independent test, per age group, on the training split only."""
    train, _, _ = T.split(rows)
    out = []
    for g, lo in enumerate(T.GROUPS):
        d = [r["bms"] - r["y"] for r in train if T.group(r["x"][0]) == g]
        m = sum(d) / len(d)
        sd = (sum((v - m) ** 2 for v in d) / (len(d) - 1)) ** 0.5
        over = sum(r["bms"] >= 100 for r in train if T.group(r["x"][0]) == g)
        out.append({"from_years": lo, "train_cars": len(d), "bms_minus_test_mean": round(m, 2),
                    "bms_minus_test_sd": round(sd, 2), "bms_at_or_above_100": over})
    return out


def main():
    rows = T.load()
    reports = {n: h_common.run(n, rows=rows) for n in ("reading_by_band", "reading_by_age")}
    (E.REPORTS / "h_reading_gap.json").write_text(json.dumps({"by_age_group": gap_evidence(rows)}, indent=1) + "\n")
    winners = [n for n, r in reports.items() if r["passes_rule_9"]]
    if winners:
        train, cal, _ = T.split(rows)
        OUT.write_text(json.dumps({"status": "in_use", "variants": {n: E.CANDIDATES[n]["fit"](train, cal).export for n in winners}}) + "\n")
    elif OUT.exists():
        OUT.unlink()
    print("winners:", winners or "none")


if __name__ == "__main__":
    main()
