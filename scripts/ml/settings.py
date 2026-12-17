"""Training settings from .env.ml (gitignored). Values already in the environment win."""

import os
import sys
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / ".env.ml"


def load(path=FILE):
    # Tests never reach the real training database because of a file on this machine.
    if not path.is_file() or (path == FILE and "pytest" in sys.modules):
        return
    for line in path.read_text().splitlines():
        name, eq, value = line.strip().partition("=")
        value = value.strip().strip("\"'")
        if eq and not name.startswith("#") and value:
            os.environ.setdefault(name.strip(), value)
