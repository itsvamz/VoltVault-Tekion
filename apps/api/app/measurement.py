"""What a battery reading is worth as evidence. One definition for the whole app.

Method (how the number was made):
- independent_test    a test by equipment that is not the car (TECH_PLAN rule 1)
- measured_capacity   energy measured through a charge or discharge
- bms_estimate        the car's own battery computer, read from a screen or through a tool
- unknown             the record does not say

Only the first two may be a label: the "true" health a model is trained or checked on.
A BMS value is an input to a model, never a label. A dealer tool that prints "SOH" usually
shows the BMS value, so a tool report counts as bms_estimate until Tekion's documentation
says how the tool works.

This module also holds the two facts every training row needs: which pack the reading
belongs to, and one key per car that is the same at every dealer. Pure Python.
"""

import hashlib
import hmac
import os
import re
from datetime import date

METHODS = ("independent_test", "measured_capacity", "bms_estimate", "unknown")
LABEL_METHODS = ("independent_test", "measured_capacity")
TOOL_REPORT_METHOD = "bms_estimate"
PACKS = ("original", "replacement", "unknown")
# An odometer value older than this says little about the mileage at a test or a trade.
ODOMETER_MAX_AGE_DAYS = 90


def is_label(method):
    return method in LABEL_METHODS


def app_method(reading):
    """The method of an app reading, from what staff recorded. The stated method wins over
    the source, so an "independent" reading marked as a BMS estimate stays a BMS estimate."""
    stated, source = reading.get("method"), reading.get("source")
    if stated == "Measured usable energy":
        if source == "Independent test":
            return "independent_test"
        return "measured_capacity" if source == "OEM diagnostic tool" else "unknown"
    return "bms_estimate" if stated == "BMS capacity estimate" else "unknown"


def day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


# --- which pack -------------------------------------------------------------------------

_PACK = r"(?:high voltage|hv|traction|drive|ev) battery(?: pack)?"
# The whole description must say it: "inspect HV battery, replace coolant" is not a swap,
# and neither is a replaced module or a 12 V battery. dbt/macros/parse.sql mirrors this.
PACK_REPLACED = re.compile(
    rf"(?:replaced?|swap|swapped|exchanged?)(?: the)? {_PACK}|{_PACK} (?:replacement|replaced|swap|swapped|exchanged?)"
)


def is_pack_replacement(description):
    words = " ".join(re.sub(r"[^a-z0-9]+", " ", str(description or "").lower()).split())
    return bool(PACK_REPLACED.fullmatch(words))


def first_swaps(visits, key=lambda v: v["vin"]):
    """The first recorded pack replacement date per car, from clean service visits."""
    out = {}
    for v in visits:
        if v.get("pack_replaced") and day(v.get("date")):
            k = key(v)
            out[k] = min(out.get(k, v["date"][:10]), v["date"][:10])
    return out


def pack_on(when, first_swap):
    """The pack in the car on a date. On the day of the swap nobody can tell which pack was
    tested, so it is unknown."""
    if not first_swap or not day(when):
        return "unknown"
    when = str(when)[:10]
    return "original" if when < first_swap else "replacement" if when > first_swap else "unknown"


def on_original_pack(reading, first_swap=None):
    """May this reading be compared with the car's own age? No replacement on file counts as
    the original pack; a replacement on file needs the reading to come before it."""
    if reading.get("pack") == "replacement":
        return False
    return not first_swap or pack_on(reading.get("date"), first_swap) == "original"


# --- facts known on the day ---------------------------------------------------------------


def km_on(events, when, max_age_days=ODOMETER_MAX_AGE_DAYS):
    """The latest odometer value on or before `when`, or None. Never a later one."""
    past = [(day(e["date"]), e["km"]) for e in events if day(e.get("date")) and e.get("km") is not None]
    past = [p for p in past if 0 <= (when - p[0]).days <= max_age_days]
    return max(past)[1] if past else None


# --- one key per car --------------------------------------------------------------------------

_LOCAL_KEY = b"voltvault-local-car-key"


def car_key_ready():
    return bool(os.getenv("CAR_KEY_SECRET"))


def car_key(vin):
    """A keyed hash of the VIN: the same car has the same key at every dealer, and nobody
    without the secret can test a VIN against it. Without CAR_KEY_SECRET a fixed local key is
    used; anything that stores real cars' keys must check car_key_ready() first."""
    secret = os.getenv("CAR_KEY_SECRET", "").encode() or _LOCAL_KEY
    return hmac.new(secret, str(vin).strip().upper().encode(), hashlib.sha256).hexdigest()[:16]
