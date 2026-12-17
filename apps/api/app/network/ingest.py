"""Load one bulk Tekion export: bucket -> checks in DuckDB -> clean Parquet, car state, scores.

Runs as its own service (deploy/ingest/) or on a laptop, because DuckDB and boto3 must not grow the main API.
DuckDB reads the file as a stream and keeps only electric cars, so memory follows the number of
EVs, not the size of the file. The same file twice is a no-op (by SHA-256), and every stored row
has a fixed key, so a file that repeats older rows adds nothing."""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import circularity, health_model
from ..adapters import tekion_bulk
from ..forecast import Z, _band, fit
from ..store import now, today
from . import findings, ledger, on, storage, tables
from .demo import NOT_SHARING
from .contracts import APP_SOURCE, ASSUMED_NOISE

CONTRACT = Path(__file__).with_name("contract.sql")
KM = 1.609344
BATCH = 5000
EXAMPLES = 20
MAX_ROWS = 5_000_000
SUFFIXES = (".csv", ".csv.gz", ".parquet")
SAMPLE_PREFIX = "samples/"
SYNTHETIC_PREFIX = "synth-"


class Stop(Exception):
    """The file cannot be loaded, for a reason a person can act on."""

    def __init__(self, code, message, **detail):
        super().__init__(message)
        self.code, self.detail = code, dict(detail, code=code, message=message)


def suffix(name):
    found = next((s for s in (".csv.gz", ".parquet", ".csv") if str(name).lower().endswith(s)), None)
    if not found:
        raise Stop("file_type", "Use a .csv, .csv.gz or .parquet file")
    return found


# ---- Runs ---------------------------------------------------------------------------


def create(dealer, key, filename, synthetic=False, status="waiting"):
    run = uuid.uuid4().hex
    with tables.writer(dealer) as c:
        c.execute(
            text("INSERT INTO ingest_run (run_id, dealer_id, object_key, filename, synthetic, started_at, status) VALUES (:r, :d, :k, :f, :s, :t, :st)"),
            {"r": run, "d": dealer, "k": key, "f": filename[:200], "s": int(synthetic), "t": now(), "st": status},
        )
    return run


def get(dealer, run):
    with tables.reader(dealer) as c:
        found = tables.rows(c, "SELECT * FROM ingest_run WHERE run_id=:r AND dealer_id=:d", r=run, d=dealer)
    if not found:
        return None
    r = found[0]
    return dict(r, quarantined=json.loads(r["quarantined"]), report=json.loads(r["report"]))


