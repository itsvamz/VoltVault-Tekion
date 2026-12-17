"""Shared ledger and cohort model: privacy, consent, pooling, fallback and flags off."""

import json
import math
import random
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from apps.api.app import health_model, signing
from apps.api.app.main import app
from apps.api.app.ml import cohort
from apps.api.app.network import contracts, demo, ledger, tables
from apps.api.app.store import engine

A, B, C = "synth-d1", "synth-d2", "synth-d3"
VIN = "SYN00000000000777"
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def network(monkeypatch):
    monkeypatch.setenv("FEATURE_BATTERY_LEDGER", "on")
    monkeypatch.setenv("FEATURE_COHORT_MODEL", "on")
    monkeypatch.setenv("LEDGER_SALT", "test-salt-test-salt")
    if not tables.ready():
        with engine.begin() as c:
            tables.apply(c)
    wipe()
    yield
    wipe()


def wipe():
    for d in (A, B, C, "demo"):
        ledger.revoke(d)


def give(dealer, *readings):
    with tables.writer(dealer) as c:
        return ledger.add(c, dealer, [(VIN, d, h, k, 1) for d, h, k in readings])


def staff(role="manager"):
    c = TestClient(app)
    c.cookies.set("bt_session", signing.sign({"dealer": "demo", "role": role, "expires_at": time.time() + 600}, signing.SESSION_SECRET))
    return c


# ---- Ledger --------------------------------------------------------------------------


def test_readings_follow_the_car_between_consenting_dealers_only():
    assert give(A, ("2025-01-01", 93, "scan_tool")) == 0  # no consent yet
    ledger.grant(A, "manager")
    give(A, ("2025-01-01", 93, "scan_tool"))
    give(A, ("2025-01-01", 93, "scan_tool"))  # twice adds nothing
    assert ledger.timeline(B, VIN) == []  # B has not consented
    ledger.grant(B, "manager")
    assert ledger.timeline(B, VIN) == [{"date": "2025-01-01", "health": 93.0, "source": "scan_tool", "grade": contracts.GRADE["scan_tool"], "synthetic": True}]
    assert ledger.timeline(A, VIN) == []  # its own reading is not "another dealer"
    assert ledger.coverage(B, [VIN, "SYN00000000000778"]) == 1
    ledger.revoke(B)
    assert ledger.timeline(B, VIN) == [] and ledger.coverage(B, [VIN]) is None
    ledger.grant(B, "manager")
    ledger.revoke(A)
    assert ledger.timeline(B, VIN) == []  # what A gave went with its consent


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="row-level security is PostgreSQL only")
def test_the_database_itself_enforces_consent_and_who_writes():
    ledger.grant(A, "manager")
    give(A, ("2025-01-01", 93, "scan_tool"))
    count = text("SELECT count(*) FROM ledger_entry")
    with tables.reader(B) as c:
        assert c.execute(count).scalar() == 0
    ledger.grant(B, "manager")
    with tables.reader(B) as c:
        assert c.execute(count).scalar() == 1
    for sql in ("DELETE FROM ledger_entry", "UPDATE ledger_entry SET health_pct=1", "INSERT INTO ledger_entry SELECT 'x', vin_hash, measured_at, health_pct, source, evidence_grade, contributing_dealer_hash, consent_version, 1 FROM ledger_entry"):
        with pytest.raises(DBAPIError), tables.reader(B) as c:
            c.execute(text(sql))
    with tables.reader(B) as c:  # one dealer cannot read another's consent
        assert [r["dealer_id"] for r in tables.rows(c, "SELECT dealer_id FROM ledger_consent")] == [B]


def test_nothing_about_a_customer_a_price_or_a_dealer_can_reach_the_ledger():
    allowed = {"entry_id", "vin_hash", "measured_at", "health_pct", "source", "evidence_grade", "contributing_dealer_hash", "consent_version", "synthetic"}
    assert set(contracts.LedgerEntry.model_fields) == allowed
    with engine.connect() as c:
        from sqlalchemy import inspect

        assert {x["name"] for x in inspect(c).get_columns("ledger_entry")} == allowed
    good = ledger.entries(A, "v", [(VIN, "2025-01-01", 93, "scan_tool", 1)])[0]
    for extra in ("customerName", "price", "dealer_id", "vin"):
        with pytest.raises(ValidationError):
            contracts.LedgerEntry(**good, **{extra: "x"})
    assert VIN not in json.dumps(good) and A not in json.dumps(good)


def test_the_hash_is_salted_and_stable(monkeypatch):
    first = ledger.vin_hash(VIN)
    assert first == ledger.vin_hash(VIN.lower() + " ") and len(first) == 64
    monkeypatch.setenv("LEDGER_SALT", "another-salt-another")
    assert ledger.vin_hash(VIN) != first
    monkeypatch.setenv("LEDGER_SALT", "short")
    with pytest.raises(RuntimeError):
        ledger.vin_hash(VIN)
    monkeypatch.setenv("LEDGER_SALT", "test-salt-test-salt")


