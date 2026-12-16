"""Model registry: which version of each model is in use (TECH_PLAN production requirements).

The registry file is written by scripts/ml/build_registry.py from the evaluation reports.
Every appraisal decision stores these versions with its inputs and ranges, so any offer
can be reproduced.
"""

import json
from functools import lru_cache
from pathlib import Path

REGISTRY_FILE = Path(__file__).parent / "data" / "model_registry.json"
PUBLIC_KEYS = ("id", "name", "role", "version", "status", "method", "training", "domain", "held_out", "tested", "cross_validation", "baselines", "planned", "note", "watch")


@lru_cache(maxsize=1)
def registry():
    return json.loads(REGISTRY_FILE.read_text())


def versions():
    """Versions of the models in use, keyed by model id. A second version of a model ("L-v2")
    takes over its key."""
    return {m["id"].removesuffix("-v2"): m["version"] for m in registry()["models"] if m["status"] == "in_use"}


def life_test():
    """How the remaining-life method in use did on cars with repeat capacity tests."""
    m = next((m for m in registry()["models"] if m["id"] in ("L", "L-v2") and m["status"] == "in_use"), None)
    h = (m or {}).get("held_out") or {}
    return {"cars": h["rows"], "inside": h["inside"], "label": h["label"]} if h else None


def public():
    """Read-only view for the Technology page: no internal paths or selection notes."""
    return {
        "as_of": registry()["as_of"],
        "models": [{k: m.get(k) for k in PUBLIC_KEYS} for m in registry()["models"]],
    }