def uploads_since(dealer, hours):
    """Files this dealer sent lately. Samples are not uploads."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with tables.reader(dealer) as c:
        return tables.rows(c, "SELECT COUNT(*) AS n FROM ingest_run WHERE dealer_id=:d AND object_key LIKE 'uploads/%' AND started_at > :t", d=dealer, t=since)[0]["n"]


def _save(dealer, run, **values):
    values = {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in values.items()}
    with tables.writer(dealer) as c:
        c.execute(text(f"UPDATE ingest_run SET {', '.join(f'{k}=:{k}' for k in values)} WHERE run_id=:run AND dealer_id=:dealer"), dict(values, run=run, dealer=dealer))


def _claim(dealer, run):
    with tables.writer(dealer) as c:
        return c.execute(text("UPDATE ingest_run SET status='running', stage='download', started_at=:t WHERE run_id=:r AND dealer_id=:d AND status='waiting'"), {"t": now(), "r": run, "d": dealer}).rowcount == 1


# ---- DuckDB -------------------------------------------------------------------------


def connect(folder):
    import duckdb

    db = duckdb.connect(str(Path(folder) / "work.duckdb"), config={"autoinstall_known_extensions": "false", "autoload_known_extensions": "false"})
    db.execute(f"SET memory_limit='{os.getenv('INGEST_MEMORY', '1200MB')}'")
    db.execute(f"SET temp_directory='{Path(folder) / 'spill'}'")
    db.execute(f"SET threads={int(os.getenv('INGEST_THREADS', '4'))}")
    return db


def source(path):
    """The file as a FROM clause: every column as text, nothing guessed."""
    quoted = str(path).replace("'", "''")
    if str(path).endswith(".parquet"):
        return f"read_parquet('{quoted}')"
    return f"read_csv('{quoted}', header=true, all_varchar=true, null_padding=false, ignore_errors=false, delim=',', quote='\"', escape='\"')"


def header(db, path):
    return [r[0] for r in db.execute(f"DESCRIBE SELECT * FROM {source(path)}").fetchall()]


def _noise():
    _, dash = health_model.reading_correction()
    return {"noise_dash": dash, "noise_scan": ASSUMED_NOISE["scan_tool"], "noise_lab": ASSUMED_NOISE["lab_test"]}


def run_contract(db, path, uploader, as_of):
    """Apply contract.sql to a file. Returns the header check. Raises Stop on schema drift."""
    columns = header(db, path)
    plan = tekion_bulk.check(columns)
    if not plan["ok"]:
        raise Stop("schema_drift", "Columns are missing or renamed, so nothing was loaded", columns=plan)
    for name, value in {"uploader": uploader, **_noise()}.items():
        db.execute(f"SET VARIABLE {name} = ?", [value])
    db.execute(f"SET VARIABLE today = DATE '{as_of}'")
    known = {v: k for k, v in tekion_bulk.COLUMNS.items()}
    picks = ", ".join(f'CAST("{known[dst]}" AS VARCHAR) AS {dst}' for dst in tekion_bulk.COLUMNS.values())
    # Only electric rows are copied; the file itself is read once, as a stream.
    db.execute(f"CREATE OR REPLACE TABLE numbered AS SELECT * FROM (SELECT row_number() OVER () AS row_number, {picks} FROM {source(path)}) WHERE upper(trim(fuel_type)) = 'ELECTRIC'")
    db.execute("CREATE OR REPLACE VIEW src AS SELECT * FROM numbered")
    for statement in CONTRACT.read_text().split("\n--;\n"):
        if statement.strip():
            # Holding one bad row can uncover another on the same car.
            for _ in range(20 if "'odometer_drop'" in statement else 2 if "'health_jump'" in statement else 1):
                if not (db.execute(statement).fetchone() or [0])[0]:
                    break
    return plan


def _rows_in(db, path):
    return db.execute(f"SELECT count(*) FROM {source(path)}").fetchone()[0]


def counts(db, rows_in):
    one = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731
    electric = one("SELECT count(*) FROM ev")
    repeats = one("SELECT count(*) FROM ev WHERE reading_repeat AND row_number NOT IN (SELECT row_number FROM bad)")
    return {
        "rows_in": rows_in,
        "not_ev": rows_in - electric,
        "electric": electric,
        "rows_clean": one("SELECT count(*) FROM clean_ro"),
        "duplicates": one("SELECT count(*) FROM dup") + repeats,
        "duplicate_readings": repeats,
        "unit_fixes": one("SELECT count(*) FROM clean_ro WHERE unit_fixed"),
        "quarantined": dict(db.execute("SELECT reason, count(*) FROM bad GROUP BY 1 ORDER BY 2 DESC, 1").fetchall()),
        "readings": one("SELECT count(*) FROM clean_reading"),
        "readings_by_source": dict(db.execute("SELECT source, count(*) FROM clean_reading GROUP BY 1 ORDER BY 1").fetchall()),
        "cars": one("SELECT count(DISTINCT vin) FROM clean_ro"),
        "cars_with_reading": one("SELECT count(DISTINCT vin) FROM clean_reading"),
        "dealers": one("SELECT count(DISTINCT dealer_id) FROM clean_ro"),
        "reordered": one("SELECT count(*) FROM (SELECT close_date, max(close_date) OVER (PARTITION BY vin ORDER BY row_number ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS seen FROM good) WHERE seen > close_date"),
    }


def scorecard(db, manifest):
    """Score the checks against a synthetic file's manifest. The checks never read it."""
    quoted = str(manifest).replace("'", "''")
    db.execute(f"CREATE OR REPLACE TABLE manifest AS SELECT CAST(row_number AS BIGINT) AS row_number, fault, detail FROM read_csv('{quoted}', header=true, all_varchar=true)")
    db.execute("""
        CREATE OR REPLACE VIEW verdict AS
        SELECT e.row_number, m.fault, m.detail, b.reason, d.reason AS copy, e.unit_fixed,
          coalesce(CASE m.fault
            WHEN 'duplicate' THEN d.reason IS NOT NULL
            WHEN 'km_as_miles' THEN e.unit_fixed OR b.reason = 'odometer_drop'
            WHEN 'out_of_order' THEN o.late
            ELSE b.reason IS NOT NULL END, FALSE) AS caught
        FROM ev e LEFT JOIN manifest m USING (row_number) LEFT JOIN bad b USING (row_number) LEFT JOIN dup d USING (row_number)
        LEFT JOIN (SELECT row_number, max(close_date) OVER (PARTITION BY vin ORDER BY row_number ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) > close_date AS late FROM good) o USING (row_number)""")
    found = db.execute("SELECT fault, count(*), count(*) FILTER (WHERE caught) FROM verdict WHERE fault IS NOT NULL GROUP BY 1 ORDER BY 1").fetchall()
    missed = db.execute("SELECT fault, coalesce(detail, ''), count(*) FROM verdict WHERE fault IS NOT NULL AND NOT caught GROUP BY ALL ORDER BY 3 DESC, 1, 2 LIMIT 10").fetchall()
    good, stopped, changed = db.execute("""
        SELECT count(*), count(*) FILTER (WHERE reason IS NOT NULL OR copy IS NOT NULL), count(*) FILTER (WHERE unit_fixed AND reason IS NULL)
        FROM verdict WHERE fault IS NULL""").fetchone()
    faults = [{"fault": f, "injected": n, "caught": k, "missed": n - k} for f, n, k in found]
    injected, caught = sum(f["injected"] for f in faults), sum(f["caught"] for f in faults)
    return {
        "synthetic": True,
        "faults": faults,
        "injected": injected,
        "caught": caught,
        "missed": injected - caught,
        "recall": round(caught / injected, 4) if injected else None,
        "precision": round(caught / (caught + stopped + changed), 4) if caught else None,
        "good_rows": good,
        "good_rows_stopped": stopped,
        "good_rows_changed": changed,
        "missed_detail": [{"fault": f, "detail": d, "rows": n} for f, d, n in missed],
    }


