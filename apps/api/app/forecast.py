"""Bayesian battery-health forecast: a fleet prior updated by this vehicle's readings.

Health is modelled as a line in pack age, h(t) = start + slope * t. The prior comes
from published fleet data; each eligible reading is a noisy observation of that
line. With no readings the answer is the fleet prior at this pack's age, and every
confirmed reading pulls the estimate toward this vehicle's own history.

Pure Python (2x2 closed form) so the API keeps zero numeric dependencies.
"""

from datetime import date, timedelta
from statistics import median

from .domain import ALLOWANCE

METHOD = "bayes-v1"
PRIOR = {
    "start": 100.0,
    "start_sd": 3.0,
    "slope": -2.3,
    "slope_sd": 1.0,
    "source": "Geotab EV battery health study (2026): 22,700+ EVs across 21 models, "
    "average 2.3% capacity loss per year; about 1.5%/yr for mostly-AC charging and "
    "3.0%/yr for heavy DC fast charging.",
    "url": "https://www.geotab.com/press-release/ev-battery-health-degradation-fast-charging-study/",
}
# Real packs do not degrade on a perfect line, and BMS estimates recalibrate. This
# scatter is added to every reading and to the displayed range, so a few clean
# readings cannot produce false precision. Conflicting evidence widens it further.
MODEL_NOISE = 1.5
CONFLICT_NOISE = 3.0
CONFLICT_WARNINGS = {"Same-day readings disagree materially", "Unexplained change needs review"}
Z = 1.2816  # two-sided 80% interval
HORIZON_MONTHS = 240
THRESHOLDS = (80, 70)


def _age_anchor(vehicle, events, first_reading):
    if vehicle.get("pack") == "replacement":
        swaps = sorted(e["date"] for e in events if e.get("type") == "Pack replacement")
        if swaps:
            return date.fromisoformat(swaps[-1]), "pack replacement date"
        if first_reading:
            return first_reading, "first reading on this pack"
        return None, None
    if vehicle.get("in_service"):
        return date.fromisoformat(vehicle["in_service"]), "in-service date"
    if vehicle.get("year"):
        return date(int(vehicle["year"]), 7, 1), "model year (approximate)"
    return None, None


def _years(d, anchor):
    return max(0.0, (d - anchor).days / 365.25)


def _band(mean, cov, t, noise=0.0):
    var = cov[0][0] + 2 * t * cov[0][1] + t * t * cov[1][1] + noise * noise
    return mean[0] + mean[1] * t, var**0.5


def _clamp(x):
    return max(0.0, min(100.0, x))


def fit(vehicle, readings, assessment, events, today):
    """Posterior over (start, slope) in precision form, or None when pack age is unknown."""
    eligible = set(assessment.get("input_ids") or [])
    by_date = {}
    for r in readings:
        if r["id"] in eligible:
            by_date.setdefault(r["date"], []).append(r)
    first = date.fromisoformat(min(by_date)) if by_date else None
    anchor, basis = _age_anchor(vehicle, events, first)
    if anchor is None:
        return None

    conflicts = [w for w in assessment.get("warnings", []) if w in CONFLICT_WARNINGS]
    noise = CONFLICT_NOISE if conflicts else MODEL_NOISE

    # Prior: this car's own expected line from the health model (age, mileage, pack size;
    # trained on real used EVs) when it applies, otherwise the published fleet prior.
    from . import health_model

    domain = health_model.domain_check(vehicle, _years(today, anchor))
    prior = health_model.car_prior(vehicle, _years(today, anchor)) or dict(PRIOR, kind="fleet")
    learned = prior["kind"] == "health_model"
    bias, dash_sd = health_model.reading_correction()

    # Same-day readings count once, matching the evidence engine's rule. With the health
    # model, dashboard (BMS) readings use the bias and noise learned from real cars.
    obs = []
    for d, rs in sorted(by_date.items()):
        allowance = max(ALLOWANCE.get(r["source"], 4) for r in rs)
        sigma2 = (allowance / 2) ** 2 + noise**2
        dashboard = learned and any(r["source"] == "OEM dashboard" for r in rs)
        if dashboard:
            sigma2 = max(sigma2, dash_sd**2 + (noise**2 - MODEL_NOISE**2))
        values = [r["value"] - bias if learned and r["source"] == "OEM dashboard" else r["value"] for r in rs]
        obs.append((_years(date.fromisoformat(d), anchor), median(values), sigma2, d))

    p0a, p0b = 1 / prior["start_sd"] ** 2, 1 / prior["slope_sd"] ** 2
    l11, l12, l22 = p0a, 0.0, p0b
    e1, e2 = p0a * prior["start"], p0b * prior["slope"]
    for t, y, s2, _ in obs:
        w = 1 / s2
        l11 += w
        l12 += w * t
        l22 += w * t * t
        e1 += w * y
        e2 += w * y * t
    det = l11 * l22 - l12 * l12
    cov = [[l22 / det, -l12 / det], [-l12 / det, l11 / det]]
    mean = (cov[0][0] * e1 + cov[0][1] * e2, cov[1][0] * e1 + cov[1][1] * e2)
    return {
        "anchor": anchor, "basis": basis, "conflicts": conflicts, "noise": noise, "obs": obs,
        "precision": (l11, l12, l22), "info": (e1, e2), "mean": mean, "cov": cov,
        "now": _years(today, anchor), "prior": prior, "domain": domain,
    }