def test_a_demo_reset_turns_sharing_off_and_clears_the_samples():
    demo.seed()
    ledger.grant("demo", "manager")
    demo.reset()
    assert ledger.consent("demo")["active"] is False
    assert ledger.consent("synth-d4")["active"] and not ledger.consent("synth-d6")["active"]
    ledger.grant("demo", "manager")
    assert len(ledger.timeline("demo", "DEMO0000SF0000005")) == 2


def test_the_appraisal_desk_shows_other_dealers_readings_only_after_opting_in():
    demo.seed()
    c = staff()
    url = "/api/battery-network/vehicles/sf-05/ledger"
    before = c.get("/api/vehicles/sf-05").json()
    assert c.get(url).json() == {"consent": False, "readings": []}
    assert c.get("/api/battery-network/consent").json()["active"] is False
    on = c.post("/api/battery-network/consent", json={"share": True}).json()
    assert on["active"] and on["version"] == ledger.CONSENT_VERSION and on["since"]
    seen = c.get(url).json()["readings"]
    assert [set(r) for r in seen] == [{"date", "health", "source", "grade", "synthetic"}] * 2 and "synth-d" not in json.dumps(seen)
    assert c.get("/api/battery-network/vehicles/sf-05/estimate").json()["shared_readings"] == 2
    assert c.get("/api/battery-network/vehicles/sf-05/estimate").json()["synthetic"] is True
    assert c.get("/api/vehicles/sf-05").json() == before  # the estimate and the offer do not move
    assert c.post("/api/battery-network/consent", json={"share": False}).json()["active"] is False
    assert c.get(url).json()["readings"] == []


def test_roles_and_flags(monkeypatch):
    sales = staff("sales")
    for path in ("consent", "overview", "vehicles/sf-05/ledger", "vehicles/sf-05/estimate"):
        assert sales.get("/api/battery-network/" + path).status_code == 403
    assert staff("technician").post("/api/battery-network/consent", json={"share": True}).status_code == 403
    monkeypatch.delenv("FEATURE_BATTERY_LEDGER")
    monkeypatch.delenv("FEATURE_COHORT_MODEL")
    for path in ("consent", "overview", "vehicles/sf-05/ledger", "vehicles/sf-05/estimate"):
        assert staff().get("/api/battery-network/" + path).status_code == 404


# ---- Cohort model --------------------------------------------------------------------

CAR = {"make": "M", "model": "X", "year": 2021, "kwh": 64, "km_per_year": 15000}


def fleet(n, rate=1.2, seed=1, model="X", readings=2):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        own = rng.gauss(rate, 0.3) + cohort.distance_loss(15000)
        out.append(dict(CAR, model=model, true=own, readings=[(a, cohort.start_of(64) - own * a + rng.gauss(0, 1.0), "scan_tool") for a in (3.0, 4.0)[:readings]]))
    return out


def test_weight_is_zero_with_no_readings_and_goes_to_one():
    start = cohort.start_of(64)
    assert cohort.pool(*cohort.own_rate([], start), 1.6, 0.5) == (1.6, 0.0, 0.5)
    weights = []
    for n in (1, 5, 50, 5000):
        rate, precision = cohort.own_rate([(4.0, start - 3.0 * 4, "scan_tool")] * n, start)
        pooled, w, sd = cohort.pool(rate, precision, 1.6, 0.5)
        assert 1.6 < pooled <= 3.0 and sd < 0.5
        weights.append(w)
    assert weights == sorted(weights) and weights[-1] > 0.999
    _, lab, _ = cohort.pool(*cohort.own_rate([(4.0, 90, "lab_test")], start), 1.6, 0.5)
    _, dash, _ = cohort.pool(*cohort.own_rate([(4.0, 90, "dashboard")], start), 1.6, 0.5)
    assert lab > dash  # a better tool counts for more


def test_small_groups_fall_back_to_the_make_then_to_model_h():
    p = cohort.fit(fleet(40) + fleet(29, model="Y"))
    assert cohort.lookup(p, "M", "X", 2021, 64)[0] == "cohort"
    assert cohort.lookup(p, "M", "Y", 2021, 64)[0] == "make"
    assert cohort.lookup(p, "Other", "X", 2021, 64) == ("global", None)
    assert cohort.lookup(cohort.fit(fleet(29)), "M", "X", 2021, 64) == ("global", None)
    assert abs(p["cohorts"]["M|X|2021|64"]["rate"] - 1.2) < 0.2


def test_conformal_ranges_cover_cars_they_have_not_seen():
    cars = fleet(1500, seed=3)
    p = cohort.fit(cars[:500])

    def cases(group):
        return [(dict(c, readings=c["readings"][:1]), 5.0, cohort.start_of(64) - c["true"] * 5.0 + random.Random(i).gauss(0, 0.5), "lab_test") for i, c in enumerate(group)]

    cohort.calibrate(p, cases(cars[500:1000]))
    hit = [(lambda q: q["low"] <= h <= q["high"])(cohort.predict(p, c, a)) for c, a, h, _ in cases(cars[1000:])]
    assert p["calibration_cars"] == 500 and 0.74 <= sum(hit) / len(hit) <= 0.86
    assert cohort.conformal_factor([3, 1, 2], 0.2) == 3