# ---- Loading ------------------------------------------------------------------------


def write_parquet(db, folder, sha):
    """Clean rows by dealer and month, and every rejected row. Keys carry the file's hash, so a
    second load of the same file replaces its own objects."""
    tag = sha[:16]
    for name, date_column in (("repair_orders", "close_date"), ("battery_readings", "measured_at")):
        table = {"repair_orders": "clean_ro", "battery_readings": "clean_reading"}[name]
        db.execute(
            f"COPY (SELECT *, dealer_id AS dealer, strftime({date_column}, '%Y-%m') AS month FROM {table}) TO '{folder}/{name}' "
            f"(FORMAT parquet, PARTITION_BY (dealer, month), FILENAME_PATTERN '{tag}_{{i}}')")
    Path(folder, "rejected").mkdir(parents=True, exist_ok=True)
    db.execute(f"COPY (SELECT b.reason, b.detail, n.* FROM bad b JOIN numbered n USING (row_number) ORDER BY row_number) TO '{folder}/rejected/{tag}.parquet' (FORMAT parquet)")


def _many(c, sql, items):
    """Insert in batches and return how many rows were new or changed."""
    done = 0
    for i in range(0, len(items), BATCH):
        done += max(0, c.execute(text(sql), items[i : i + BATCH]).rowcount)
    return done


