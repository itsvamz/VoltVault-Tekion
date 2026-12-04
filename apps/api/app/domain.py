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
    # One point of capacity is worth 1% of pack cost (BNEF 2025 average: $108/kWh).
    "pack_cost_per_kwh": 108,
    "cap": 1500,
    "reserve": 0,
    "label": "Illustrative dealer assumptions; not market calibrated",
}
LIFE_METHOD = "remaining-life-v1"
# Serviceability references, not manufacturer definitions or failure points.
LIFE_REFERENCES = [(80, "Retail confidence"), (70, "Warranty floor reference")]
LIFE_HORIZON_MONTHS = 240
# Below this observed loss, a crossing time is not reported as a projection.
LIFE_STABLE_SLOPE = -0.15
LIFE_DISCLAIMER = (
    "Projection continues the observed capacity trend. It is an illustrative estimate, not a "
    "failure prediction, remaining-life guarantee or manufacturer determination. Thresholds are "
    "serviceability references, not warranty eligibility tests."
)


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
    if len(points) >= 3 and span >= 183 and not warnings:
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


def remaining_life(assessment, reference_health=None):
    """Months until each serviceability reference is crossed, from the observed slope.

    Uses only the current-pack interval and the gated trend already computed by
    assess(). No slope, no projection: one number is not a degradation rate.
    """
    thresholds = []
    if reference_health is not None:
        thresholds.append((float(reference_health), "Dealer pricing reference"))
    for value, label in LIFE_REFERENCES:
        if all(abs(float(value) - v) > 0.01 for v, _ in thresholds):
            thresholds.append((float(value), label))
    out = {
        "method": LIFE_METHOD,
        "status": "insufficient_evidence",
        "reason": "Current-pack health estimate unavailable",
        "annual_loss_pp": None,
        "annual_miles": assessment.get("annual_miles"),
        "horizon_months": LIFE_HORIZON_MONTHS,
        "thresholds": [
            {
                "percent": value,
                "label": label,
                "state": "not_projectable",
                "months_range": None,
                "miles_range": None,
                "beyond_horizon": False,
            }
            for value, label in thresholds
        ],
        "disclaimer": LIFE_DISCLAIMER,
    }
    if not assessment.get("interval"):
        return out
    slope = assessment.get("slope")
    if slope is None:
        return dict(
            out,
            reason=(
                "A remaining-life projection needs at least three comparable reading dates "
                "spanning six months without conflicts"
            ),
        )
    out["annual_loss_pp"] = round(-slope, 2)
    if slope >= LIFE_STABLE_SLOPE:
        return dict(
            out,
            status="stable",
            reason="No measurable capacity loss at the observed rate; no crossing projected",
            thresholds=[dict(t, state="no_measurable_loss") for t in out["thresholds"]],
        )
    loss = -slope
    lo, hi = assessment["interval"]
    annual_miles = out["annual_miles"]
    for row, (value, _) in zip(out["thresholds"], thresholds):
        # The optimistic health bound gives the longest life, the pessimistic one the shortest.
        months = [max(0, round((hi - value) / loss * 12)), max(0, round((lo - value) / loss * 12))]
        months.sort()
        row["months_range"] = months
        row["state"] = "at_or_below" if months[1] == 0 else "projected"
        row["beyond_horizon"] = months[0] > LIFE_HORIZON_MONTHS
        if annual_miles:
            row["miles_range"] = [round(annual_miles * m / 12 / 500) * 500 for m in months]
    return dict(
        out,
        status="projected",
        reason=f"Continues the observed {abs(slope):.1f} percentage-point-per-year loss",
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
        points = [x - pricing["typical_at_horizon"] for x in pricing["health_at_horizon"]]
        rate = pricing["per_point"]
    else:
        points = [x - policy["reference_health"] for x in assessment["interval"]]
        rate = policy["dollars_per_point"]
    adj = (
        [0, 0]
        if included == "yes"
        else [round(max(-policy["cap"], min(policy["cap"], x * rate))) for x in points]
    )
    reserve = (
        0 if included == "yes" else policy["reserve"] if assessment["quality"] == "limited" else 0
    )
    return {
        "interval": [max(0, round(base + x - reserve)) for x in adj],
        "adjustment": adj,
        "reserve": reserve,
        "pricing": pricing if included != "yes" else None,
        "reason": "Battery already included; no additional adjustment or reserve"
        if included == "yes"
        else "Battery price calibrated on this dealer's EV sales; cap and reserve from dealer policy"
        if pricing and pricing.get("rate") == "market"
        else policy["label"],
    }
