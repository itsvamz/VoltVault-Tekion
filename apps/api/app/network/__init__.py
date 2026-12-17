"""Tekion Battery Network: bulk history load, shared battery ledger and cohort learning.

Off by default. Each part has its own flag, and with all three off the app behaves as before."""

import os

FLAGS = {
    "bulk_connector": "FEATURE_BULK_CONNECTOR",
    "battery_ledger": "FEATURE_BATTERY_LEDGER",
    "cohort_model": "FEATURE_COHORT_MODEL",
}


def on(name):
    return os.getenv(FLAGS[name], "").strip().lower() in ("1", "true", "on", "yes")


def flags():
    return {name: on(name) for name in FLAGS}
