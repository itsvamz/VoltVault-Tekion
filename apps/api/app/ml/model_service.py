"""Client for the scale profile's model service (apps/model_service, ONNX Runtime).

Same return shape as the in-process h_challengers.lgbm_band: (low, mid, high). Used only
when MODEL_SERVICE_URL is set; the pilot never calls it. One attempt, short timeout: if
the service is slow or down, the caller keeps the in-process answer.
"""

import json
import os
import urllib.request

FIELDS = ("age_years", "odometer_10k_km", "pack_band", "registration_year", "bms")


def configured():
    return bool(os.getenv("MODEL_SERVICE_URL", "").strip())


def band(variant, x, timeout=None):
    """x is the feature vector h_challengers.features builds."""
    url = os.environ["MODEL_SERVICE_URL"].rstrip("/") + f"/v1/models/{variant}/band"
    item = {k: v for k, v in zip(FIELDS, x)}
    req = urllib.request.Request(url, data=json.dumps({"items": [item]}).encode(), method="POST", headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + os.getenv("MODEL_SERVICE_TOKEN", "")})
    with urllib.request.urlopen(req, timeout=timeout or float(os.getenv("MODEL_SERVICE_TIMEOUT_SECONDS", "2"))) as r:  # noqa: S310 - configured URL
        b = json.loads(r.read())["bands"][0]
    return b["low"], b["mid"], b["high"]