def test_a_demo_car_without_a_cohort_uses_model_h_and_says_so():
    v = staff().get("/api/vehicles/sf-05").json()
    e = staff().get("/api/battery-network/vehicles/sf-05/estimate").json()
    assert e["status"] == "ready" and e["level"] == "global" and e["synthetic"] is False
    assert e["cars"] == health_model.model()["split"]["train"] and e["interval"][0] < e["estimate"] < e["interval"][1]
    assert 0 < e["own_weight"] < 1 and e["shared_readings"] == 0
    assert v["assessment"]["interval"] and math.isfinite(e["annual_loss"])


def test_the_trained_file_is_labelled_and_the_page_figures_are_current():
    from scripts.ml.export_network_page import OUT, build

    p = cohort.load()
    assert p["synthetic"] is True and "synthetic" in p["version"] and all(k.startswith("Make ") for k in p["makes"])
    assert json.loads(OUT.read_text()) == build()
    o = staff().get("/api/battery-network/overview").json()
    assert o["harness"]["synthetic"] and len(o["cohorts"]) == 6 and all(c["cars"] >= 30 for c in o["cohorts"])
    assert o["learning_curve"]["points"][-1]["cars"] == 1645
    for c in o["cohorts"]:
        assert all(x["low"] <= x["mean"] <= x["high"] for x in c["curve"])


def test_the_trainer_refuses_real_dealers():
    from scripts.ml.train_cohort import synthetic_only

    assert synthetic_only({"a": {"synthetic": True}}) and not synthetic_only({"a": {"synthetic": True}, "b": {"synthetic": False}})


def test_the_main_function_stays_small():
    """DuckDB and boto3 belong to deploy/ingest only (CLAUDE.md rule 11), and the website has one
    Python function: a second one with other requirements makes the Vercel deployment fail."""
    main = "\n".join(x.split("#")[0] for x in (ROOT / "api/requirements.txt").read_text().lower().splitlines())
    assert "duckdb" not in main and "pandas" not in main and "numpy" not in main
    assert "duckdb" in (ROOT / "deploy/ingest/requirements.txt").read_text()
    rewrites = json.loads((ROOT / "vercel.json").read_text())["rewrites"]
    assert [r["destination"] for r in rewrites] == ["/api/index.py", "/index.html"]
    assert [p.name for p in (ROOT / "api").rglob("*.py")] == ["index.py"] and len(list((ROOT / "api").rglob("requirements.txt"))) == 1
    import subprocess
    import sys

    code = "import sys; from apps.api.app import main; bad={'numpy','pandas'} & set(sys.modules); sys.exit(str(bad) if bad else 0)"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={"PATH": "/usr/bin", "DATABASE_URL": "sqlite://"}, capture_output=True).returncode == 0


# ---- A dealer leaves -------------------------------------------------------------------


@pytest.mark.parametrize("job", ["everything", "tekion_data"])
def test_a_leaving_dealer_takes_its_shared_readings_and_files_with_it(monkeypatch, tmp_path, job):
    from apps.api.app.network import forget, storage
    from apps.api.app.platform import deletion, governance

    monkeypatch.setenv("NETWORK_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("OBJECT_STORE_URL", str(tmp_path / "archive"))
    for k in storage.SETTINGS:
        monkeypatch.delenv(k, raising=False)
    sha = "ab" * 32
    for d in (A, B):
        ledger.grant(d, "manager")
        give(d, ("2025-01-01", 93, "scan_tool"))
        with tables.writer(d) as c:
            c.execute(text("INSERT INTO ingest_run (run_id, dealer_id, object_key, filename, status, stage, started_at, file_sha256) VALUES (:r, :d, 'k', 'f', 'stopped', 'stopped', 'x', :s)"),
                      {"r": "leave-" + d, "d": d, "s": sha if d == A else "cd" * 32})
    file = tmp_path / "one"
    file.write_text("x")
    mine = [f"uploads/{A}/e.csv", f"clean/repair_orders/dealer={A}/month=2025-01/x.parquet", f"clean/rejected/{sha[:16]}.parquet"]
    theirs = [f"uploads/{B}/e.csv", f"clean/rejected/{'cd' * 8}.parquet"]
    for key in mine + theirs:
        storage.Local().put(key, file)
    before = forget.count(B)
    assert forget.count(A)["ledger_entry"] == forget.count(A)["ingest_run"] == 1 and forget.files(A) == 3

    monkeypatch.setenv("FEATURE_BATTERY_LEDGER", "off")  # switching it off does not keep the data
    if job == "everything":
        receipt = deletion.run(A, "test")
        assert receipt["counts"]["export_files"] == 3 and forget.files(A) == 0
    else:
        receipt = governance.delete_dealer(A, "test")
    assert receipt["counts"]["ledger_entry"] == receipt["counts"]["ledger_consent"] == 1
    assert not any(forget.count(A).values())
    assert forget.count(B) == before and forget.files(B) == 2
    with tables.writer(B) as c:
        c.execute(text("DELETE FROM ingest_run WHERE dealer_id=:d"), {"d": B})
