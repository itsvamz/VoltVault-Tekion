"""Settings that turn new behaviour on. Each is off unless it says `on` (.env.example)."""

import os


def on(name):
    return os.getenv(name, "off").strip().lower() == "on"


def startup_migrations():
    """On unless STARTUP_MIGRATIONS=off: for a database user that may not change tables
    (platform/roles.py)."""
    return os.getenv("STARTUP_MIGRATIONS", "on").strip().lower() != "off"


def learning():
    """The learning loop (FULL_PLAN step 8): save and check predictions, pass consented staff
    tests to training, rank the test queue by decision change, mark models that drift."""
    return on("LEARNING_LOOP")
