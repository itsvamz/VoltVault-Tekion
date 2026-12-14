"""Market calibration: what one point of battery health is worth in this dealer's sales.

The default policy values a health point at 1% of the pack's cost (BNEF $/kWh). That is
a defensible starting point, but it is not what buyers pay. Once a dealer has sold
enough EVs with a recorded battery health, this fits

    sale price ~ vehicle age + mileage + battery health (+ one offset per make/model)

by ordinary least squares and reads off the battery-health coefficient, with an 80%
interval. Pricing switches to that market value only when the fit is trustworthy:
at least MIN_SALES sales and an interval that excludes zero. A model gets its own offset
only with MIN_PER_MODEL sales of that model; below that it uses the pooled fit
(TECH_PLAN, Model P data volume). Otherwise the policy
rate stays, and the page says why.

Pure Python (normal equations, Gaussian elimination); no numeric dependencies.
"""

import math
from datetime import date

METHOD = "market-calibration-v1"
MIN_SALES = 300
MIN_PER_MODEL = 50
Z80 = 1.2816


def _solve(a, b):
    """Solve a x = b for a small dense system; None if singular."""
    n = len(a)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-9:
            return None
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def _inverse_diag(a, index):
    """One diagonal element of a^-1, via solving a x = e_index."""
    e = [1.0 if i == index else 0.0 for i in range(len(a))]
    x = _solve(a, e)
    return x[index] if x else None


def clean(rows):
    """Keep sales with a price, model year, mileage and battery health; report the rest."""
    kept, skipped = [], 0
    for r in rows:
        try:
            price = float(r["sale_price"])
            health = float(r["battery_health"])
            miles = float(r["odometer"])
            year = int(r["year"])
            sold = date.fromisoformat(str(r["sale_date"])[:10])
        except (KeyError, TypeError, ValueError):
            skipped += 1
            continue
        if not (1000 <= price <= 300000 and 40 <= health <= 105 and 0 <= miles <= 400000):
            skipped += 1
            continue
        age = max(0.0, (sold - date(year, 7, 1)).days / 365.25)
        model = f"{r.get('make', '').strip()} {r.get('model', '').strip()}".strip() or "Unknown"
        kept.append({"price": price, "health": health, "miles": miles, "age": age, "model": model})
    return kept, skipped


def calibrate(rows):
    sales, skipped = clean(rows)
    n = len(sales)
    base = {"method": METHOD, "sales": n, "skipped": skipped, "min_sales": MIN_SALES, "min_per_model": MIN_PER_MODEL}
    if n < MIN_SALES:
        return dict(base, status="insufficient", reason=f"{n} of {MIN_SALES} measured sales needed")

    counts = {}
    for s in sales:
        counts[s["model"]] = counts.get(s["model"], 0) + 1
    models = sorted(m for m, c in counts.items() if c >= MIN_PER_MODEL)
    offsets = models[1:]  # first model is the baseline

    def features(s):
        return [1.0, s["age"], s["miles"] / 10000, s["health"]] + [1.0 if s["model"] == m else 0.0 for m in offsets]

    xs = [features(s) for s in sales]
    ys = [s["price"] for s in sales]
    k = len(xs[0])
    if n <= k + 5:
        return dict(base, status="insufficient", reason="Too few sales for the number of models")
    xtx = [[sum(x[i] * x[j] for x in xs) for j in range(k)] for i in range(k)]
    xty = [sum(x[i] * y for x, y in zip(xs, ys)) for i in range(k)]
    beta = _solve(xtx, xty)
    if beta is None:
        return dict(base, status="insufficient", reason="Sales do not vary enough to separate battery health from age and mileage")

    resid = [y - sum(b * xi for b, xi in zip(beta, x)) for x, y in zip(xs, ys)]
    sigma2 = sum(e * e for e in resid) / (n - k)
    var_h = _inverse_diag(xtx, 3)
    se = math.sqrt(max(var_h * sigma2, 0.0)) if var_h else float("inf")
    per_point = beta[3]
    lo, hi = per_point - Z80 * se, per_point + Z80 * se
    my = sum(ys) / n
    r2 = 1 - sum(e * e for e in resid) / sum((y - my) ** 2 for y in ys)

    result = dict(
        base,
        per_point=round(per_point),
        interval=[round(lo), round(hi)],
        r2=round(r2, 2),
        models=models,
        coefficients={"per_year": round(beta[1]), "per_10k_miles": round(beta[2])},
        health_range=[min(s["health"] for s in sales), max(s["health"] for s in sales)],
    )
    if lo <= 0:
        return dict(result, status="inconclusive", reason="The 80% interval includes zero, so battery health has no clear price effect in these sales yet")
    return dict(result, status="calibrated", reason=f"Fitted on {n} of this dealer's EV sales")
