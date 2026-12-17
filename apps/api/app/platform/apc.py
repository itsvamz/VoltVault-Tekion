"""The one place that knows Tekion-specific names: endpoint paths, header names, event
types and field names, for both APC (webhooks and paged APIs) and DMS CSV exports.

Tekion's real APC paths and payloads are partner-gated. Until the partner documentation
arrives, the APC names below are the shape our local sandbox (`apps/apc_sandbox/`)
implements, which follows TECH_PLAN "For Tekion's engineers: integration contract".
When the documentation arrives, only this module changes.

Every mapper returns clean rows (TECH_PLAN "Data contracts") built from an allow-list of
fields, so customer names, phones, emails and addresses never reach the clean layer.
"""

import re
from datetime import date, datetime, timezone

from .. import switches
from ..measurement import TOOL_REPORT_METHOD, is_pack_replacement
from . import notes

# --- transport -----------------------------------------------------------------------

TOKEN_PATH = "/oauth/token"
RESOURCE_PATHS = {
    "inventory": "/apc/v1/dealers/{dealer}/inventory",
    "repair_orders": "/apc/v1/dealers/{dealer}/repair-orders",
    "deals": "/apc/v1/dealers/{dealer}/deals",
}
APPRAISAL_PATH = "/apc/v1/dealers/{dealer}/appraisals"
SIGNATURE_HEADER = "X-APC-Signature"  # "sha256=<hex HMAC of '<timestamp>.<body>'>"
TIMESTAMP_HEADER = "X-APC-Timestamp"  # Unix seconds
IDEMPOTENCY_HEADER = "Idempotency-Key"
DISABLED_CODE = "dealer_disabled"  # error code APC returns for a dealer that turned us off

# Event type -> what it carries. Control events switch a dealer on or off.
EVENT_TYPES = {
    "inventory.updated": "inventory",
    "repairOrder.closed": "repair_order",
    "deal.closed": "deal",
    "app.disabled": "control",
    "app.enabled": "control",
}
# Paged resource -> the event type its records are stored under.
RESOURCE_EVENT = {"inventory": "inventory.updated", "repair_orders": "repairOrder.closed", "deals": "deal.closed"}
RECORD_ID = {"inventory": "vehicleId", "repair_orders": "repairOrderId", "deals": "dealId"}


def envelope(event):
    """(event_id, event_type, dealer, occurred_at, data) from a webhook body."""
    return (
        str(event.get("eventId") or ""),
        str(event.get("eventType") or ""),
        str(event.get("dealerId") or ""),
        event.get("occurredAt"),
        event.get("data") or {},
    )


# --- customer data -------------------------------------------------------------------

PII_KEYS = {
    "customer", "customers", "buyer", "cobuyer", "owner", "contact", "name", "fullname",
    "firstname", "lastname", "customername", "buyername", "ownername", "phone", "phonenumber",
    "mobile", "cell", "homephone", "workphone", "email", "emailaddress", "address", "address1",
    "address2", "street", "streetaddress", "city", "zip", "zipcode", "postalcode",
}
PII_PREFIXES = ("customer", "buyer", "cobuyer", "owner")


def _key(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def is_pii_key(name):
    k = _key(name)
    return k in PII_KEYS or k.startswith(PII_PREFIXES)


def strip_pii(value):
    """Drop customer contact fields anywhere in a payload. Used before the raw event is
    stored, so the raw table and its nightly copy hold no contact data either. With
    STRIP_NOTE_NAMES=on the names typed inside notes go too (platform/notes.py)."""
    return _strip(value, notes.names_in(value, is_pii_key) if switches.on("STRIP_NOTE_NAMES") else None)


def _strip(value, names, key=""):
    if isinstance(value, dict):
        return {k: _strip(v, names, _key(k)) for k, v in value.items() if not is_pii_key(k)}
    if isinstance(value, list):
        return [_strip(v, names, key) for v in value]
    if names is not None and isinstance(value, str) and notes.is_note(key):
        return notes.clean(value, names)
    return value


# --- small parsers -------------------------------------------------------------------


class Unmappable(Exception):
    """The record cannot be mapped. The reason goes to the dealer's error list."""


ELECTRIC = {"ELECTRIC", "BEV", "EV", "BATTERY_ELECTRIC"}
KM_PER_MILE = 1.609344


def _number(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(value)))
    except ValueError:
        return None


def _date(value):
    if not value:
        return None
    value = str(value)
    if re.match(r"\d{4}-\d{2}-\d{2}", value):
        return value[:10]
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", value)  # US style MM/DD/YYYY
    if m:
        return str(date(int(m.group(3)), int(m.group(1)), int(m.group(2))))
    return None


def _timestamp(value):
    """Tekion's modified time as an ISO-8601 UTC string, comparable as text."""
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).isoformat()


def _vin(value):
    vin = str(value or "").strip().upper()
    if not vin:
        raise Unmappable("Missing VIN")
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{11,17}", vin):
        raise Unmappable("VIN is not valid")
    return vin


