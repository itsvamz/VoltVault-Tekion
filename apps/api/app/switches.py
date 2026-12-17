"""Settings that turn new behaviour on. Each is off unless it says `on` (.env.example)."""

import os


def on(name):
    return os.getenv(name, "off").strip().lower() == "on"


def learning():
    """The learning loop (FULL_PLAN step 8): save and check predictions, pass consented staff
    tests to training, rank the test queue by decision change, mark models that drift."""
    return on("LEARNING_LOOP")
