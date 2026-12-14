"""Tekion connector: bring dealer data in from Tekion, send battery appraisals back.

Tekion's Automotive Partner Cloud (APC) is partner-only: endpoints, schemas and
credentials are issued after approval and are confidential. So this adapter never
guesses an endpoint. It works in two modes:

* exports (works today): import a dealer's inventory and closed EV deals from CSV
  reports exported out of the DMS. Column names are matched loosely ("Stock #",
  "Stock Number", "stock" all work). Appraisals are written to an outbox as a
  versioned JSON payload ready to attach to the deal.
* apc (after partner approval): set the TEKION_APC_* environment variables with the
  base URL, OAuth client credentials, dealer ID and the token and appraisal paths
  from the partner documentation. Appraisals are then POSTed to APC as well.
"""

import os
import re
from datetime import date

import httpx

ENV = (
    "TEKION_APC_BASE_URL",
    "TEKION_APC_CLIENT_ID",
    "TEKION_APC_CLIENT_SECRET",
    "TEKION_APC_DEALER_ID",
    "TEKION_APC_TOKEN_PATH",
    "TEKION_APC_APPRAISAL_PATH",
)
SCHEMA = "voltvault.battery-appraisal.v1"

INVENTORY = {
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
DEALS = {
    "sale_price": ("saleprice", "sellingprice", "dealprice", "cashprice", "price"),
    "sale_date": ("saledate", "solddate", "dealdate", "contractdate", "date"),
    "year": ("year", "modelyear", "yr"),
    "make": ("make",),
    "model": ("model",),
    "odometer": ("odometer", "mileage", "miles", "odo"),
    "battery_health": ("batteryhealth", "soh", "batterysoh", "health", "batteryhealthpct"),
    "vin": ("vin", "vehiclevin"),
}


def _key(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _map(row, spec):
    by_key = {_key(k): v for k, v in row.items()}
    out = {}
    for field, aliases in spec.items():
        for alias in aliases:
            value = by_key.get(alias)
            if value not in (None, ""):
                out[field] = str(value).strip()
                break
    return out


def _number(value):
    try:
        return float(re.sub(r"[^0-9.\-]", "", value))
    except (TypeError, ValueError):
        return None


def _date(value):
    if not value:
        return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
    if m:
        return value[:10]
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", value)  # US style MM/DD/YYYY
    if m:
        return str(date(int(m.group(3)), int(m.group(1)), int(m.group(2))))
    return None


def inventory_rows(rows):
    """Normalise an inventory export; returns (vehicles, problems)."""
    vehicles, problems = [], []
    for i, row in enumerate(rows, start=2):
        r = _map(row, INVENTORY)
        vin = (r.get("vin") or "").upper()
        year, miles, base = _number(r.get("year")), _number(r.get("miles")), _number(r.get("base"))
        missing = [f for f, v in (("VIN", vin), ("year", year), ("make", r.get("make")), ("model", r.get("model")), ("odometer", miles), ("ACV or price", base)) if not v and v != 0]
        if missing:
            problems.append({"row": i, "reason": "Missing " + ", ".join(missing)})
            continue
        if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{11,17}", vin):
            problems.append({"row": i, "reason": "VIN is not valid"})
            continue
        vehicles.append(
            {
                "vin": vin,
                "stock": r.get("stock") or vin[-6:],
                "year": int(year),
                "make": r["make"],
                "model": r["model"],
                "miles": int(miles),
                "in_service": _date(r.get("in_service")),
                "base": int(base),
                "ro": r.get("ro"),
            }
        )
    return vehicles, problems


def deal_rows(rows):
    """Normalise a closed-deals export into calibration.calibrate() input."""
    out = []
    for row in rows:
        r = _map(row, DEALS)
        out.append(
            {
                "sale_price": _number(r.get("sale_price")),
                "sale_date": _date(r.get("sale_date")),
                "year": _number(r.get("year")) and int(_number(r.get("year"))),
                "make": r.get("make", ""),
                "model": r.get("model", ""),
                "odometer": _number(r.get("odometer")),
                "battery_health": _number(r.get("battery_health")),
            }
        )
    return out


def apc_configured():
    return all(os.getenv(k) for k in ENV)


def status():
    live = apc_configured()
    return {
        "mode": "apc" if live else "exports",
        "apc": {
            "configured": live,
            "missing": [k for k in ENV if not os.getenv(k)],
            "note": "Partner-only. Endpoints and credentials come from Tekion after APC approval.",
        },
    }


def appraisal_payload(v, detail, dealer, created_at, models=None):
    """The v1 payload. `models` (versions of H, L, P and the reading correction) is an
    optional, additive field: v1 consumers that ignore it keep working."""
    rec = detail["recommendation"]
    h = detail["assessment"]
    pricing = rec.get("pricing") or {}
    payload = {
        "schema": SCHEMA,
        "source": "VoltVault",
        "dealer": dealer,
        "created_at": created_at,
        "vehicle": {"vin": v["vin"], "stock": v["stock"], "year": v["year"], "make": v["make"], "model": v["model"], "odometer": v["miles"]},
        "battery": {
            "health_range": h.get("interval"),
            "evidence_quality": h.get("quality"),
            "forecast_health_3y": pricing.get("health_at_horizon"),
            "typical_health_3y": pricing.get("typical_at_horizon"),
        },
        "appraisal": {
            "starting_value": v["base"],
            "battery_adjustment": rec.get("adjustment"),
            "suggested_range": rec.get("interval"),
            "value_per_point": pricing.get("per_point"),
            "rate": pricing.get("rate"),
            "policy_version": detail["policy"]["version"],
        },
    }
    if models:
        payload["models"] = dict(models)
    return payload


def push(payload, client=None):
    """POST to APC when configured; otherwise report that the outbox holds it."""
    if not apc_configured():
        return {"delivered": False, "channel": "outbox", "reason": "APC not configured"}
    base = os.environ["TEKION_APC_BASE_URL"].rstrip("/")
    own = client is None
    client = client or httpx.Client(timeout=10)
    try:
        token = client.post(
            base + os.environ["TEKION_APC_TOKEN_PATH"],
            data={
                "grant_type": "client_credentials",
                "client_id": os.environ["TEKION_APC_CLIENT_ID"],
                "client_secret": os.environ["TEKION_APC_CLIENT_SECRET"],
            },
        )
        token.raise_for_status()
        r = client.post(
            base + os.environ["TEKION_APC_APPRAISAL_PATH"],
            json=payload,
            headers={
                "Authorization": "Bearer " + token.json()["access_token"],
                "dealerId": os.environ["TEKION_APC_DEALER_ID"],
            },
        )
        r.raise_for_status()
        return {"delivered": True, "channel": "apc", "status": r.status_code}
    except (httpx.HTTPError, KeyError, ValueError) as e:
        return {"delivered": False, "channel": "outbox", "reason": f"APC request failed: {type(e).__name__}"}
    finally:
        if own:
            client.close()
