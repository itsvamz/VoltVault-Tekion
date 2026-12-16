"""Dataset versions: a fixed, ordered list of training rows with a checksum.

The same rows, order and split always give the same id, so a model names exactly the cars it
learned from. Order matters: the model's 60/20/20 split depends on it.
"""

import hashlib
import json

from sqlalchemy import text

from scripts import train_health_model as T
from scripts.ml import db

CAR = "odometer_km IS NOT NULL AND pack_band IS NOT NULL AND age_years IS NOT NULL"
SPECS = {
    "health-bev": {"table": "health_test", "split": "health", "needs": CAR + " AND bms_health IS NOT NULL",
                   "where": {"source": "zenodo-22643868", "powertrain": "BEV", "health_basis": "rated_capacity"}},
    "health-phev": {"table": "health_test", "split": "train",  # joins training only, never a score
                    "needs": CAR + " AND bms_health IS NOT NULL",
                    "where": {"source": "zenodo-22643868", "powertrain": "PHEV", "health_basis": "rated_capacity"}},
    # Repeat capacity tests. Health is against the best tested pack, so never mixed with the rest.
    "life-rwth": {"table": "health_test", "split": "train", "needs": "measured_method = 'measured_capacity'",
                  "where": {"source": "bev-commercial-fleets", "health_basis": "best_tested_pack"}},
    # Dealer data. Empty until a dealer consents; never the locked US test's cars.
    "health-tekion": {"table": "health_test", "split": "train", "needs": CAR, "dealer_data": True,
                      "where": {"source": "tekion-service-tests", "powertrain": "BEV", "health_basis": "rated_capacity"}},
    # What sellers asked for used electric cars in Europe. Never mixed with dealers' trade-ins.
    "adverts-ev": {"table": "price_example", "split": "train", "needs": "extra->>'registered' IS NOT NULL", "optional": True,
                   "where": {"price_type": "asking", "currency": "EUR"}},
    # The evaluation holds out the latest months itself (evaluate_model_p.py), so no split here.
    "trade-ins": {"table": "price_example", "split": "train", "needs": "health IS NOT NULL", "dealer_data": True,
                  "where": {"source": "tekion-trade-ins", "price_type": "trade_in", "currency": "USD"}},
}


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
    """Record the current rows as a version and make it current. Returns (id, rows, created now?).
    Dealer data and the listings may have no rows: then the dataset has no current version, (None, 0, False)."""
    spec = SPECS[name]
    where = " AND ".join(f"{k} = :{k}" for k in spec["where"])
    found = c.execute(text(
        f"SELECT id, source, source_ref, trim(row_sha) sha, raw_object, extra FROM ml.{spec['table']} "  # noqa: S608 - names come from SPECS
        f"WHERE active AND NOT synthetic AND {spec['needs']} AND {where} "
        "ORDER BY source, source_row, source_ref, row_sha"), spec["where"]).all()
    if not found and (spec.get("dealer_data") or spec.get("optional")):
        c.execute(text("DELETE FROM ml.dataset_current WHERE name = :n"), {"n": name})
        return None, 0, False
    if not found:
        raise SystemExit(f"{name}: no rows. Run: python -m scripts.ml.pipeline ingest")
    split = splits(len(found), spec["split"])
    digest = checksum((i, s, r.source, r.source_ref, r.sha) for i, (r, s) in enumerate(zip(found, split)))
    version = f"{name}-{digest[:12]}"
    counts = {"rows": len(found), **{s: split.count(s) for s in dict.fromkeys(split)}}
    dealers = sorted({d for r in found for d in r.extra.get("dealers", [])})
    consent = {"scope": "pooled_training", "dealers": dealers} if dealers else {}
    originals = [list(r) for r in c.execute(text(
        "SELECT object_key, trim(sha256) FROM ml.raw_object WHERE id = ANY(:ids) ORDER BY object_key"),
        {"ids": list({r.raw_object for r in found if r.raw_object})})]
    new = c.execute(text(
        "INSERT INTO ml.dataset_version (id, name, checksum, filters, row_counts, originals, consent) "
        "VALUES (:id, :name, :sha, :f, :n, :o, :c) ON CONFLICT DO NOTHING"),
        {"id": version, "name": name, "sha": digest, "f": json.dumps({**spec["where"], "needs": spec["needs"]}),
         "n": json.dumps(counts), "o": json.dumps(originals), "c": json.dumps(consent)}).rowcount == 1
    back = not new and c.execute(text("SELECT status FROM ml.dataset_version WHERE id = :v"), {"v": version}).scalar() == "withdrawn"
    if back:  # the same rows, allowed again
        c.execute(text("DELETE FROM ml.dataset_member WHERE dataset_version = :v"), {"v": version})
    if new or back:
        c.execute(text(
            f"INSERT INTO ml.dataset_member (dataset_version, position, {spec['table']}, split) "  # noqa: S608
            "SELECT :v, * FROM unnest(CAST(:p AS int[]), CAST(:r AS bigint[]), CAST(:s AS text[]))"),
            {"v": version, "p": list(range(len(found))), "r": [r.id for r in found], "s": split})
        c.execute(text("UPDATE ml.dataset_version SET status = 'ready' WHERE id = :v"), {"v": version})
    c.execute(text("INSERT INTO ml.dataset_current (name, dataset_version) VALUES (:n, :v) ON CONFLICT (name) DO UPDATE SET "
                   "dataset_version = excluded.dataset_version, updated_at = now() "
                   "WHERE dataset_current.dataset_version <> excluded.dataset_version"), {"n": name, "v": version})
    return version, len(found), new or back


def current(c, name):
    v = c.execute(text("SELECT v.id FROM ml.dataset_current x JOIN ml.dataset_version v ON v.id = x.dataset_version "
                       "WHERE x.name = :n AND v.status = 'ready'"), {"n": name}).scalar()
    if not v:
        raise SystemExit(f"{name}: no dataset yet. Run: python -m scripts.ml.pipeline all")
    return v


def current_id(name):
    with db.engine().connect() as c:
        return current(c, name)


def exists(name):
    """Does a dealer dataset have rows? An open dataset always should, so load() it instead."""
    with db.engine().connect() as c:
        v = c.execute(text("SELECT v.status FROM ml.dataset_current x JOIN ml.dataset_version v ON v.id = x.dataset_version WHERE x.name = :n"), {"n": name}).scalar()
    if v == "withdrawn":
        raise SystemExit(f"{name}: a dealer withdrew. Run: python -m scripts.ml.pipeline build")
    return v is not None


def load(name, version=None):
    """(version id, rows in their fixed order). The checksum is proved again on every read."""
    table = SPECS[name]["table"]
    with db.engine().connect() as c:
        version = version or current(c, name)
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