def _km(odometer):
    """APC odometer {value, unit} -> km."""
    if not isinstance(odometer, dict):
        return None
    v = _number(odometer.get("value"))
    if v is None:
        return None
    unit = str(odometer.get("unit") or "").upper()
    if unit in ("MI", "MILES"):
        return round(v * KM_PER_MILE, 1)
    if unit in ("KM", "KILOMETERS"):
        return round(v, 1)
    raise Unmappable("Odometer unit is not given")


def is_ev(record):
    """True or False from the record's fuel type; None when the record does not say."""
    fuel = record.get("fuelType")
    if fuel is None and isinstance(record.get("vehicle"), dict):
        fuel = record["vehicle"].get("fuelType")
    if fuel is None:
        return None
    return str(fuel).upper() in ELECTRIC


def keeps(kind, data):
    """EV-only storage. True: an EV record. False: not an EV, drop it. None: the record
    does not say (it goes to the error list; it is never guessed). A deal is kept when
    either the car sold or the car traded in is an EV."""
    if kind == "deal":
        flags = [is_ev(data), is_ev(data.get("tradeIn") or {})]
        if True in flags:
            return True
        return False if False in flags else None
    return is_ev(data)


# --- APC record mappers ----------------------------------------------------------------


def map_inventory(data):
    vin = _vin(data.get("vin"))
    year = _number(data.get("year"))
    missing = [f for f, v in (("year", year), ("make", data.get("make")), ("model", data.get("model"))) if not v]
    if missing:
        raise Unmappable("Missing " + ", ".join(missing))
    km = _km(data.get("odometer"))
    modified = _timestamp(data.get("modifiedTime"))
    if not modified:
        raise Unmappable("Missing modified time")
    vehicle = {
        "vin": vin,
        "stock": data.get("stockNumber") or vin[-6:],
        "year": int(year),
        "make": str(data["make"]).strip(),
        "model": str(data["model"]).strip(),
        "trim": data.get("trim"),
        "pack_kwh": _number(data.get("batteryCapacityKwh")),
        "chemistry": data.get("batteryChemistry"),
        "in_service": _date(data.get("inServiceDate")),
        "odometer_km": km,
        "acv": _number(data.get("acv")),
        "fuel_type": str(data.get("fuelType") or "").upper() or None,
        "status": data.get("status"),
        "modified_at": modified,
    }
    rows = {"vehicles": [vehicle]}
    if km is not None:
        when = (modified or "")[:10]
        rows["odometer_events"] = [{"id": f"{vin}:{when}:inventory", "vin": vin, "date": when, "km": km, "modified_at": modified}]
    return {"vin": vin, "record_id": str(data.get("vehicleId") or vin), "modified_at": modified, "rows": rows}


HEALTH_TYPES = {"SOH", "STATE_OF_HEALTH", "HEALTH", "CAPACITY_RETENTION"}
CHARGE_TYPES = {"SOC", "STATE_OF_CHARGE", "CHARGE_LEVEL"}


def map_repair_order(data):
    vin = _vin(data.get("vin") or (data.get("vehicle") or {}).get("vin"))
    ro = str(data.get("repairOrderId") or "").strip()
    if not ro:
        raise Unmappable("Missing repair order ID")
    modified = _timestamp(data.get("modifiedTime"))
    if not modified:
        raise Unmappable("Missing modified time")
    closed = _date(data.get("closedDate") or data.get("openedDate"))
    if not closed:
        raise Unmappable("Missing repair order date")
    km = _km(data.get("odometer"))
    readings, rejected = [], []
    for i, rep in enumerate(data.get("diagnosticReports") or []):
        kind = str(rep.get("measurementType") or "").upper()
        value = _number(rep.get("value"))
        unit = str(rep.get("unit") or "").strip()
        if kind in CHARGE_TYPES:
            rejected.append({"index": i, "reason": "Charge level is not battery health"})
            continue
        if kind not in HEALTH_TYPES or value is None or unit != "%" or not 0 < value <= 100:
            rejected.append({"index": i, "reason": "Not a battery health percentage"})
            continue
        readings.append(
            {
                "id": f"{ro}:tool:{i}",
                "vin": vin,
                "date": _date(rep.get("testedAt")) or closed,
                "value": value,
                "unit": "%",
                "kind": "diagnostic_test",
                "measurement": "health",
                "tool": rep.get("tool"),
                "method": TOOL_REPORT_METHOD,
                "confirmed_by": "tool report",
                "repair_order_id": ro,
                "state": "confirmed",
                "modified_at": modified,
            }
        )
    visit = {
        "ro_id": ro,
        "vin": vin,
        "date": closed,
        "op_codes": [str(op.get("opCode")) for op in data.get("operations") or [] if op.get("opCode")],
        "battery_result": readings[0]["value"] if readings else None,
        "odometer_km": km,
        "pack_replaced": int(any(is_pack_replacement(op.get("description")) for op in data.get("operations") or [])),
        "modified_at": modified,
    }
    rows = {"service_visits": [visit], "battery_readings": readings}
    if km is not None:
        rows["odometer_events"] = [{"id": f"{vin}:{closed}:repair_order", "vin": vin, "date": closed, "km": km, "modified_at": modified}]
    return {
        "vin": vin,
        "record_id": ro,
        "modified_at": modified,
        "rows": rows,
        "notes": str(data.get("technicianNotes") or ""),
        "rejected_reports": rejected,
    }