def forecast(vehicle, readings, assessment, events, today):
    f = fit(vehicle, readings, assessment, events, today)
    if f is None:
        return {
            "method": METHOD,
            "status": "unavailable",
            "reason": "Pack age is unknown, so the fleet prior cannot be placed in time",
            "prior": PRIOR,
        }
    basis, conflicts, noise, obs = f["basis"], f["conflicts"], f["noise"], f["obs"]
    mean, cov, now = f["mean"], f["cov"], f["now"]
    est, sd = _band(mean, cov, now, noise)
    # Evidence weight compares trend uncertainty only; the scatter floor never shrinks.
    trend_sd = _band(mean, cov, now)[1]
    prior = f["prior"]
    prior_sd = (prior["start_sd"] ** 2 + (now * prior["slope_sd"]) ** 2) ** 0.5

    def interval(m, s):
        return [round(_clamp(m - Z * s)), round(_clamp(m + Z * s))]

    projections = []
    for months in (12, 24):
        m, s = _band(mean, cov, now + months / 12, noise)
        projections.append({"months": months, "estimate": round(_clamp(m), 1), "interval": interval(m, s)})

    thresholds = []
    for level, hits in crossings(f, THRESHOLDS).items():
        state = (
            "at_or_below" if hits["expected"] == 0
            else "beyond_horizon" if hits["expected"] is None
            else "projected"
        )
        thresholds.append({"percent": level, "state": state, "months": hits})

    end = now + 2
    curve = []
    steps = 24
    for i in range(steps + 1):
        t = end * i / steps
        m, s = _band(mean, cov, t, noise)
        curve.append({"age": round(t, 2), "mean": round(_clamp(m), 1),
                      "low": round(_clamp(m - Z * s), 1), "high": round(_clamp(m + Z * s), 1)})

    slope_sd = cov[1][1] ** 0.5
    return {
        "method": METHOD,
        "status": "updated" if obs else "prior_only",
        "reason": (
            "Readings conflict, so the range is widened until the conflict is reviewed"
            if conflicts
            else f"{'Health model' if prior['kind'] == 'health_model' else 'Fleet prior'} updated with {len(obs)} reading date{'s' if len(obs) != 1 else ''} from this pack"
            if obs
            else "No readings yet: estimated from this car's age, mileage and pack size by the health model trained on real used EVs"
            if prior["kind"] == "health_model"
            else f"No eligible readings yet. {f['domain']['message']}"
            if f["domain"] and not f["domain"]["inside"]
            else "No eligible readings yet: estimate is the fleet average for a pack of this age"
        ),
        "warnings": conflicts,
        "age_years": round(now, 1),
        "age_basis": basis,
        "estimate": round(_clamp(est), 1),
        "interval": interval(est, sd),
        "coverage": 0.8,
        "evidence_weight": round(max(0.0, 1 - (trend_sd / prior_sd) ** 2), 2) if obs else 0.0,
        "readings_used": len(obs),
        "annual_loss": round(-mean[1], 2),
        "annual_loss_interval": [round(-mean[1] - Z * slope_sd, 2), round(-mean[1] + Z * slope_sd, 2)],
        "projections": projections,
        "thresholds": thresholds,
        "now_age": round(now, 2),
        "curve": curve,
        "observations": [{"age": round(t, 2), "value": y, "date": d} for t, y, _, d in obs],
        "prior": {k: v for k, v in prior.items() if k != "estimate_now"},
        "model_estimate": prior.get("estimate_now"),
        "domain": f["domain"],
        "disclaimer": (
            "Statistical estimate from a health model trained on real used EVs (European, no make or model) and this pack's confirmed readings."
            if prior["kind"] == "health_model"
            else "Statistical estimate from a published fleet average and this pack's confirmed readings."
        )
        + " Not an OEM determination, warranty test or failure prediction.",
    }


