"""Step 7 of the sandbox page: learn from Tekion outcomes. SYNTHETIC data, nothing goes live.

The sample feed brings past trade-ins whose battery was tested independently some weeks later. When
the feed arrives, Model H's prediction for each car is saved. "Train on this Tekion data" matches
those predictions to the tests, refits a small challenger and compares both on cars held out of the
fit, under the selection rule our real models pass through (ml/metrics.selection_passes).

The challenger is Model H's own straight line, fitted again on the real Zenodo cars plus the Tekion
cars, with one addition: a wear rate for each car model, as in the network's cohorts. The Zenodo
cars carry no make or model, so only dealer data can teach that. Everything is closed-form.

The result is written to the sandbox dealer only. The live model file is never written.
"""

import hashlib
import json
import os
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from .. import health_model
from ..ml import metrics
from ..ml.cohort import MIN_CARS
from ..store import engine, get, now, put, serialize_write
from .dealers import SANDBOX_DEALER as DEALER

DATA = Path(__file__).resolve().parents[1] / "data"
ALPHA = 0.2  # the range should hold for 80% of cars
FAILED = ("is not at least", "does not exclude", "is wider", "is lower", "drops more")  # how metrics words a failed check
LEARN, CALIBRATE = 0.5, 0.67  # of the cars: half to learn, a sixth to set the range, the rest held out


def enabled():
    """Off by default. Without it the page shows six steps, as before."""
    return os.getenv("FEATURE_TEKION_LEARN", "").strip().lower() in ("1", "true", "on", "yes")


def features(car):
    """[1, age in years, 10,000 km, pack band] on the day of the trade-in, as Model H uses them."""
    age = (date.fromisoformat(car["traded_in"]) - date.fromisoformat(car["in_service"])).days / 365.25
    return [1.0, age, car["miles"] * health_model.KM_PER_MILE / 10000, float(health_model.band_of(car["kwh"]))]


def predict(coef, x, wear=0.0):
    return sum(b * v for b, v in zip(coef, x)) + wear * x[1]


def remember(s):
    """When the feed arrives: save the past trade-ins with what Model H says about each, before
    anything has learned from them. The caller holds the sandbox dealer's write lock."""
    if not enabled() or get(s, "sandbox_learn", "outcomes", DEALER):
        return
    coef = health_model.model()["linear"]["coef"]
    cars = json.loads((DATA / "tekion_sample_outcomes.json").read_text())["cars"]
    rows = [dict(c, predicted=round(predict(coef, features(c)), 3)) for c in cars]
    put(s, "sandbox_learn", "outcomes", {"id": "outcomes", "synthetic": True, "predicted_at": now(), "cars": rows}, DEALER)


def part(vin):
    """learn, calibrate or held_out: fixed by the VIN, so a car never changes sides."""
    u = int(hashlib.sha256(vin.encode()).hexdigest()[:8], 16) / 2**32
    return "learn" if u < LEARN else "calibrate" if u < CALIBRATE else "held_out"


def solve(a, b):
    """Solve a x = b for a small dense system (Gaussian elimination with pivoting)."""
    k = len(b)
    m = [list(row) + [v] for row, v in zip(a, b)]
    for c in range(k):
        p = max(range(c, k), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        for r in range(k):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[i][k] / m[i][i] for i in range(k)]


def fit(cars):
    """(line, {car model: extra wear per year}) from the Zenodo sums plus these cars. A model's
    wear counts in full only with many cars: it is weighted n / (n + MIN_CARS)."""
    z = json.loads((DATA / "zenodo_health_sums.json").read_text())
    xtx, xty = [row[:] for row in z["xtx"]], z["xty"][:]
    xs = [features(c) for c in cars]
    for x, c in zip(xs, cars):
        for i in range(4):
            xty[i] += x[i] * c["tested_health"]
            for j in range(4):
                xtx[i][j] += x[i] * x[j]
    coef = solve(xtx, xty)
    groups = {}
    for x, c in zip(xs, cars):
        groups.setdefault(c["model"], []).append((x[1], c["tested_health"] - predict(coef, x)))
    wear = {m: sum(a * r for a, r in g) / sum(a * a for a, _ in g) * len(g) / (len(g) + MIN_CARS) for m, g in groups.items()}
    return coef, wear


def conformal(scores):
    """The split-conformal score: at least 80% of new cars like these fall within it."""
    s = sorted(scores)
    return s[min(len(s), -int(-(len(s) + 1) * (1 - ALPHA) // 1)) - 1]


def _rows(cars, mids, scale):
    out = []
    for c, mid in zip(cars, mids):
        age = features(c)[1]
        half = health_model.half_width(age) * scale
        out.append((c["vin"], c["tested_health"], mid - half, min(100.0, mid), min(100.0, mid + half), age))
    return out


def evaluate(cars):
    """Fit the challenger, score it and the current model on the held-out cars, apply the rule."""
    sides = {"learn": [], "calibrate": [], "held_out": []}
    for c in cars:
        sides[part(c["vin"])].append(c)
    coef, wear = fit(sides["learn"])

    def challenger(c):
        return predict(coef, features(c), wear.get(c["model"], 0.0))

    # The range keeps Model H's shape by age and is scaled on the calibration cars.
    scale = conformal(abs(c["tested_health"] - min(100.0, challenger(c))) / health_model.half_width(features(c)[1]) for c in sides["calibrate"])
    held = sides["held_out"]
    current_rows = _rows(held, [c["predicted"] for c in held], 1.0)
    challenger_rows = _rows(held, [challenger(c) for c in held], scale)
    current, new = metrics.summarize(current_rows), metrics.summarize(challenger_rows)
    new["improvement"] = metrics.paired_improvement_ci(current_rows, challenger_rows)
    promote, reasons = metrics.selection_passes(new, current)

    def short(m):
        return {"error": m["mean_abs_error"], "coverage": m["coverage"], "width": m["mean_width"]}

    return {
        "synthetic": True, "matched": len(cars), "learned_from": len(sides["learn"]), "calibrated_on": len(sides["calibrate"]), "held_out": len(held),
        "real_cars": json.loads((DATA / "zenodo_health_sums.json").read_text())["cars"],
        "current": short(current), "challenger": short(new), "improvement": new["improvement"],
        "decision": "Promote" if promote else "Keep current model",
        "checks": [{"text": r, "ok": not any(f in r for f in FAILED)} for r in reasons],
    }


def train():
    """Run the comparison with no transaction open, then save it in a short one."""
    with Session(engine) as s:
        found = get(s, "sandbox_learn", "outcomes", DEALER)
    if not found:
        return None
    result = dict(evaluate(found["cars"]), id="result", at=now())
    with Session(engine) as s:
        serialize_write(s, dealer=DEALER)
        if not get(s, "sandbox_learn", "outcomes", DEALER):
            return None  # cleared while we were working
        put(s, "sandbox_learn", "result", result, DEALER)
        s.commit()
    return result


def view(s=None):
    """None when the step is off."""
    if not enabled():
        return None
    if s is None:
        return {"matched": 0, "result": None}
    found = get(s, "sandbox_learn", "outcomes", DEALER)
    return {"matched": len(found["cars"]) if found else 0, "result": get(s, "sandbox_learn", "result", DEALER)}
