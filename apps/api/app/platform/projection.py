"""Clean rows -> the records the app works on (vehicles, readings, capture drafts).

The clean tables are the data contract; the app's aggregate store is what the appraisal
desk and the agent read. Projection is the only bridge, and it keeps the rules:
- a vehicle needs the dealer's starting value (ACV) before the app can appraise it;
- only a diagnostic tool report becomes a confirmed reading;
- a repair-order note candidate becomes a capture draft that a person must confirm;
- nothing dated after the assessment date is projected;
- a recorded pack replacement starts a new pack, so the old pack's readings stop counting.
"""

import re

from sqlalchemy import text

from ..contracts import PackSegment
from ..measurement import first_swaps, pack_on
from ..store import all_records, get, now, put, today
from .apc import KM_PER_MILE

APC_PROVENANCE = "Tekion APC"
CSV_PROVENANCE = "Tekion export"


def miles(km):
    return None if km is None else round(km / KM_PER_MILE)


def _safe(id):
    return re.sub(r"[^A-Za-z0-9:_-]", "-", id)[:90]


def _by_vin(s, dealer, vin):
    for v in all_records(s, "vehicle", dealer):
        if v.get("vin") == vin:
            return v
    return None


def vehicle(s, dealer, row, source, synthetic=False, ro=None):
    """Create or update the app vehicle for a clean vehicles row. Returns 'created',
    'updated' or 'skipped: <reason>'."""
    if row.get("acv") is None:
        return "skipped: no starting value (ACV) yet"
    mi = miles(row.get("odometer_km"))
    v = _by_vin(s, dealer, row["vin"])
    csv = source == "csv_export"
    if v:
        v.update(base=int(row["acv"]), base_source=CSV_PROVENANCE if csv else APC_PROVENANCE, revision=v["revision"] + 1)
        if mi is not None:
            v["miles"] = mi if csv else max(v["miles"], mi)
        if row.get("in_service") and not v.get("in_service"):
            v["in_service"] = row["in_service"]
        put(s, "vehicle", v["id"], v, dealer)
        return "updated"
    if mi is None:
        return "skipped: no odometer yet"
    v = {
        "id": "tk-" + row["vin"].lower(),
        "stock": row.get("stock") or row["vin"][-6:],
        "vin": row["vin"],
        "make": row["make"],
        "model": row["model"],
        "year": row["year"],
        "miles": mi,
        "in_service": row.get("in_service"),
        "pack": "original",
        "scenario": "Imported from Tekion",
        "base": int(row["acv"]),
        "base_source": CSV_PROVENANCE if csv else APC_PROVENANCE,
        "included": "unknown",
        "revision": 1,
        "provenance": CSV_PROVENANCE if csv else APC_PROVENANCE,
    }
    if row.get("trim"):
        v["trim"] = row["trim"]
    if synthetic:
        v["synthetic"] = True
        v["scenario"] = "APC sandbox (synthetic)"
    put(s, "vehicle", v["id"], v, dealer)
    put(s, "visit", v["id"], {"id": v["id"], "vehicle": v["id"], "ro": ro or "Not given", "state": "Inspection open"}, dealer)
    history(s, dealer, row["vin"], synthetic)
    return "created"


def history(s, dealer, vin, synthetic=False):
    """Repair orders often arrive before the car is in inventory. When the app vehicle is
    created, project the clean history it already has: tool reports and note candidates.
    Rows of a bulk export stay out: they include dashboard values, which are not tool reports, and
    they feed the network estimate only, never the offer."""
    c = s.connection()
    visits = {
        r[0]: dict(r._mapping)
        for r in c.execute(text("SELECT ro_id, vin, date, odometer_km, pack_replaced FROM service_visits WHERE dealer_id=:d AND vin=:v"), {"d": dealer, "v": vin})
    }
    swap = first_swaps(visits.values()).get(vin)
    pack(s, dealer, vin, swap)
    rows = c.execute(
        text("SELECT id, vin, date, value, tool, repair_order_id, state, extractor FROM battery_readings WHERE dealer_id=:d AND vin=:v AND state IN ('confirmed', 'candidate') AND source <> 'bulk_export' ORDER BY date"),
        {"d": dealer, "v": vin},
    ).all()
    for r in rows:
        item = dict(zip(("id", "vin", "date", "value", "tool", "repair_order_id", "state", "extractor"), r))
        km = (visits.get(item["repair_order_id"]) or {}).get("odometer_km")
        if item["state"] == "confirmed":
            reading(s, dealer, item, km, synthetic, swap)
        else:
            draft(s, dealer, dict(item, ro_date=item["date"]), item["repair_order_id"], "(note kept with the repair order)", km, synthetic, swap)


def _segment(when, swap):
    """The app's pack name for a reading. No replacement on file: the original pack."""
    return pack_on(when, swap) if swap else "original"


