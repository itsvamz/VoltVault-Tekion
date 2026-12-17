"""Evaluation metrics for VoltVault's models (TECH_PLAN rules 5, 8 and 9). Pure Python.

A prediction is one row: (car_id, y, low, mid, high, age_years). Every summary reports the
average error, the coverage of the range and its width, each with a 95% bootstrap
interval that resamples cars (not rows), so repeat rows of one car move together.
"""

import math
import random

AGE_GROUPS = [0, 3, 4, 5, 7]  # lower edges in years, the same groups as the health model
BOOTSTRAP = 1000
LARGE_GROUP = 100  # rule 9: coverage may not drop in any age group with 100+ test cars
SMALL_GROUP_DROP = 0.05  # rule 9: smaller groups may drop by at most 5 points
MIN_GAIN = 0.05  # rule 9: average error at least 5% lower
EPS = 1e-9
# The selection rule in force (TECH_PLAN rule 9). "proposed" is the replacement written there on
# 17 Dec 2026. Change this only when both team members have agreed, then rerun the training
# scripts: a model that passes is then written to the app's data folder and used.
RULE = "rule-9"
TARGET = 0.8
NEAR_TARGET, NEAR_TARGET_GROUP = 0.03, 0.05


def age_group(age, edges=AGE_GROUPS):
    return max(i for i, e in enumerate(edges) if age >= e)


def grouped_kfold(groups, k=5, repeats=3, seed=20261204):
    """Repeated K-fold split by group: no car is in both the training and test side.

    Returns a list of (repeat, fold, train_index, test_index).
    """
    ids = sorted(set(groups))
    out = []
    for rep in range(repeats):
        order = ids[:]
        random.Random(f"{seed}:{rep}").shuffle(order)
        fold_of = {g: i % k for i, g in enumerate(order)}
        for f in range(k):
            test = [i for i, g in enumerate(groups) if fold_of[g] == f]
            train = [i for i, g in enumerate(groups) if fold_of[g] != f]
            out.append((rep, f, train, test))
    return out


def _percentile(sorted_values, q):
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def _per_car(rows):
    cars = {}
    for car, y, lo, mid, hi, _ in rows:
        c = cars.setdefault(car, [0, 0.0, 0.0, 0.0])
        c[0] += 1
        c[1] += abs(y - mid)
        c[2] += lo - EPS <= y <= hi + EPS
        c[3] += hi - lo
    return list(cars.values())


def _ci(cars, index, seed, n=BOOTSTRAP):
    """95% percentile bootstrap interval of sum(cars[index]) / sum(rows), resampling cars."""
    if not cars:
        return None
    rng = random.Random(seed)
    stats = []
    m = len(cars)
    for _ in range(n):
        rows = total = 0.0
        for _ in range(m):
            c = cars[rng.randrange(m)]
            rows += c[0]
            total += c[index]
        stats.append(total / rows)
    stats.sort()
    return [_percentile(stats, 0.025), _percentile(stats, 0.975)]


def summarize(rows, seed=0, edges=AGE_GROUPS, n=BOOTSTRAP):
    """Error, coverage and width with 95% bootstrap intervals, overall and per age group."""
    cars = _per_car(rows)
    count = sum(c[0] for c in cars)

    def block(cs, s):
        k = sum(c[0] for c in cs)
        return {
            "cars": len(cs),
            "rows": int(k),
            "mean_abs_error": round(sum(c[1] for c in cs) / k, 3),
            "mean_abs_error_ci": _r(_ci(cs, 1, s, n)),
            "coverage": round(sum(c[2] for c in cs) / k, 3),
            "coverage_ci": _r(_ci(cs, 2, s + 1, n)),
            "mean_width": round(sum(c[3] for c in cs) / k, 3),
            "mean_width_ci": _r(_ci(cs, 3, s + 2, n)),
        }

    out = block(cars, seed) if count else {"cars": 0, "rows": 0}
    groups = []
    for g, edge in enumerate(edges):
        sub = _per_car([r for r in rows if age_group(r[5], edges) == g])
        if sub:
            b = block(sub, seed + 10 * (g + 1))
            groups.append({"from_years": edge, **b})
        else:
            groups.append({"from_years": edge, "cars": 0, "rows": 0})
    out["by_age_group"] = groups
    return out


