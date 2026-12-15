"""Shadow mode (TECH_PLAN "Rollout", step 2): compute appraisals, post nothing, and compare
with the dealer's own appraisal and, later, the price the car actually sold for.

For each EV in the dealer's clean `vehicles` table that the app can appraise:
- ours: the suggested offer range from the appraisal desk's rule (starting value plus
  the battery adjustment), and its midpoint;
- the dealer's: the trade-in ACV on the deal that brought the car in, else the
  inventory ACV;
- the outcome: the latest retail or wholesale deal for that VIN, when there is one.

The report gives the gaps only when both sides exist; otherwise "Not yet evaluated".
On sandbox data every row is synthetic and the report says so.
"""

import json

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..store import all_records, engine, now
from .schema import scoped


def _deals(c, dealer):
    rows = c.execute(
        text("SELECT deal_id, vin, date, deal_type, trade_vin, trade_acv, disposal_price, synthetic FROM deals WHERE dealer_id=:d ORDER BY date"),
        {"d": dealer},
    )
    return [dict(zip(("deal_id", "vin", "date", "deal_type", "trade_vin", "trade_acv", "disposal_price", "synthetic"), r)) for r in rows]


def refresh(dealer):
    from .. import main

    with scoped(dealer, write=False) as c:
        vehicles = [dict(zip(("vin", "acv", "synthetic"), r)) for r in c.execute(text("SELECT vin, acv, synthetic FROM vehicles WHERE dealer_id=:d"), {"d": dealer})]
        deals = _deals(c, dealer)
    a = {"dealer": dealer, "role": "manager"}
    rows = []
    with Session(engine) as s:
        app = {v["vin"]: v for v in all_records(s, "vehicle", dealer)}
        for cv in vehicles:
            v = app.get(cv["vin"])
            if not v:
                continue
            d = main.detail(s, v, a)
            rec = d["recommendation"]
            interval = rec.get("interval")
            trade = [x for x in deals if x["trade_vin"] == cv["vin"] and x["trade_acv"] is not None]
            sold = [x for x in deals if x["vin"] == cv["vin"] and x["deal_type"] in ("retail", "wholesale") and x["disposal_price"] is not None]
            rows.append(
                {
                    "vin": cv["vin"],
                    "stock": v["stock"],
                    "vehicle": f"{v['year']} {v['make']} {v['model']}",
                    "health_range": d["assessment"].get("interval"),
                    "our_range": interval,
                    "our_mid": round(sum(interval) / 2) if interval else None,
                    "battery_adjustment": rec.get("adjustment"),
                    "no_offer_reason": None if interval else (rec.get("reason") or "Needs a confirmed battery reading"),
                    "dealer_appraisal": trade[-1]["trade_acv"] if trade else cv["acv"],
                    "dealer_appraisal_source": "trade-in ACV" if trade else "inventory ACV",
                    "sale": {"price": sold[-1]["disposal_price"], "type": sold[-1]["deal_type"], "date": sold[-1]["date"]} if sold else None,
                    "synthetic": bool(cv["synthetic"]),
                    "versions": main.registry.versions(),
                    "computed_at": now(),
                }
            )
    with scoped(dealer) as c:
        for r in rows:
            values = {"d": dealer, "v": r["vin"], "t": r["computed_at"], "p": json.dumps(r)}
            if c.execute(text("SELECT 1 FROM shadow_comparisons WHERE dealer_id=:d AND vin=:v"), values).first():
                c.execute(text("UPDATE shadow_comparisons SET computed_at=:t, payload=:p WHERE dealer_id=:d AND vin=:v"), values)
            else:
                c.execute(text("INSERT INTO shadow_comparisons (dealer_id, vin, computed_at, payload) VALUES (:d, :v, :t, :p)"), values)
    return len(rows)


def report(dealer):
    with scoped(dealer, write=False) as c:
        rows = [json.loads(r[0]) for r in c.execute(text("SELECT payload FROM shadow_comparisons WHERE dealer_id=:d ORDER BY vin"), {"d": dealer})]
    both = [r for r in rows if r["our_mid"] is not None and r["sale"]]
    dealer_both = [r for r in rows if r["dealer_appraisal"] is not None and r["sale"]]

    def mean(xs):
        return round(sum(xs) / len(xs)) if xs else None

    summary = {
        "vehicles": len(rows),
        "with_offer": sum(r["our_mid"] is not None for r in rows),
        "with_sale": sum(bool(r["sale"]) for r in rows),
        "mean_sale_minus_ours": mean([r["sale"]["price"] - r["our_mid"] for r in both]),
        "mean_sale_minus_dealer": mean([r["sale"]["price"] - r["dealer_appraisal"] for r in dealer_both]),
        "compared": len(both),
    }
    synthetic = any(r["synthetic"] for r in rows)
    return {
        "dealer": dealer,
        "generated_at": now(),
        "synthetic": synthetic,
        "label": "Synthetic sandbox data. Not model performance." if synthetic else None,
        "summary": summary,
        "evaluated": summary["compared"] > 0,
        "rows": rows,
    }