VEHICLE = """
INSERT INTO vehicles (dealer_id, vin, year, make, model, pack_kwh, in_service, odometer_km, fuel_type, source, received_at, raw_event_id, modified_at, synthetic)
VALUES (:dealer, :vin, :year, :make, :model, :kwh, :in_service, :km, 'ELECTRIC', 'bulk_export', :now, :event, :at, :synthetic)
ON CONFLICT (dealer_id, vin) DO UPDATE SET odometer_km=excluded.odometer_km, received_at=excluded.received_at, raw_event_id=excluded.raw_event_id, modified_at=excluded.modified_at,
  year=COALESCE(vehicles.year, excluded.year), make=COALESCE(vehicles.make, excluded.make), model=COALESCE(vehicles.model, excluded.model), pack_kwh=COALESCE(vehicles.pack_kwh, excluded.pack_kwh), in_service=COALESCE(vehicles.in_service, excluded.in_service)
WHERE COALESCE(vehicles.modified_at, '') < excluded.modified_at"""
READING = """
INSERT INTO battery_readings (dealer_id, id, vin, date, value, unit, kind, measurement, tool, repair_order_id, state, source, received_at, raw_event_id, modified_at, synthetic)
VALUES (:dealer, :id, :vin, :date, :value, '%', :kind, 'SOH', :tool, :ro, 'confirmed', 'bulk_export', :now, :event, :date, :synthetic)
ON CONFLICT (dealer_id, id) DO NOTHING"""
SCORE = """
INSERT INTO car_score (dealer_id, vin, health, low, high, method, readings, as_of, run_id)
VALUES (:dealer, :vin, :health, :low, :high, :method, :readings, :as_of, :run)
ON CONFLICT (dealer_id, vin) DO UPDATE SET health=excluded.health, low=excluded.low, high=excluded.high, method=excluded.method, readings=excluded.readings, as_of=excluded.as_of, run_id=excluded.run_id"""


def score(car, readings, as_of):
    """Health today from the models in use: Model H's line for this car, updated by its readings.
    The same maths as the appraisal desk's forecast."""
    vehicle = {"pack": "original", "in_service": car["in_service"], "year": car["year"], "make": car["make"], "model": car["model"],
               "miles": None if car["km"] is None else car["km"] / KM}
    rs = [{"id": str(i), "date": r["date"][:10], "value": r["value"], "source": APP_SOURCE[r["kind"]]} for i, r in enumerate(readings)]
    f = fit(vehicle, rs, {"input_ids": [r["id"] for r in rs]}, [], as_of)
    if f is None:
        return None
    mid, sd = _band(f["mean"], f["cov"], f["now"], f["noise"])
    clamp = lambda x: round(max(0.0, min(100.0, x)), 1)  # noqa: E731
    return {"health": clamp(mid), "low": clamp(mid - Z * sd), "high": clamp(mid + Z * sd), "method": f["prior"]["kind"], "readings": len(f["obs"]), "worth": circularity.reading_worth(f, as_of)}