def wilson(k, n, z=1.959963984540054):
    """95% Wilson score interval for k successes in n trials (coverage counts on small
    samples, where a bootstrap over a handful of cars is too coarse)."""
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def interval_score(rows, alpha=0.2):
    """Mean interval score of the 80% range: its width, plus 2/alpha points for each point the
    truth falls outside. Lower is better; it rewards narrow ranges only if they hold."""
    miss = [max(lo - y, 0.0) + max(y - hi, 0.0) for _, y, lo, _, hi, _ in rows]
    return round(sum(hi - lo + 2 / alpha * m for (_, _, lo, _, hi, _), m in zip(rows, miss)) / len(rows), 3) if rows else None


def _r(ci):
    return [round(ci[0], 3), round(ci[1], 3)] if ci else None


def paired_improvement_ci(incumbent_rows, candidate_rows, seed=0, n=BOOTSTRAP):
    """Average error of the incumbent minus the candidate on the same rows, with a 95%
    bootstrap interval that resamples cars. Positive means the candidate is better."""
    by = {}
    for a, b in zip(incumbent_rows, candidate_rows):
        assert a[0] == b[0] and a[1] == b[1], "rows must be the same cars in the same order"
        c = by.setdefault(a[0], [0, 0.0])
        c[0] += 1
        c[1] += abs(a[1] - a[3]) - abs(b[1] - b[3])
    cars = list(by.values())
    k = sum(c[0] for c in cars)
    return {"improvement": round(sum(c[1] for c in cars) / k, 3), "ci": _r(_ci(cars, 1, seed, n))}


def selection_passes(candidate, incumbent, rule=None):
    """TECH_PLAN rule 9. Each argument is a summary from summarize(); the candidate also
    carries "improvement" from paired_improvement_ci() against this incumbent.

    Returns (passes, reasons): every failed condition is listed, and so is every pass.
    """
    reasons = []
    ok = True
    mae_c, mae_i = candidate["mean_abs_error"], incumbent["mean_abs_error"]
    if mae_c <= (1 - MIN_GAIN) * mae_i + EPS:
        reasons.append(f"Average error {mae_c} is at least 5% below {mae_i}")
    else:
        ok = False
        reasons.append(f"Average error {mae_c} is not at least 5% below {mae_i}")
    imp = candidate.get("improvement") or {}
    ci = imp.get("ci")
    if ci and ci[0] > 0:
        reasons.append(f"The improvement's 95% interval {ci} excludes zero")
    else:
        ok = False
        reasons.append(f"The improvement's 95% interval {ci} does not exclude zero")
    if candidate["mean_width"] <= incumbent["mean_width"] + EPS:
        reasons.append("The range is no wider")
    else:
        ok = False
        reasons.append(f"The range is wider ({candidate['mean_width']} vs {incumbent['mean_width']})")
    if (rule or RULE) == "proposed":
        for label, g, allowed in [("overall", candidate, NEAR_TARGET)] + [
            (f"in age {g['from_years']}+ ({g['cars']} cars)", g, NEAR_TARGET_GROUP) for g in candidate.get("by_age_group", []) if (g.get("cars") or 0) >= LARGE_GROUP
        ]:
            near = abs(g["coverage"] - TARGET) <= allowed + EPS
            ok = ok and near
            reasons.append(f"Coverage {g['coverage']} {label} is {'within' if near else 'not within'} {allowed * 100:.0f} points of {TARGET:.0%}")
        return ok, reasons
    if candidate["coverage"] + EPS >= incumbent["coverage"]:
        reasons.append("Coverage is no lower overall")
    else:
        ok = False
        reasons.append(f"Coverage is lower overall ({candidate['coverage']} vs {incumbent['coverage']})")
    inc_groups = {g["from_years"]: g for g in incumbent.get("by_age_group", [])}
    for g in candidate.get("by_age_group", []):
        i = inc_groups.get(g["from_years"])
        if not i or not g.get("cars") or not i.get("cars"):
            continue
        cars = min(g["cars"], i["cars"])
        drop = i["coverage"] - g["coverage"]
        label = f"age {g['from_years']}+ ({cars} cars)"
        if cars >= LARGE_GROUP:
            if drop > EPS:
                ok = False
                reasons.append(f"Coverage is lower in {label}: {g['coverage']} vs {i['coverage']}")
        elif drop > SMALL_GROUP_DROP + EPS:
            ok = False
            reasons.append(
                f"Coverage drops more than 5 points in {label}: {g['coverage']} vs {i['coverage']} "
                f"(95% interval {g.get('coverage_ci')})"
            )
    return ok, reasons
