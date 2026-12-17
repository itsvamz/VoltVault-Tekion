"""Deterministic illustrative engine v1. No calibrated statistical coverage."""

from datetime import date
from statistics import median
import math

METHOD = "interval-v1"
ALLOWANCE = {
    "OEM diagnostic tool": 2,
    "Independent test": 1.5,
    "OEM dashboard": 3,
    "Manual transcription": 4,
}
POLICY = {
    "version": "demo-v2",
    "reference_health": 90,
    # Fallback rate when a pack's size or age is unknown.
    "dollars_per_point": 125,
    # One point of capacity is worth 1% of pack replacement cost. Default: BNEF 2025 average
    # pack price, $108/kWh, which is a lower bound on retail replacement cost.
    "pack_cost_per_kwh": 108,
    # Optional per-model replacement cost per kWh, keyed "Make Model". Empty by default.
    "pack_cost_overrides": {},
    "cap": 1500,
    "reserve": 0,
    "label": "Illustrative dealer assumptions; not market calibrated",
}
LIFE_METHOD = "remaining-life-v2"
# Serviceability references, not manufacturer definitions or failure points.
LIFE_REFERENCES = [(80, "Retail confidence"), (70, "Warranty floor reference")]
LIFE_HORIZON_MONTHS = 240
# Below this forecast loss, a crossing time is not reported as a projection.
LIFE_STABLE_SLOPE = -0.15
# TECH_PLAN Model L note: readings carry about 2.6 points of noise, so a car's own slope
# means something only once its readings span about 2 years. Shorter spans are noise.
TREND_MIN_SPAN_DAYS = 730
TREND_MIN_DATES = 2
LIFE_DISCLAIMER = (
    "Projection from the Bayesian forecast, which weighs this pack's confirmed readings against "
    "the expected ageing of a car of its age and mileage. Tested on only 9 cars with real repeat tests. "
    "It is an illustrative estimate, not a failure prediction, remaining-life guarantee or "
    "manufacturer determination. Thresholds are serviceability references, not warranty "
    "eligibility tests."
)
TREND_GATE_REASON = "An observed trend needs readings spanning at least 2 years with no conflicts"