def pack(s, dealer, vin, swap):
    """A repair order says the battery pack was replaced: start the new pack in the app and
    move readings that were filed under the wrong one."""
    v = _by_vin(s, dealer, vin) if swap and swap <= str(today()) else None
    if not v:
        return
    event = f"{v['id']}:pack-replaced"
    if not get(s, "event", event, dealer):
        put(s, "event", event, {"id": event, "vehicle": v["id"], "date": swap, "type": "Pack replacement", "notes": "From a Tekion repair order. Check the replacement's warranty terms."}, dealer)
        for name, start, before in (("original", v.get("in_service"), None), ("replacement", swap, "original")):
            put(s, "pack", f"{v['id']}:{name}", PackSegment(
                id=f"{v['id']}:{name}", vehicle=v["id"], identifier=name, start_date=start, preceding_segment=before,
                replacement_evidence=event if before else None).model_dump(), dealer)
    for r in all_records(s, "reading", dealer):
        if r["vehicle"] == v["id"] and r.get("provenance") == "Tekion APC tool report" and r["pack"] != _segment(r["date"], swap):
            put(s, "reading", r["id"], dict(r, pack=_segment(r["date"], swap)), dealer)
    if v["pack"] != "replacement":
        v.update(pack="replacement", revision=v["revision"] + 1)
        put(s, "vehicle", v["id"], v, dealer)


def reading(s, dealer, r, odometer_km, synthetic=False, swap=None):
    """A diagnostic tool report on a repair order -> a confirmed reading."""
    v = _by_vin(s, dealer, r["vin"])
    if not v:
        return "skipped: vehicle not in inventory yet"
    if r["date"] > str(today()):
        return "skipped: dated after the assessment date"
    rid = "apc-" + _safe(r["id"])
    if get(s, "reading", rid, dealer):
        return "exists"
    mi = miles(odometer_km) if odometer_km is not None else v["miles"]
    record = {
        "id": rid,
        "vehicle": v["id"],
        "pack": _segment(r["date"], swap) if swap else v["pack"],
        "date": r["date"],
        "value": r["value"],
        "raw_value": r["value"],
        "miles": mi,
        "original_odometer": mi,
        "unit": "mi",
        "source": "OEM diagnostic tool",
        "basis": "usable capacity",
        "measurement": "health",
        "method": "BMS capacity estimate",
        "reference_basis": "Original usable capacity",
        "state": "confirmed",
        "origin": "service",
        "actor": "Tekion APC tool report",
        "provenance": "Tekion APC tool report",
        "tool": r.get("tool"),
        "repair_order": r.get("repair_order_id"),
        "created_at": now(),
    }
    if synthetic:
        record["synthetic"] = True
    put(s, "reading", rid, record, dealer)
    put(s, "source", rid, {"id": rid, "vehicle": v["id"], "title": "Diagnostic tool report on a repair order", "provider": r.get("tool") or "OEM diagnostic tool", "provenance": "tekion apc", "retrieved_at": now(), "attachment": None}, dealer)
    v["miles"] = max(v["miles"], mi)
    v["revision"] += 1
    put(s, "vehicle", v["id"], v, dealer)
    return "confirmed"


def draft(s, dealer, candidate, ro, note, odometer_km, synthetic=False, swap=None):
    """A repair-order note candidate -> a capture draft. Not a reading until confirmed."""
    v = _by_vin(s, dealer, candidate["vin"])
    if not v:
        return "skipped: vehicle not in inventory yet"
    when = candidate.get("date") or candidate.get("ro_date")
    if not when or when > str(today()):
        return "skipped: no usable date"
    if swap and _segment(when, swap) != v["pack"]:
        return "skipped: not clearly the battery now in the car"
    did = "ro-" + _safe(candidate["id"])
    if get(s, "draft", did, dealer):
        return "exists"
    d = {
        "id": did,
        "vehicle": v["id"],
        "visit": v["id"],
        "value": candidate["value"],
        "measurement": "health",
        "date": when,
        "odometer": miles(odometer_km) if odometer_km is not None else v["miles"],
        "unit": "mi",
        "source": "OEM diagnostic tool" if candidate.get("tool") else "Manual transcription",
        "basis": "usable capacity",
        "pack": v["pack"],
        "method": "BMS capacity estimate",
        "reference_basis": "Original usable capacity",
        "temperature_c": None,
        "soc_at_measurement": None,
        "notes": f"Extracted from repair order {ro} ({candidate.get('extractor')}). Note: {note[:300]}",
        "attachment": None,
        "state": "draft",
        "origin": "ro_extraction",
        "created_at": now(),
    }
    if synthetic:
        d["synthetic"] = True
    put(s, "draft", did, d, dealer)
    return "draft"


def ro_candidates(s, dealer):
    """Open repair-order candidates for the Tekion data integration page."""
    return sorted(
        (d for d in all_records(s, "draft", dealer) if d.get("origin") == "ro_extraction" and d.get("state") == "draft"),
        key=lambda d: d["created_at"],
        reverse=True,
    )