def crossings(f, levels):
    """First month (from today, up to HORIZON_MONTHS) at which the pessimistic, expected and
    optimistic 80% bounds reach each level; None when not within the horizon."""
    mean, cov, now, noise = f["mean"], f["cov"], f["now"], f["noise"]
    out = {}
    for level in levels:
        hits = {"pessimistic": None, "expected": None, "optimistic": None}
        for month in range(HORIZON_MONTHS + 1):
            m, s = _band(mean, cov, now + month / 12, noise)
            for key, value in (("pessimistic", m - Z * s), ("expected", m), ("optimistic", m + Z * s)):
                if hits[key] is None and value <= level:
                    hits[key] = month
        out[level] = hits
    return out


def life_inputs(f, levels):
    """What domain.remaining_life() needs from a fitted forecast; None without a fit."""
    if f is None:
        return None
    slope_sd = f["cov"][1][1] ** 0.5
    return {
        "annual_loss": -f["mean"][1],
        "annual_loss_interval": [round(-f["mean"][1] - Z * slope_sd, 2), round(-f["mean"][1] + Z * slope_sd, 2)],
        "crossings": crossings(f, [float(x) for x in levels]),
        "readings_used": len(f["obs"]),
        "prior_kind": f["prior"]["kind"],
    }


def backtest(cases, assess, today):
    """Hold out each pack's latest reading date, refit on what was known the day before,
    and check the held-out reading against the 80% predictive range.

    `cases` are (vehicle, readings, events). The predictive range adds the reading's own
    measurement allowance to the trend and scatter, because it is checked against a
    reading, not the unobservable true health.
    """
    rows = []
    for v, readings, events in cases:
        full = assess(readings, v["pack"], today)
        eligible = set(full.get("input_ids") or [])
        dates = sorted({r["date"] for r in readings if r["id"] in eligible})
        if len(dates) < 3:
            continue
        held_on = date.fromisoformat(dates[-1])
        train = assess(readings, v["pack"], held_on - timedelta(days=1))
        f = fit(v, readings, train, events, held_on)
        if f is None or not f["obs"]:
            continue
        held = [r for r in readings if r["id"] in eligible and r["date"] == dates[-1]]
        allowance = max(ALLOWANCE.get(r["source"], 4) for r in held)
        noise = (f["noise"] ** 2 + (allowance / 2) ** 2) ** 0.5
        m, sd = _band(f["mean"], f["cov"], f["now"], noise)
        actual = median(r["value"] for r in held)
        lo, hi = m - Z * sd, m + Z * sd
        rows.append({
            "vehicle": v["id"],
            "stock": v.get("stock"),
            "name": f"{v.get('year')} {v.get('make')} {v.get('model')}",
            "held_out_date": dates[-1],
            "readings_used": len(f["obs"]),
            "predicted": round(m, 1),
            "interval": [round(lo, 1), round(hi, 1)],
            "actual": actual,
            "inside": lo <= actual <= hi,
            "error": round(abs(actual - m), 1),
        })
    n = len(rows)
    return {
        "method": METHOD + "-holdout",
        "packs": n,
        "coverage": round(sum(r["inside"] for r in rows) / n, 2) if n else None,
        "target_coverage": 0.8,
        "mean_abs_error": round(sum(r["error"] for r in rows) / n, 1) if n else None,
        "rows": rows,
        "note": "Each pack's latest reading is hidden, the model is refit on earlier readings only, "
        "and the hidden reading is compared with the 80% range. Run on this dealer's records.",
    }
