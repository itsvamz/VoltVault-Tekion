"""Dataset versions: a fixed, ordered list of training rows with a checksum.

The same rows, order and split always give the same id, so a model names exactly the cars it
learned from. Order matters: the model's 60/20/20 split depends on it.
"""

import hashlib
import json

from sqlalchemy import text

from scripts import train_health_model as T
from scripts.ml import db

SPECS = {
    "health-bev": {"table": "health_test", "split": "health",
                   "where": {"source": "zenodo-22643868", "powertrain": "BEV", "health_basis": "rated_capacity"}},
    "health-phev": {"table": "health_test", "split": "train",  # joins training only, never a score
                    "where": {"source": "zenodo-22643868", "powertrain": "PHEV", "health_basis": "rated_capacity"}},
}
NEEDS = "odometer_km IS NOT NULL AND bms_health IS NOT NULL AND pack_band IS NOT NULL AND age_years IS NOT NULL"


def splits(n, kind):
    if kind == "train":
        return ["train"] * n
    out = [None] * n
    for name, ids in zip(("train", "calibration", "test"), T.split(list(range(n)))):
        for i in ids:
            out[i] = name
    return out


def checksum(members):
    h = hashlib.sha256()
    for m in members:
        h.update(("|".join(str(v) for v in m) + "\n").encode())
    return h.hexdigest()


def build(c, name):
    """Record the current rows as a version. Returns (id, rows, created now?)."""
    spec = SPECS[name]
    where = " AND ".join(f"{k} = :{k}" for k in spec["where"])
    found = c.execute(text(
        f"SELECT id, source, source_ref, trim(row_sha) sha, raw_object FROM ml.{spec['table']} "  # noqa: S608 - names come from SPECS
        f"WHERE active AND NOT synthetic AND {NEEDS} AND {where} ORDER BY source, source_row, id"), spec["where"]).all()
    if not found:
        raise SystemExit(f"{name}: no rows. Run: python -m scripts.ml.pipeline ingest")
    split = splits(len(found), spec["split"])
    digest = checksum((i, s, r.source, r.source_ref, r.sha) for i, (r, s) in enumerate(zip(found, split)))
    version = f"{name}-{digest[:12]}"
    counts = {"rows": len(found), **{s: split.count(s) for s in dict.fromkeys(split)}}
    originals = [list(r) for r in c.execute(text(
        "SELECT object_key, trim(sha256) FROM ml.raw_object WHERE id = ANY(:ids) ORDER BY object_key"),
        {"ids": list({r.raw_object for r in found if r.raw_object})})]
    new = c.execute(text(
        "INSERT INTO ml.dataset_version (id, name, checksum, filters, row_counts, originals, consent) "
        "VALUES (:id, :name, :sha, :f, :n, :o, '{}') ON CONFLICT DO NOTHING"),
        {"id": version, "name": name, "sha": digest, "f": json.dumps({**spec["where"], "needs": NEEDS}),
         "n": json.dumps(counts), "o": json.dumps(originals)}).rowcount == 1
    if new:
        c.execute(text(
            f"INSERT INTO ml.dataset_member (dataset_version, position, {spec['table']}, split) "  # noqa: S608
            "SELECT :v, * FROM unnest(CAST(:p AS int[]), CAST(:r AS bigint[]), CAST(:s AS text[]))"),
            {"v": version, "p": list(range(len(found))), "r": [r.id for r in found], "s": split})
    return version, len(found), new


def latest(c, name):
    v = c.execute(text("SELECT id FROM ml.dataset_version WHERE name = :n AND status = 'ready' "
                       "ORDER BY created_at DESC LIMIT 1"), {"n": name}).scalar()
    if not v:
        raise SystemExit(f"{name}: no dataset yet. Run: python -m scripts.ml.pipeline all")
    return v


def load(name, version=None):
    """(version id, rows in their fixed order). The checksum is proved again on every read."""
    table = SPECS[name]["table"]
    with db.engine().connect() as c:
        version = version or latest(c, name)
        want = c.execute(text("SELECT trim(checksum) FROM ml.dataset_version WHERE id = :v AND name = :n AND status = 'ready'"),
                         {"v": version, "n": name}).scalar()
        if not want:
            raise SystemExit(f"{version} is not a usable version of {name}")
        rows = [dict(r) for r in c.execute(text(
            f"SELECT m.position, m.split, t.* FROM ml.dataset_member m JOIN ml.{table} t ON t.id = m.{table} "  # noqa: S608
            "WHERE m.dataset_version = :v ORDER BY m.position"), {"v": version}).mappings()]
    if checksum((r["position"], r["split"], r["source"], r["source_ref"], r["row_sha"].strip()) for r in rows) != want:
        raise SystemExit(f"{version} does not match its checksum")
    return version, rows
