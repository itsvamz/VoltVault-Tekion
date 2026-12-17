"""Tekion connector: bring dealer data in from Tekion, send battery appraisals back.

Tekion's Automotive Partner Cloud (APC) is partner-only: endpoints, schemas and
credentials are issued after approval and are confidential. So this adapter never
guesses an endpoint. It works in two modes:

* exports (works today): import a dealer's inventory and closed EV deals from CSV
  reports exported out of the DMS. Column names are matched loosely ("Stock #",
  "Stock Number", "stock" all work). Appraisals are written to an outbox as a
  versioned JSON payload ready to attach to the deal.
* apc: set TEKION_APC_BASE_URL and the OAuth client credentials. Approved appraisals
  are then POSTed by the outbox worker (platform/outbox.py). Until Tekion's partner
  documentation arrives, the paths are those of our local APC sandbox
  (apps/apc_sandbox), kept with every other Tekion name in platform/apc.py.
"""

import os
import re
from datetime import date

import httpx

from ..platform import apc

# Required to post to APC. The dealer ID and paths are optional: without them the dealer
# is the app's dealer and the paths are the contract shape in platform/apc.py (the local
# APC sandbox implements it). Set them from Tekion's partner documentation.
ENV = (
    "TEKION_APC_BASE_URL",
    "TEKION_APC_CLIENT_ID",
    "TEKION_APC_CLIENT_SECRET",
)
OPTIONAL_ENV = (
    "TEKION_APC_DEALER_ID",
    "TEKION_APC_TOKEN_PATH",
    "TEKION_APC_APPRAISAL_PATH",
)
SCHEMA = "voltvault.battery-appraisal.v1"

# Column aliases live in the platform's mapping module, with every other Tekion name.
INVENTORY = apc.CSV_INVENTORY
DEALS = apc.CSV_DEALS


def _map(row, spec):
    return apc.csv_fields(row, spec)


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
    return all(os.getenv(k, "").strip() for k in ENV)


def _sandbox_target():
    host = httpx.URL(os.getenv("TEKION_APC_BASE_URL", "").strip() or "http://x").host
    return host in ("localhost", "127.0.0.1", "::1") or os.getenv("TEKION_APC_SANDBOX", "") == "true"


def status():
    live = apc_configured()
    return {
        "mode": "apc" if live else "exports",
        "apc": {
            "configured": live,
            "sandbox": live and _sandbox_target(),
            "missing": [k for k in ENV if not os.getenv(k, "").strip()],
            "note": "Partner-only. Endpoints and credentials come from Tekion after APC approval.",
        },
    }


def appraisal_payload(v, detail, dealer, created_at, models=None):
    """The v1 payload. `models` (versions of H, L, P and the reading correction) is an
    optional, additive field: v1 consumers that ignore it keep working. So are `uncapped` (the
    adjustment before the dealer's cap) and `replacement` (the chance and cost of an uncovered pack
    replacement): each is there only when the price has it."""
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
    for name, value in (("uncapped", rec.get("uncapped")), ("replacement", pricing.get("replacement"))):
        if value is not None:
            payload["appraisal"][name] = value
    if models:
        payload["models"] = dict(models)
    return payload


def push(payload, client=None, idempotency_key=None, dealer=None):
    """POST to APC when configured; otherwise report that the outbox holds it.
    The outbox worker (platform/outbox.py) calls this with one idempotency key per
    appraisal version, so a retry after a lost response never creates a second appraisal."""
    if not apc_configured():
        return {"delivered": False, "channel": "outbox", "reason": "APC not configured"}
    base = os.environ["TEKION_APC_BASE_URL"].rstrip("/")
    apc_dealer = os.getenv("TEKION_APC_DEALER_ID", "").strip() or dealer or payload.get("dealer", "")
    token_path = os.getenv("TEKION_APC_TOKEN_PATH", "").strip() or apc.TOKEN_PATH
    appraisal_path = os.getenv("TEKION_APC_APPRAISAL_PATH", "").strip() or apc.APPRAISAL_PATH
    own = client is None
    client = client or httpx.Client(timeout=10)
    try:
        token = client.post(
            base + token_path,
            data={
                "grant_type": "client_credentials",
                "client_id": os.environ["TEKION_APC_CLIENT_ID"],
                "client_secret": os.environ["TEKION_APC_CLIENT_SECRET"],
            },
        )
        token.raise_for_status()
        headers = {"Authorization": "Bearer " + token.json()["access_token"], "dealerId": apc_dealer}
        if idempotency_key:
            headers[apc.IDEMPOTENCY_HEADER] = idempotency_key
        r = client.post(base + appraisal_path.replace("{dealer}", apc_dealer), json=payload, headers=headers)
        if r.status_code == 403 and _code(r) == apc.DISABLED_CODE:
            return {"delivered": False, "channel": "outbox", "reason": "Dealer disabled VoltVault in Tekion", "disabled": True}
        r.raise_for_status()
        return {"delivered": True, "channel": "apc", "status": r.status_code}
    except (httpx.HTTPError, KeyError, ValueError) as e:
        return {"delivered": False, "channel": "outbox", "reason": f"APC request failed: {type(e).__name__}"}
    finally:
        if own:
            client.close()


def _code(response):
    try:
        return (response.json().get("detail") or {}).get("code")
    except (ValueError, AttributeError):
        return None
