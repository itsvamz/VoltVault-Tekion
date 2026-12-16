"""Fetch or check the field datasets behind Model L (Turn 7.1, build order task 4).

    .venv-ml/bin/python -m scripts.ml.fetch_field_data            # check every dataset
    .venv-ml/bin/python -m scripts.ml.fetch_field_data --record   # rewrite the RWTH manifest

Everything lands in data/raw/field/<id>/ (gitignored). The licence of every dataset is read
from docs/data-licences.md before anything is used (TECH_PLAN rule 3), and the runtime
guard `require_train()` stops a script from training on a dataset that is not `train`.

Status on 15 Dec 2026:
- bev-commercial-fleets (RWTH, CC BY 4.0): the only labelled set. The repository serves the
  file behind a JavaScript bot check, so it is downloaded by hand in a browser (steps in
  data/raw/field/README.md) and checked here against MANIFEST: the file list, sizes and
  SHA-256 of the extracted folder, recorded from the team's download.
- tumftm-uds and evbattery: CC BY-NC, benchmark only. Not downloaded: neither has capacity
  labels, and neither may train the shipped model.
- ieee-300-vehicles, changan-natcomms, osti-1876633: not cleared (subscription, unverified
  terms, or no licence stated). Manual steps are written down; nothing is downloaded.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIELD = ROOT / "data" / "raw" / "field"
REGISTER = ROOT / "docs" / "data-licences.md"
MANIFEST = Path(__file__).with_name("field_manifest.json")

# Every dataset in TECH_PLAN's Model L table, plus the INL/DOE courier-fleet pack tests.
SOURCES = {
    "bev-commercial-fleets": {
        "name": "BEVs in commercial fleets (RWTH Aachen, 2024)",
        "url": "https://publications.rwth-aachen.de/record/979878/files/Electric_Vehicle_and_Battery_Data.zip",
        "method": "manual",
        "kind": "tested",
        "folder": "Electric_Vehicle_and_Battery_Data",
    },
    "tumftm-uds": {
        "name": "TUMFTM electric-vehicle UDS dataset",
        "url": "https://github.com/tumftm/electric-vehicle-uds-dataset",
        "method": "not downloaded (benchmark only, no capacity or SOH labels)",
        "kind": "BMS-only",
    },
    "ieee-300-vehicles": {
        "name": "300 mass-produced vehicles, IEEE DataPort",
        "url": "https://ieee-dataport.org/documents/real-world-battery-dataset-comprising-operational-data-battery-packs-300-mass-produced",
        "method": "manual (IEEE DataPort subscription); not cleared",
        "kind": "estimated",
    },
    "changan-natcomms": {
        "name": "Changan field data (Nature Communications, 2025)",
        "url": "https://www.nature.com/articles/s41467-025-56485-7",
        "method": "manual (read the data availability statement); not cleared",
        "kind": "unknown",
    },
    "evbattery": {
        "name": "EVBattery",
        "url": "https://arxiv.org/abs/2201.12358",
        "method": "not downloaded (CC BY-NC-SA, benchmark only)",
        "kind": "estimated",
    },
    "osti-1876633": {
        "name": "INL/DOE High-Mileage Courier Fleet Vehicle Laboratory Battery Pack Testing",
        "url": "https://www.osti.gov/biblio/1876633",
        "method": "manual (no licence stated on the dataset page); not cleared",
        "kind": "tested",
    },
}


class NotCleared(Exception):
    pass


def register():
    """ID -> allowed use, from the main table of docs/data-licences.md."""
    rows = {}
    for line in REGISTER.read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 6 and cells[0].startswith("`"):
            rows[cells[0].strip("`")] = cells[4].strip("`")
    return rows


def require_train(dataset_id, table=None):
    """Raise NotCleared unless the register says this dataset may train a shipped model."""
    use = (table or register()).get(dataset_id)
    if use != "train":
        raise NotCleared(f"{dataset_id} is {use or 'not in docs/data-licences.md'}; it may not train a shipped model")
    return True


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def folder(dataset_id):
    return FIELD / dataset_id / SOURCES[dataset_id].get("folder", "")


def listing(base):
    return {
        p.relative_to(base).as_posix(): {"bytes": p.stat().st_size, "sha256": sha256(p)}
        for p in sorted(base.rglob("*"))
        if p.is_file() and not p.name.startswith(".")
    }


def check(dataset_id):
    """'ok', 'missing' or a list of mismatched files, against the recorded manifest."""
    base = folder(dataset_id)
    if not base.is_dir():
        return "missing"
    expected = json.loads(MANIFEST.read_text())[dataset_id]["files"]
    found = listing(base)
    bad = sorted(k for k in expected.keys() | found.keys() if expected.get(k) != found.get(k))
    return "ok" if not bad else bad


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--record", action="store_true", help="write the RWTH manifest from the files on disk")
    args = parser.parse_args()
    table = register()
    if args.record:
        base = folder("bev-commercial-fleets")
        files = listing(base)
        MANIFEST.write_text(json.dumps({"bev-commercial-fleets": {
            "source": SOURCES["bev-commercial-fleets"]["url"],
            "note": "Extracted folder as downloaded by hand on 15 Dec 2026; the repository publishes no checksum.",
            "files": files,
        }}, indent=1) + "\n")
        print(f"recorded {len(files)} files, {sum(f['bytes'] for f in files.values()):,} bytes")
        return 0
    failed = False
    for i, s in SOURCES.items():
        use = table.get(i, "not in register")
        state = check(i) if s["method"] == "manual" and i in json.loads(MANIFEST.read_text()) else s["method"]
        if isinstance(state, list):
            failed = True
            state = "MISMATCH: " + ", ".join(state[:5])
        print(f"{i:24} {use:15} {s['kind']:10} {state}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

