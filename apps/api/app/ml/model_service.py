"""Client for the scale profile's model service (apps/model_service, ONNX Runtime).

Same return shape as the in-process h_challengers.lgbm_band: (low, mid, high). Used only
when MODEL_SERVICE_URL is set; the pilot never calls it. One attempt, short timeout: if
the service is slow or down, the caller keeps the in-process answer.
"""

import json
import os
import urllib.parse
import urllib.request

FIELDS = ("age_years", "odometer_10k_km", "pack_band", "registration_year", "bms")


def configured():
    return bool(os.getenv("MODEL_SERVICE_URL", "").strip())


def base_url():
    """MODEL_SERVICE_URL, accepted only as http(s): no file: or custom schemes."""
    url = os.environ["MODEL_SERVICE_URL"].strip().rstrip("/")
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("MODEL_SERVICE_URL must be an http(s) URL")
    return url


def band(variant, x, timeout=None):
    """x is the feature vector h_challengers.features builds."""
    url = base_url() + f"/v1/models/{urllib.parse.quote(variant, safe='')}/band"
    item = {k: v for k, v in zip(FIELDS, x)}
    req = urllib.request.Request(url, data=json.dumps({"items": [item]}).encode(), method="POST", headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + os.getenv("MODEL_SERVICE_TOKEN", "")})
    with urllib.request.urlopen(req, timeout=timeout or float(os.getenv("MODEL_SERVICE_TIMEOUT_SECONDS", "2"))) as r:  # nosec B310 - scheme checked in base_url
        b = json.loads(r.read())["bands"][0]
    return b["low"], b["mid"], b["high"]
