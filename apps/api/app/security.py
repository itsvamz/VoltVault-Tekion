"""Allowlisted staff summaries. Public snapshots have a separate contract.

Also the security headers sent with every response. vercel.json sends the same ones with the
pages and files; test_security_headers.py keeps the two lists equal."""

# What the browser loads: our own files; Tesseract.js (worker, OCR core, English data) and the
# ONNX runtime from jsDelivr; the Transformers.js models from Hugging Face. ZXing is in our
# own bundle; the stylesheet also imports Google Fonts. Report-only: the browser logs a violation and blocks nothing.
CSP = "; ".join((
    "default-src 'self'",
    "script-src 'self' 'wasm-unsafe-eval' blob: https://cdn.jsdelivr.net",
    "worker-src 'self' blob:",
    "connect-src 'self' data: blob: https://cdn.jsdelivr.net https://huggingface.co https://*.huggingface.co https://*.hf.co",
    "img-src 'self' data: blob:",
    "media-src 'self' blob:",
    "font-src 'self' data: https://fonts.gstatic.com",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "DENY",
    "Strict-Transport-Security": "max-age=31536000",
    # The VIN scan needs the camera and voice notes need the microphone.
    "Permissions-Policy": "camera=(self), microphone=(self), geolocation=(), payment=()",
    "Content-Security-Policy-Report-Only": CSP,
}


class SecurityHeaders:
    """Adds HEADERS to every HTTP response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def with_headers(message):
            if message["type"] == "http.response.start":
                ours = {k.lower().encode(): v.encode() for k, v in HEADERS.items()}
                message["headers"] = [(k, v) for k, v in message.get("headers", []) if k.lower() not in ours] + list(ours.items())
            await send(message)

        await self.app(scope, receive, with_headers if scope["type"] == "http" else send)


SUMMARY_FIELDS = {
    "id",
    "stock",
    "year",
    "make",
    "model",
    "vin",
    "miles",
    "pack",
    "scenario",
    "revision",
    "provenance",
    "identification_status",
    "epa_match",
    "assessment",
    "life",
    "forecast",
    "circularity",
    "warranty",
    "packs",
    "evidence_state",
    "baseline",
}
READING_FIELDS = {
    "id",
    "vehicle",
    "pack",
    "date",
    "value",
    "miles",
    "source",
    "state",
    "basis",
    "method",
    "reference_basis",
    "provenance",
    "origin",
}


def staff_summary(payload, role):
    if role == "manager":
        return payload
    out = {k: v for k, v in payload.items() if k in SUMMARY_FIELDS}
    out["assessment"] = dict(out["assessment"])
    if out["assessment"].get("last"):
        out["assessment"]["last"] = {
            k: v for k, v in out["assessment"]["last"].items() if k in READING_FIELDS
        }
    if role == "technician":
        out["readings"] = payload.get("readings", [])
        out["events"] = payload.get("events", [])
        out["activity"] = payload.get("activity", [])
    else:
        out["vin"] = "•••••••••••" + out["vin"][-6:]
        out["readings"] = [
            {k: v for k, v in r.items() if k in READING_FIELDS} for r in payload.get("readings", [])
        ]
        out["events"] = [
            {k: v for k, v in e.items() if k in ("id", "date", "type")}
            for e in payload.get("events", [])
        ]
        out["activity"] = []
    out["decisions"] = []
    return out
