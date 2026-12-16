"""Training settings from .env.ml (gitignored). Values already in the environment win."""

import os
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / ".env.ml"


def load(path=FILE):
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        name, eq, value = line.strip().partition("=")
        value = value.strip().strip("\"'")
        if eq and not name.startswith("#") and value:
            os.environ.setdefault(name.strip(), value)