def load_dealer(db, dealer, run, sha, synthetic, as_of):
    """One dealer's car state, new readings, shared readings and scores, in one transaction."""
    stamp, mark = now(), sha[:16]
    iso = lambda d: None if d is None else d.isoformat()[:10]  # noqa: E731
    cars = {
        vin: {"dealer": dealer, "vin": vin, "year": y, "make": mk, "model": md, "kwh": kwh, "in_service": iso(s), "km": round(mi * KM, 1), "at": iso(d), "event": f"{mark}:{n}", "now": stamp, "synthetic": synthetic}
        for vin, y, mk, md, kwh, s, mi, d, n in db.execute(
            "SELECT DISTINCT ON (vin) vin, model_year, make, model, pack_kwh, in_service, odometer, close_date, row_number FROM clean_ro WHERE dealer_id = ? ORDER BY vin, close_date DESC, row_number DESC", [dealer]).fetchall()
    }
    readings = [
        {"dealer": dealer, "id": "bulk:" + ro, "vin": vin, "date": iso(at), "value": h, "kind": src, "tool": (tool or "")[:80] or None, "ro": ro, "event": f"{mark}:{n}", "now": stamp, "synthetic": synthetic}
        for ro, vin, at, h, src, tool, n in db.execute(
            "SELECT ro_id, vin, measured_at, health_pct, source, tool, row_number FROM clean_reading WHERE dealer_id = ? ORDER BY ro_id", [dealer]).fetchall()
    ]
    with tables.writer(dealer) as c:
        _many(c, VEHICLE, [cars[v] for v in sorted(cars)])
        added = _many(c, READING, readings)
        shared = 0
        if on("battery_ledger") and ledger.salt():
            shared = ledger.add(c, dealer, [(r["vin"], r["date"], r["value"], r["kind"], synthetic) for r in readings])
        # Scores use every reading this dealer has for the car, not only this file's.
        history = {}
        for r in tables.rows(c, "SELECT vin, date, value, kind FROM battery_readings WHERE dealer_id=:d AND source='bulk_export' AND state='confirmed'", d=dealer):
            if r["vin"] in cars:
                history.setdefault(r["vin"], []).append(r)
        scores, found = [], []
        for vin in sorted(cars):
            s = score(cars[vin], history.get(vin, []), as_of)
            if s:
                found.append(findings.car(cars[vin], s, s.pop("worth")))
                scores.append(dict(s, dealer=dealer, vin=vin, as_of=str(as_of), run=run))
        _many(c, SCORE, scores)
    return {"cars": len(cars), "readings_added": added, "shared": shared, "scored": len(scores), "found": found}


def _examples(db, dealer, run):
    found = db.execute(
        f"SELECT b.row_number, b.reason, b.detail, n.dealer_id, n.ro_id, n.vin, n.close_date, n.odometer, n.odometer_unit, n.label, n.health FROM bad b JOIN numbered n USING (row_number) "
        f"QUALIFY row_number() OVER (PARTITION BY b.reason ORDER BY b.row_number) <= {EXAMPLES} ORDER BY b.row_number").fetchall()
    names = ("dealer_id", "ro_id", "vin", "close_date", "odometer", "odometer_unit", "label", "health")
    items = [{"run": run, "dealer": dealer, "n": r[0], "reason": r[1], "detail": (r[2] or "")[:300], "payload": json.dumps(dict(zip(names, r[3:])))} for r in found]
    with tables.writer(dealer) as c:
        _many(c, "INSERT INTO quarantine_row (run_id, dealer_id, row_number, reason, detail, payload) VALUES (:run, :dealer, :n, :reason, :detail, :payload) ON CONFLICT (run_id, row_number) DO NOTHING", items)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _memory_mb():
    """The most memory this process has held."""
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1 << 20 if sys.platform == "darwin" else 1 << 10))


