"""Deletion, retention and backups (FULL_PLAN step 12). Every dealer, car and photo is synthetic.
The bucket is a fake that checks signatures; the last tests use a real S3 server when
B2_TEST_ENDPOINT names one (docs/semifinal/DEPLOY.md)."""

import io
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from apps.api.app import main, store
from apps.api.app.adapters import objects, tekion
from apps.api.app.platform import archive, backup, deletion, governance, retention, schema, worker
from apps.api.app.store import engine, get
from apps.api.tests.test_photos import KEY, SECRET, Bucket
from scripts.sandbox import generate as gen

postgres = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="needs PostgreSQL")


class VersionedBucket(Bucket):
    """As Backblaze: a plain delete hides an object, and only deleting each version removes it."""

    def __call__(self, request):
        path, query = request.url.path, parse_qs(urlsplit(str(request.url)).query, keep_blank_values=True)
        if not query:
            answer = super().__call__(request)
            if request.method == "PUT" and answer.status_code == 200:
                self.held = {**getattr(self, "held", {}), (path, uuid.uuid4().hex): request.content}
            return answer
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down")
        at = datetime.strptime(request.headers["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if request.headers["authorization"] != objects.signed_headers(request.method, str(request.url), request.content, KEY, SECRET, "us-west-004", at)["authorization"]:
            return httpx.Response(403)
        held = getattr(self, "held", {})
        if request.method == "DELETE":
            self.held = {k: v for k, v in held.items() if k != (path, query["versionId"][0])}
            if not any(k == path for k, _ in self.held):
                self.kept.pop(path, None)
            return httpx.Response(204)
        found = sorted((k, v, b) for (k, v), b in held.items() if k.startswith("/private/" + query["prefix"][0]))
        after = (query["key-marker"][0], query["version-id-marker"][0]) if "key-marker" in query else None
        found = [f for f in found if after is None or (f[0][9:], f[1]) > after]
        page, more = found[:2], len(found) > 2  # small pages, so paging is tested
        items = "".join(f"<Version><Key>{k[9:]}</Key><VersionId>{v}</VersionId><Size>{len(b)}</Size></Version>" for k, v, b in page)
        marks = f"<NextKeyMarker>{page[-1][0][9:]}</NextKeyMarker><NextVersionIdMarker>{page[-1][1]}</NextVersionIdMarker>" if more else ""
        return httpx.Response(200, text=f'<ListVersionsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>{str(more).lower()}</IsTruncated>{marks}{items}</ListVersionsResult>')


@pytest.fixture
def bucket(monkeypatch):
    fake = VersionedBucket()
    for name, value in (("B2_ENDPOINT", "https://s3.us-west-004.backblazeb2.com"), ("B2_BUCKET", "private"), ("B2_KEY_ID", KEY), ("B2_APPLICATION_KEY", SECRET), ("B2_PHOTOS", "on")):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(objects, "_client", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    return fake


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch, tmp_path):
    for k in ("ANTHROPIC_API_KEY", "AI_BASE_URL", "AI_CHAT_MODEL", "AI_VISION_MODEL", "LANGSMITH_TRACING", "RETENTION", "BACKUPS", "ICEBERG_CATALOG_URI"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OBJECT_STORE_URL", str(tmp_path))


def staff(dealer):
    c = TestClient(main.app)
    c.cookies.set("bt_session", main._sign_session({"dealer": dealer, "role": "manager", "expires_at": time.time() + 3600}))
    return c


def events(dealer):
    return next(d for d in gen.generate(dealers=[(dealer, "Synthetic", "America/Chicago")])["dealers"])["events"]


def a_dealer(photo=True):
    """A dealer with something in every place: events, records, a photo, an agent run, a report
    link, the archive, and pooled-training consent."""
    from apps.api.app.platform import dealers, receiver

    d = "leaver-" + uuid.uuid4().hex[:8]
    dealers.connect(d)
    with engine.begin() as c:
        for e in events(d):
            receiver.ingest(c, d, "apc", e["eventId"], e["eventType"], e["occurredAt"], {"data": e["data"], "synthetic": True})
    assert worker.drain(d)["processed"] > 20
    governance.grant(d, "pooled_training", "2026-12-01")
    client = staff(d)
    raw = io.BytesIO()
    Image.new("RGB", (30, 20), tuple(uuid.uuid4().bytes[:3])).save(raw, "PNG")
    if photo:
        assert client.post("/api/uploads", files={"file": ("p.png", raw.getvalue(), "image/png")}).status_code == 200
    with Session(engine) as s:
        v = dict(get(s, "vehicle", "sf-01"), id="car-" + d)
        store.put(s, "vehicle", v["id"], dict(v, vin="1G1FY6S00N4" + uuid.uuid4().hex[:6].upper().replace("I", "1").replace("O", "0")), d)
        for r in [r for r in store.all_records(s, "reading") if r["vehicle"] == "sf-01"]:
            store.put(s, "reading", r["id"], dict(r, vehicle=v["id"]), d)
        s.commit()
    assert client.post(f"/api/vehicles/{v['id']}/agent-appraisals").json()["status"] == "awaiting_approval"
    report = client.post(f"/api/vehicles/{v['id']}/reports").json()
    assert client.post(f"/api/reports/{report['id']}/publish").status_code == 200
    archive.copy_day(d, str(datetime.now(timezone.utc).date()))
    return d


PLACES = ("records", "public_tokens", "agent_runs", "agent_steps", "agent_checkpoints", "raw_events", "vehicles", "data_consent", "platform_dealers", "archive_files")


def test_one_job_removes_a_dealer_everywhere_and_nobody_else(bucket):
    leaver, stays = a_dealer(), a_dealer()
    before, other = deletion.count(leaver), deletion.count(stays)
    assert [p for p in (*PLACES, "photos_in_bucket") if not before[p]] == []
    receipt = deletion.run(leaver, "the dealer principal")
    assert not any(deletion.count(leaver).values())
    assert deletion.count(stays) == other
    assert receipt["counts"]["agent_runs"] == receipt["counts"]["photos_in_bucket"] == receipt["counts"]["archive_files"] == 1
    assert receipt["counts"]["agent_checkpoints"] == before["agent_checkpoints"]
    assert receipt["retrain"] == ["H", "L", "P", "calibration"]
    assert len([m for m in governance.retrain_marks() if m["dealer_id"] == leaver]) == 4
    with engine.connect() as c:
        kept = json.loads(c.execute(text("SELECT counts FROM platform_deletions WHERE dealer_id=:d"), {"d": leaver}).scalar_one())
    assert kept["counts"] == receipt["counts"] and kept["iceberg"] == "not in use"
    assert TestClient(main.app).get("/api/health").status_code == 200
    with pytest.raises(deletion.NotDone, match="Nothing is stored"):
        deletion.run(leaver, "again")


def test_every_version_of_a_photo_goes(bucket):
    for body in (b"first", b"second", b"third"):
        objects.put("photos/x/a.jpg", body, "image/jpeg")
    objects.put("photos/y/b.jpg", b"other", "image/jpeg")
    assert len(objects.versions("photos/x/")) == 3
    assert objects.delete("photos/x/") == 1
    assert objects.versions("photos/x/") == [] and len(objects.versions("")) == 1


def test_nothing_goes_from_the_database_when_storage_is_down(bucket, monkeypatch):
    d = a_dealer()
    before = deletion.count(d)
    real = objects.delete
    monkeypatch.setattr(objects, "delete", lambda prefix: (_ for _ in ()).throw(objects.Unavailable("the bucket could not be reached")))
    with pytest.raises(deletion.NotDone, match="database was not touched"):
        deletion.run(d, "x")
    assert deletion.count(d) == before
    monkeypatch.setattr(objects, "delete", real)
    monkeypatch.delenv("B2_BUCKET")
    with pytest.raises(deletion.NotDone, match="B2_ settings are missing"):
        deletion.run(d, "x")
    monkeypatch.setenv("B2_BUCKET", "private")
    assert deletion.run(d, "x")["counts"]["photos_in_bucket"] == 1


def test_the_archive_can_live_in_the_private_bucket(bucket, monkeypatch):
    monkeypatch.setenv("OBJECT_STORE_URL", "b2://archive")
    d = a_dealer(photo=False)
    assert archive.files(d) == 1
    deletion.run(d, "x")
    assert archive.files(d) == 0 and objects.versions("archive/") == []


def test_the_iceberg_copy_and_its_old_files_go(tmp_path):
    pytest.importorskip("pyiceberg")
    from pyiceberg.catalog.sql import SqlCatalog

    from scripts.platform import lakehouse_export as lake

    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}/w")
    cat.create_namespace_if_not_exists(lake.NAMESPACE)

    def rows(dealer, n):
        return [lake.to_row({"id": f"{dealer}-{i}", "dealer_id": dealer, "source": "apc", "event_id": str(i), "type": "x", "occurred_at": "2026-12-01T00:00:00+00:00", "received_at": "2026-12-01T00:00:00+00:00", "payload": "{}", "status": "done"}) for i in range(n)]

    for _ in range(2):  # the second export leaves old files behind
        lake.export(rows("leaver", 3) + rows("stays", 2), cat)
    held = lambda dealer: list((tmp_path / "w").rglob(f"*dealer_id={dealer}/**/*.parquet"))  # noqa: E731
    assert len(held("leaver")) == 2
    assert lake.delete_dealer("leaver", cat)["rows"] == 3
    assert held("leaver") == [] and lake.count_dealer("leaver", cat) == 0
    assert lake.count_dealer("stays", cat) == 2 and len(held("stays")) == 1
    assert lake.delete_dealer("leaver", cat) == {"rows": 0, "files": 0}


# --- retention -------------------------------------------------------------------------------


def old_events(dealer, days, status="done"):
    from apps.api.app.platform import dealers

    dealers.connect(dealer)
    with schema.scoped(dealer) as c:
        for i, ago in enumerate(days):
            at = (datetime.now(timezone.utc) - timedelta(days=ago)).isoformat()
            c.execute(text("INSERT INTO raw_events (id, dealer_id, source, event_id, type, received_at, payload, status) VALUES (:i, :d, 'apc', :i, 'x', :t, '{\"synthetic\": true}', :s)"), {"i": f"{dealer}-{i}", "d": dealer, "t": at, "s": status})


def test_retention_is_off_by_default_and_needs_an_archive(monkeypatch):
    assert retention.run() is None
    monkeypatch.setenv("RETENTION", "on")
    monkeypatch.delenv("OBJECT_STORE_URL")
    with pytest.raises(RuntimeError, match="OBJECT_STORE_URL"):
        retention.run()


def test_old_events_are_archived_then_deleted_and_a_second_run_keeps_the_archive(monkeypatch):
    monkeypatch.setenv("RETENTION", "on")
    d = "keep-" + uuid.uuid4().hex[:8]
    old_events(d, [200, 200, 100, 89, 1])
    assert retention.run()["raw_events"][d] == 3
    assert archive.files(d) == 2
    day = str((datetime.now(timezone.utc) - timedelta(days=200)).date())
    body = archive._read(f"raw_events/dealer={d}/date={day}.jsonl")
    assert len(body.splitlines()) == 2
    assert d not in retention.run()["raw_events"]
    assert archive._read(f"raw_events/dealer={d}/date={day}.jsonl") == body
    with schema.scoped(d, write=False) as c:
        assert c.execute(text("SELECT COUNT(*) FROM raw_events WHERE dealer_id=:d"), {"d": d}).scalar() == 2
    schema.purge(d)


def test_a_waiting_event_or_a_bad_archive_keeps_the_day(monkeypatch):
    d = "keep-" + uuid.uuid4().hex[:8]
    old_events(d, [120], status="pending")
    before = datetime.now(timezone.utc) - timedelta(days=90)
    assert retention.raw_events(d, before) == 0
    schema.purge(d)
    old_events(d, [120])
    monkeypatch.setattr(archive, "_read", lambda key: "")
    with pytest.raises(RuntimeError, match="does not hold every event"):
        retention.raw_events(d, before)
    with schema.scoped(d, write=False) as c:
        assert c.execute(text("SELECT COUNT(*) FROM raw_events WHERE dealer_id=:d"), {"d": d}).scalar() == 1
    schema.purge(d)


def test_access_logs_go_after_a_year():
    d = "keep-" + uuid.uuid4().hex[:8]
    with Session(engine) as s:
        for id, ago in (("old", 400), ("new", 300)):
            store.put(s, "access_log", id, {"id": id, "at": (datetime.now(timezone.utc) - timedelta(days=ago)).isoformat()}, d)
        s.commit()
    assert retention.access_log(d, datetime.now(timezone.utc) - timedelta(days=365)) == 1
    with Session(engine) as s:
        assert [r["id"] for r in store.all_records(s, "access_log", d)] == ["new"]
        store.delete_all(s, d)
        s.commit()


# --- backups ---------------------------------------------------------------------------------


def test_a_backup_cannot_be_read_changed_or_cut():
    pytest.importorskip("cryptography")
    key, data = b"k" * 32, os.urandom(3 * backup.CHUNK + 5)
    sealed = backup.encrypt(data, key)
    assert backup.decrypt(sealed, key) == data and data[:64] not in sealed
    assert backup.decrypt(backup.encrypt(b"", key), key) == b""
    size, head = backup.CHUNK + 16, len(backup.MAGIC) + 8
    swapped = sealed[:head] + sealed[head + size:head + 2 * size] + sealed[head:head + size] + sealed[head + 2 * size:]
    for bad in (sealed[:-1], sealed[:head + 2 * size], swapped, sealed[:head + 9] + b"\0" + sealed[head + 10:]):
        with pytest.raises(backup.Failed):
            backup.decrypt(bad, key)
    with pytest.raises(backup.Failed, match="BACKUP_KEY"):
        backup.decrypt(sealed, b"x" * 32)


def test_backups_are_off_by_default_and_old_ones_go(bucket, monkeypatch):
    pytest.importorskip("cryptography")
    assert backup.nightly("postgresql://u:p@h/db") is None and bucket.requests == []
    monkeypatch.setenv("BACKUPS", "on")
    with pytest.raises(backup.Failed, match="64 hex"):
        backup.nightly("postgresql://u:p@h/db")
    monkeypatch.setenv("BACKUP_KEY", "ab" * 32)
    monkeypatch.setattr(backup, "_postgres", lambda tool, url, arguments, stdout: stdout.write(b"a dump"))
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    for days in (0, 10, 45):
        made = backup.nightly("postgresql://u:p@h/db", start + timedelta(days=days))
    assert made["removed"] == 2 and backup.names() == [made["backup"]]
    assert backup.last_expires() == "2026-12-16"
    monkeypatch.setenv("B2_MAX_BYTES", "10")
    with pytest.raises(backup.Failed, match="limit"):
        backup.nightly("postgresql://u:p@h/db")
    assert backup.names() == [made["backup"]]


def test_a_failed_dump_is_never_uploaded_and_shows_no_password(bucket, monkeypatch):
    for name, value in (("BACKUPS", "on"), ("BACKUP_KEY", "ab" * 32), ("PG_DUMP", "sh -c 'echo no such host $PGPASSWORD_X >&2; exit 1' --")):
        monkeypatch.setenv(name, value)
    with pytest.raises(backup.Failed, match="pg_dump failed") as e:
        backup.nightly("postgresql://u:topsecret@h/db")
    assert "topsecret" not in str(e.value) and objects.versions("") == []


# --- Vamika's fields -----------------------------------------------


def test_the_payload_has_uncapped_and_replacement_only_when_the_price_has_them():
    v = dict(vin="V", stock="S", year=2022, make="M", model="X", miles=1, base=20000)
    detail = {"assessment": {}, "policy": {"version": 1}, "recommendation": {"adjustment": -500}}
    assert not {"uncapped", "replacement"} & set(tekion.appraisal_payload(v, detail, "d", "t")["appraisal"])
    risk = {"chance": 0.04, "amount": -120}
    detail["recommendation"] = {"uncapped": [-900, -300], "pricing": {"replacement": risk}}
    out = tekion.appraisal_payload(v, detail, "d", "t")["appraisal"]
    assert out["uncapped"] == [-900, -300] and out["replacement"] == risk


def test_stored_records_keep_the_new_model_fields():
    from apps.api.app import core_schema, predict

    with Session(engine) as s:
        outputs, _ = predict.predictions(s, get(s, "vehicle", "sf-03"), {"dealer": "demo", "role": "manager"})
    by = {o["model"]: o for o in outputs}
    assert "needs_measured_test" in by["H"]["extra"] and "chances" in by["L"]["extra"] and {"uncapped", "pricing"} <= set(by["P"]["extra"])
    prediction = {"id": "p", "vehicle": "v", **by["L"]}
    decision = {"id": "d", "vehicle": "v", "recommendation": {"uncapped": [-900, -300], "pricing": {"replacement": {"chance": 0.04}}}, "forecast": {"chances": [0.1], "needs_measured_test": True}}
    for kind, record in (("prediction", prediction), ("decision", decision)):
        columns, rest = core_schema.split(kind, record)
        stored = json.loads(json.dumps(rest))
        for field in ("extra",) if kind == "prediction" else ("recommendation", "forecast"):
            if field not in columns:
                assert stored[field] == record[field]


# --- a real S3 server and a real restore ---------------------------------------------------------


@pytest.mark.skipif(not os.getenv("B2_TEST_ENDPOINT"), reason="needs an S3 server in B2_TEST_ENDPOINT")
def test_deletion_on_a_real_s3_server(monkeypatch):
    for name in ("ENDPOINT", "BUCKET", "KEY_ID", "APPLICATION_KEY"):
        monkeypatch.setenv("B2_" + name, os.environ["B2_TEST_" + name])
    monkeypatch.setenv("B2_PHOTOS", "on")
    monkeypatch.setenv("OBJECT_STORE_URL", "b2://archive-test")
    d = a_dealer()
    assert deletion.count(d)["photos_in_bucket"] == deletion.count(d)["archive_files"] == 1
    assert deletion.run(d, "x")["counts"]["photos_in_bucket"] == 1
    assert objects.versions(deletion.files.object_prefix(d)) == [] and archive.files(d) == 0


@postgres
@pytest.mark.skipif(not (os.getenv("B2_TEST_ENDPOINT") and os.getenv("PG_DUMP")), reason="needs B2_TEST_ENDPOINT, PG_DUMP and PG_RESTORE")
def test_a_backup_restores_into_a_fresh_database(monkeypatch):
    for name in ("ENDPOINT", "BUCKET", "KEY_ID", "APPLICATION_KEY"):
        monkeypatch.setenv("B2_" + name, os.environ["B2_TEST_" + name])
    monkeypatch.setenv("BACKUPS", "on")
    monkeypatch.setenv("BACKUP_KEY", os.urandom(32).hex())
    admin = create_engine(engine.url.set(query={}), isolation_level="AUTOCOMMIT")
    name = "restore_test_" + uuid.uuid4().hex[:8]
    address = lambda db: engine.url.set(database=db, query={}).render_as_string(hide_password=False)  # noqa: E731
    with admin.connect() as c:
        for db in (name + "_from", name + "_to"):
            c.execute(text(f'CREATE DATABASE "{db}"'))
    try:
        source = create_engine(address(name + "_from"))
        with source.begin() as c:
            c.execute(text("CREATE TABLE records (id text)"))
            c.execute(text("INSERT INTO records VALUES ('a'), ('é')"))
        source.dispose()
        made = backup.nightly(address(name + "_from"))
        assert backup.restore(made["backup"], address(name + "_to")) == {"restored": made["backup"], "records": 2}
        with pytest.raises(backup.Failed, match="not empty"):
            backup.restore(made["backup"], address(name + "_to"))
        objects.delete(made["backup"])
    finally:
        with admin.connect() as c:
            for db in (name + "_from", name + "_to"):
                c.execute(text(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)'))
        admin.dispose()