DEAL_TYPES = {"RETAIL": "retail", "WHOLESALE": "wholesale", "TRADE_IN": "trade_in"}


def map_deal(data):
    deal = str(data.get("dealId") or "").strip()
    if not deal:
        raise Unmappable("Missing deal ID")
    modified = _timestamp(data.get("modifiedTime"))
    if not modified:
        raise Unmappable("Missing modified time")
    kind = DEAL_TYPES.get(str(data.get("dealType") or "").upper())
    if not kind:
        raise Unmappable("Deal type is not retail, wholesale or trade-in")
    when = _date(data.get("contractDate"))
    if not when:
        raise Unmappable("Missing contract date")
    vin = _vin(data.get("vin") or (data.get("vehicle") or {}).get("vin"))
    trade = data.get("tradeIn") or {}
    row = {
        "deal_id": deal,
        "vin": vin,
        "date": when,
        "deal_type": kind,
        "trade_vin": _vin(trade["vin"]) if trade.get("vin") else None,
        "trade_acv": _number(trade.get("acv")),
        "trade_allowance": _number(trade.get("allowance")),
        "recon_cost": _number(trade.get("reconCost")),
        "trade_odometer_km": _km(trade.get("odometer")),
        "trade_year": int(_number(trade.get("year"))) if _number(trade.get("year")) else None,
        "trade_make": (str(trade.get("make")).strip() or None) if trade.get("make") else None,
        "trade_model": (str(trade.get("model")).strip() or None) if trade.get("model") else None,
        # A deal is kept when either car is electric, so this says whether the trade-in is.
        "trade_fuel_type": str(trade.get("fuelType") or (trade.get("vehicle") or {}).get("fuelType") or "").upper() or None,
        "disposal_price": _number(data.get("salePrice")) if kind in ("retail", "wholesale") else None,
        "sale_price": _number(data.get("salePrice")),
        "modified_at": modified,
    }
    return {"vin": vin, "record_id": deal, "modified_at": modified, "rows": {"deals": [row]}}


MAPPERS = {"inventory": map_inventory, "repair_order": map_repair_order, "deal": map_deal}


# --- DMS CSV exports (column names matched loosely) ---------------------------------------

CSV_INVENTORY = {
    "vin": ("vin", "vehiclevin", "vinnumber"),
    "stock": ("stock", "stocknumber", "stockno", "stocknum"),
    "year": ("year", "modelyear", "yr"),
    "make": ("make",),
    "model": ("model",),
    "miles": ("odometer", "mileage", "miles", "odometermiles", "odo"),
    "in_service": ("inservicedate", "inservice", "warrantystartdate", "deliverydate", "firstregistration"),
    "base": ("acv", "actualcashvalue", "appraisedvalue", "appraisal", "tradevalue", "bookvalue", "listprice", "price"),
    "ro": ("ro", "ronumber", "repairorder", "repairordernumber"),
}
CSV_DEALS = {
    "sale_price": ("saleprice", "sellingprice", "dealprice", "cashprice", "price"),
    "sale_date": ("saledate", "solddate", "dealdate", "contractdate", "date"),
    "year": ("year", "modelyear", "yr"),
    "make": ("make",),
    "model": ("model",),
    "odometer": ("odometer", "mileage", "miles", "odo"),
    "battery_health": ("batteryhealth", "soh", "batterysoh", "health", "batteryhealthpct"),
    "vin": ("vin", "vehiclevin"),
    "deal_id": ("dealid", "dealnumber", "dealno"),
    # Turn 8: trade-in columns for Model P (ACV is the primary target).
    "deal_type": ("dealtype", "saletype", "type"),
    "trade_vin": ("tradevin", "tradeinvin"),
    "trade_acv": ("tradeacv", "tradeinacv", "acv", "actualcashvalue"),
    "trade_allowance": ("tradeallowance", "allowance"),
    "recon_cost": ("reconcost", "reconditioningcost", "recon"),
    "trade_fuel_type": ("tradefueltype", "tradeinfueltype", "tradefuel"),
    "trade_odometer": ("tradeodometer", "tradeinodometer", "trademileage"),
}


def csv_fields(row, spec):
    by_key = {_key(k): v for k, v in row.items()}
    out = {}
    for field, aliases in spec.items():
        for alias in aliases:
            value = by_key.get(alias)
            if value not in (None, ""):
                out[field] = str(value).strip()
                break
    return out