def process(dealer, run, bucket=None, as_of=None):
    """Load the run's file. Returns the finished run; problems end in its status, not an exception."""
    row = get(dealer, run)
    if row is None:
        raise KeyError(run)
    if row["status"] != "waiting" or not _claim(dealer, run):
        return get(dealer, run)  # already running or finished: a second click starts nothing
    as_of = as_of or today()
    bucket = bucket or storage.store()
    started = time.perf_counter()
    timings, last, disk = {}, started, 0

    def step(name):
        nonlocal last
        _save(dealer, run, stage=name)
        last = time.perf_counter()

    def took(name):
        nonlocal disk
        timings[name] = round(time.perf_counter() - last, 2)
        disk = max(disk, sum(f.stat().st_size for f in Path(folder).rglob("*") if f.is_file()))

    with tempfile.TemporaryDirectory(prefix="voltvault-ingest-", ignore_cleanup_errors=True) as folder:
        db = None
        try:
            path = Path(folder) / ("export" + suffix(row["object_key"]))
            try:
                # The demo's smaller cap is for files people upload, not for our own samples.
                ours = row["object_key"].startswith(SAMPLE_PREFIX)
                cap = storage.MAX_UPLOAD_BYTES if ours else storage.max_upload()
                if bucket.size(row["object_key"]) > cap:
                    raise Stop("too_big", f"The file is over {cap // 1_000_000} MB. Split it by year")
                bucket.get(row["object_key"], path)
            except (FileNotFoundError, TypeError):
                raise Stop("not_found", "The file did not arrive in the bucket. Upload it again") from None
            sha = sha256(path)
            took("download")
            with tables.reader(dealer) as c:
                before = tables.rows(c, "SELECT run_id, finished_at FROM ingest_run WHERE dealer_id=:d AND file_sha256=:s AND status='done'", d=dealer, s=sha)
            if before:
                _save(dealer, run, status="repeat", stage="done", file_sha256=sha, finished_at=now(), report={"repeat_of": before[0]["run_id"], "first_loaded": before[0]["finished_at"], "seconds": round(time.perf_counter() - started, 2)})
                return get(dealer, run)
            step("checks")
            db = connect(folder)
            rows_in = _rows_in(db, path)
            if rows_in > MAX_ROWS:
                raise Stop("too_big", f"The file has {rows_in:,} rows. The limit is {MAX_ROWS:,}")
            plan = run_contract(db, path, dealer, as_of)
            found = counts(db, rows_in)
            took("checks")
            _save(dealer, run, rows_in=rows_in, rows_clean=found["rows_clean"], duplicates=found["duplicates"], unit_fixes=found["unit_fixes"], quarantined=found["quarantined"], file_sha256=sha)
            dealers = [d for (d,) in db.execute("SELECT DISTINCT dealer_id FROM clean_ro ORDER BY 1").fetchall()]
            synthetic = int(bool(row["synthetic"]) or (bool(dealers) and all(d.startswith(SYNTHETIC_PREFIX) for d in dealers)))
            step("clean_files")
            out = Path(folder) / "clean"
            out.mkdir()
            write_parquet(db, out, sha)
            found["files_written"] = len(storage.put_folder(bucket, out, "clean"))
            _examples(db, dealer, run)
            took("clean_files")
            step("cars")
            totals = {"cars": 0, "readings_added": 0, "shared": 0, "scored": 0, "found": []}
            for d in dealers:
                sample = d.startswith(SYNTHETIC_PREFIX)
                if sample and on("battery_ledger") and ledger.salt() and d not in NOT_SHARING and not ledger.consent(d)["record"]:
                    ledger.grant(d, "synthetic network", "synthetic-network-v1")
                done = load_dealer(db, d, run, sha, int(synthetic or sample), as_of)
                totals = {k: totals[k] + done[k] for k in totals}
            took("cars")
            card = None
            manifest = row["object_key"].removesuffix(suffix(row["object_key"])) + ".manifest.csv"
            if synthetic and bucket.exists(manifest):
                step("scorecard")
                bucket.get(manifest, Path(folder) / "manifest.csv")
                card = scorecard(db, Path(folder) / "manifest.csv")
                took("scorecard")
            seconds = round(time.perf_counter() - started, 2)
            report = dict(found, **dict(totals, found=findings.summary(totals["found"])), columns=plan, scorecard=card, timings=timings, seconds=seconds, rows_per_second=round(rows_in / seconds), as_of=str(as_of),
                          disk_mb=round(disk / 1e6, 3), memory_mb=_memory_mb(), processors=os.cpu_count())
            try:
                _save(dealer, run, status="done", stage="done", synthetic=synthetic, cars_scored=totals["scored"], finished_at=now(), report=report)
            except IntegrityError:  # the same file finished in another run a moment ago
                _save(dealer, run, status="repeat", stage="done", finished_at=now(), report=dict(report, repeat_of="a run at the same time"))
        except Stop as e:
            _save(dealer, run, status="stopped", stage="stopped", finished_at=now(), report={"problem": e.detail, "seconds": round(time.perf_counter() - started, 2)})
        except Exception as e:
            _save(dealer, run, status="failed", stage="failed", finished_at=now(),
                  report={"problem": {"code": "failed", "message": "The load stopped on an error. Send the same file again: rows already stored are not added twice", "type": type(e).__name__}})
            raise
        finally:
            if db is not None:
                db.close()
            shutil.rmtree(Path(folder) / "spill", ignore_errors=True)
    return get(dealer, run)