def assess(readings, pack, today):
    def valid_date(r):
        try:
            return date(2000, 1, 1) <= date.fromisoformat(r.get("date", "")) <= today
        except (TypeError, ValueError):
            return False

    usable = [
        r
        for r in readings
        if r["pack"] == pack
        and r["state"] == "confirmed"
        and r["measurement"] == "health"
        and r["basis"] == "usable capacity"
    ]
    invalid = [
        r
        for r in usable
        if isinstance(r.get("value"), bool)
        or not isinstance(r.get("value"), (int, float))
        or not math.isfinite(r["value"])
        or not 0 <= r["value"] <= 100
    ]
    invalid_dates = [r for r in usable if not valid_date(r)]
    usable = [
        r
        for r in usable
        if r not in invalid
        and r not in invalid_dates
        and r.get("method", "BMS capacity estimate") != "unknown"
        and r.get("reference_basis", "Original usable capacity") != "unknown"
    ]
    usable.sort(key=lambda r: (r["date"], r.get("created_at", ""), r["id"]))
    method = usable[-1].get("method", "BMS capacity estimate") if usable else None
    reference = usable[-1].get("reference_basis", "Original usable capacity") if usable else None
    incompatible = [
        r
        for r in usable
        if r.get("method", "BMS capacity estimate") != method
        or r.get("reference_basis", "Original usable capacity") != reference
    ]
    usable = [r for r in usable if r not in incompatible]
    exclusions = (
        [{"id": r["id"], "reason": "Invalid physical percentage"} for r in invalid]
        + [{"id": r["id"], "reason": "Invalid or future reading date"} for r in invalid_dates]
        + [{"id": r["id"], "reason": "Incompatible measurement method"} for r in incompatible]
    )

    # Same-day observations do not increase independent evidence count.
    grouped = {}
    for r in usable:
        grouped.setdefault(r["date"], []).append(r)
    points = [
        dict(
            max(rs, key=lambda r: ALLOWANCE.get(r["source"], 4)),
            value=median(r["value"] for r in rs),
        )
        for rs in grouped.values()
    ]
    warnings = []
    if any(
        max(r["value"] for r in rs) - min(r["value"] for r in rs) > 5 for rs in grouped.values()
    ):
        warnings.append("Same-day readings disagree materially")
    for a, b in zip(points, points[1:]):
        if b["value"] - a["value"] > 4 or abs(b["value"] - a["value"]) > 10:
            warnings.append("Unexplained change needs review")
    mileage = sorted(
        (
            (date.fromisoformat(r["date"]), float(r["miles"]))
            for r in usable
            if isinstance(r.get("miles"), (int, float))
            and not isinstance(r.get("miles"), bool)
            and math.isfinite(r["miles"])
        ),
        key=lambda x: x[0],
    )
    annual_miles = None
    if len(mileage) >= 2:
        days = (mileage[-1][0] - mileage[0][0]).days
        gained = mileage[-1][1] - mileage[0][1]
        if days >= 120 and gained > 0:
            annual_miles = round(gained / (days / 365.25))
    base = {
        "version": METHOD,
        "count": len(points),
        "input_ids": [r["id"] for r in usable],
        "pack": pack,
        "interval": None,
        "quality": "limited",
        "warnings": warnings,
        "slope": None,
        "annual_miles": annual_miles,
        "scenarios": [],
        "as_of": str(today),
        "method": method,
        "reference_basis": reference,
        "exclusions": exclusions,
        "last": usable[-1] if usable else None,
    }
    if not points:
        return dict(base, reason="Insufficient vehicle evidence", action="Capture reading")
    latest = points[-1]
    age = (today - date.fromisoformat(latest["date"])).days
    allowance = ALLOWANCE.get(latest["source"], 4) + min(8, max(0, age) / 365 * 2)
    if age > 365:
        warnings.append("Evidence is stale; obtain a current reading")
    if warnings:
        allowance += 4
    center = latest["value"]
    lo = max(0, math.floor(center - allowance))
    hi = min(100, math.ceil(center + allowance))
    span = (date.fromisoformat(points[-1]["date"]) - date.fromisoformat(points[0]["date"])).days
    quality = (
        "limited"
        if warnings or len(points) < 2
        else "strong"
        if len(points) >= 4
        and span >= 365
        and age <= 180
        and all(ALLOWANCE.get(r["source"], 4) <= 2 for r in points)
        else "moderate"
    )
    if len(points) >= TREND_MIN_DATES and span >= TREND_MIN_SPAN_DAYS and not warnings:
        slopes = [
            (b["value"] - a["value"])
            / ((date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days / 365.25)
            for i, a in enumerate(points)
            for b in points[i + 1 :]
            if (date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days >= 60
        ]
        if slopes:
            base["slope"] = round(median(slopes), 2)
            base["scenarios"] = [
                {
                    "months": m,
                    "interval": [
                        max(0, min(100, math.floor(lo + base["slope"] * m / 12 - m / 12))),
                        max(0, min(100, math.ceil(hi + base["slope"] * m / 12 + m / 12))),
                    ],
                }
                for m in [12, 24]
            ]
    return dict(
        base,
        interval=[lo, hi],
        quality=quality,
        reason=f"Based on {len(points)} independent reading dates over {span} days",
        action="Obtain more evidence" if quality == "limited" else "Open appraisal",
        age_days=age,
    )


def remaining_life(assessment, reference_health=None, forecast=None):
    """Months until each serviceability reference is crossed.

    The life numbers come from the Bayesian forecast's crossing times (`forecast`, from
    forecast.life_inputs()), which weigh this pack's readings against the prior. The
    pack's own observed slope is reported only as an "observed trend" line, and only when
    its readings span at least 2 years without conflicts (TECH_PLAN, Model L note).
    """
    thresholds = []
    if reference_health is not None:
        thresholds.append((float(reference_health), "Dealer pricing reference"))
    for value, label in LIFE_REFERENCES:
        if all(abs(float(value) - v) > 0.01 for v, _ in thresholds):
            thresholds.append((float(value), label))
    slope = assessment.get("slope")
    out = {
        "method": LIFE_METHOD,
        "basis": "bayesian_forecast",
        "status": "insufficient_evidence",
        "reason": "Current-pack health estimate unavailable",
        "annual_loss_pp": None,
        "annual_loss_interval": None,
        "annual_miles": assessment.get("annual_miles"),
        "horizon_months": LIFE_HORIZON_MONTHS,
        "observed_trend": {"annual_loss_pp": round(-slope, 2), "reason": None}
        if slope is not None
        else {"annual_loss_pp": None, "reason": TREND_GATE_REASON},
        "thresholds": [
            {
                "percent": value,
                "label": label,
                "state": "not_projectable",
                "months_range": None,
                "miles_range": None,
                "beyond_horizon": False,
                "open_ended": False,
            }
            for value, label in thresholds
        ],
        "disclaimer": LIFE_DISCLAIMER,
    }
    if not assessment.get("interval"):
        return out
    if not forecast:
        return dict(out, reason="Pack age is unknown, so no forecast can be placed in time")
    loss = forecast["annual_loss"]
    out["annual_loss_pp"] = round(loss, 2)
    out["annual_loss_interval"] = forecast.get("annual_loss_interval")
    if -loss >= LIFE_STABLE_SLOPE:
        return dict(
            out,
            status="stable",
            reason="No measurable capacity loss in the forecast; no crossing projected",
            thresholds=[dict(t, state="no_measurable_loss") for t in out["thresholds"]],
        )
    annual_miles = out["annual_miles"]
    for row, (value, _) in zip(out["thresholds"], thresholds):
        hit = forecast["crossings"][value]
        early, late = hit["pessimistic"], hit["optimistic"]
        if early is None:
            row.update(state="projected", beyond_horizon=True, months_range=[LIFE_HORIZON_MONTHS, LIFE_HORIZON_MONTHS])
            continue
        months = [early, late if late is not None else LIFE_HORIZON_MONTHS]
        row["months_range"] = months
        row["open_ended"] = late is None
        row["state"] = "at_or_below" if months[1] == 0 else "projected"
        if annual_miles:
            row["miles_range"] = [round(annual_miles * m / 12 / 500) * 500 for m in months]
    used = forecast.get("readings_used", 0)
    expected = "the health model's expectation for this car" if forecast.get("prior_kind") == "health_model" else "the fleet average"
    return dict(
        out,
        status="projected",
        reason=(
            f"Forecast loss of {loss:.1f} percentage points a year: {expected}, "
            f"updated by {used} reading date{'s' if used != 1 else ''} from this pack"
        ),
    )


def appraisal(assessment, base, included, policy=None, pricing=None):
    """Suggested offer. With `pricing` (see pricing.py) the battery adjustment compares this
    pack's forecast health over the next owner's horizon with a typical pack of the same
    vehicle age, priced by pack size. Without it, the flat policy rate applies to today's
    evidence range."""
    policy = policy or POLICY
    if included == "unknown":
        return {
            "interval": None,
            "adjustment": None,
            "reserve": 0,
            "reason": "Resolve whether starting value includes battery health",
        }
    if not assessment["interval"]:
        return {
            "interval": None,
            "adjustment": None,
            "reserve": 0,
            "reason": "Obtain more evidence",
        }
    if pricing:
        risk = pricing.get("replacement")
        floor = risk["below"] if risk else 0
        extra = risk["amount"] if risk else 0
        points = [max(x, floor) - max(pricing["typical_at_horizon"], floor) for x in pricing["health_at_horizon"]]
        rate = pricing["per_point"]
    else:
        points = [x - policy["reference_health"] for x in assessment["interval"]]
        rate, extra = policy["dollars_per_point"], 0
    adj = (
        [0, 0]
        if included == "yes"
        else [round(max(-policy["cap"], min(policy["cap"], x * rate + extra))) for x in points]
    )
    uncapped = [round(x * rate + extra) for x in points]
    reserve = (
        0 if included == "yes" else policy["reserve"] if assessment["quality"] == "limited" else 0
    )
    return {
        "interval": [max(0, round(base + x - reserve)) for x in adj],
        "adjustment": adj,
        # What the battery would move the offer by if the dealer had set no cap.
        "uncapped": uncapped if included != "yes" and uncapped != adj else None,
        "reserve": reserve,
        "pricing": pricing if included != "yes" else None,
        "reason": "Battery already included; no additional adjustment or reserve"
        if included == "yes"
        else "Battery price calibrated on this dealer's EV sales; cap and reserve from dealer policy"
        if pricing and pricing.get("rate") == "market"
        else policy["label"],
    }
