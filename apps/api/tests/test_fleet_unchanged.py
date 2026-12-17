"""With every Battery Network flag off, each demo car answers exactly as it did on main."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_flags_off_changes_nothing():
    before = json.loads((ROOT / "apps/api/tests/data/fleet_digest.json").read_text())
    out = subprocess.run([sys.executable, "-m", "scripts.fleet_digest"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    after = json.loads(out)
    assert len(before) > 100 and [k for k in before if before[k] != after.get(k)] == [] and set(before) == set(after)
