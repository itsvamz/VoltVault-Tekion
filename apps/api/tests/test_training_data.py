"""Training data platform (data plan step 2): loader, row rules, file storage, dataset versions."""

import json
import os
import zipfile
from datetime import date
from pathlib import Path

import pytest

from apps.api.app import realworld
from scripts import train_health_model as T
from scripts.ml import datasets, db, pipeline, storage
from scripts.ml.rows import HealthTest
from scripts.ml.sources import rwth
from scripts.ml.sources import zenodo as Z

ROOT = Path(__file__).resolve().parents[3]
SHEET = """<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>
<row r="2"><c r="A2"><v>45874</v></c><c r="B2" t="s"><v>2</v></c></row>
</sheetData></worksheet>"""
STRINGS = """<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<si><t>date_of_test</t></si><si><t>typ_pohonu</t></si><si><t>BEV</t></si></sst>"""
CAR = {  # made-up values in the file's format
    "date_of_test": "45874", "odo_km": "41000", "rok_registrace": "2021", "Aviloo_SoH": "93.5", "BMS_SoH": "95",
    "typ_pohonu": "BEV", "stáří_vozidla_k_datu_testu_ve_dnech": "1500", "baterka_BEV": "60 - 79 kWh", "baterka_PHEV": "999999",
}


def test_reads_a_minimal_workbook(tmp_path):
    path = tmp_path / "t.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", SHEET)
        z.writestr("xl/sharedStrings.xml", STRINGS)
    columns, rows = Z.read_rows(path)
    assert columns == ["date_of_test", "typ_pohonu"]
    assert rows == [{"date_of_test": "45874", "typ_pohonu": "BEV"}]
    assert Z.excel_date(rows[0]["date_of_test"]) == date(2025, 8, 5)


def test_a_changed_original_is_refused(tmp_path):
    path = tmp_path / "t.xlsx"
    path.write_bytes(b"not the published file")
    with pytest.raises(SystemExit, match="not the published file"):
        Z.original(path)


def test_missing_codes_become_missing_values():
    r = Z.convert(0, {**CAR, "BMS_SoH": "999999", "odo_km": "0"})
    assert r["bms_health"] is None and r["odometer_km"] is None
    assert HealthTest.model_validate(r).measured_health == 93.5


@pytest.mark.skipif(not Z.RAW.exists(), reason="original file not downloaded (data/raw is gitignored)")
def test_the_loader_gives_the_cars_the_model_in_use_learned_from():
    _, rows = Z.rows()
    assert len(rows) == 3171
    bev = [r for r in rows if r["powertrain"] == "BEV"]
    assert len(bev) == 2742
    known = json.loads((ROOT / "apps/api/tests/fixtures/zenodo_first_300.json").read_text())["rows"]
    assert T.as_rows(bev[:300]) == known


def test_a_bms_value_cannot_be_a_label_and_rejects_hide_the_value():
    good, bad = pipeline.validate("health_test", [
        Z.convert(0, CAR),
        {**Z.convert(1, CAR), "measured_method": "bms_estimate"},
        {**Z.convert(2, CAR), "measured_health": 912.75},
    ])
    assert [r.source_ref for r in good] == ["row-1"]
    assert [ref for ref, _ in bad] == ["row-2", "row-3"]
    assert "measured_method" in bad[0][1] and "912" not in bad[1][1]


def test_originals_are_filed_by_checksum_and_damage_is_found(tmp_path):
    source = tmp_path / "a.csv"
    source.write_text("x\n1\n")
    place = storage.Folder(tmp_path / "store")
    filed = storage.save("s", source, "a.csv", to=place)
    assert filed["object_key"] == f"raw/s/{filed['sha256']}/a.csv"
    assert storage.save("s", source, "a.csv", to=place) == filed
    assert storage.fetch(filed, tmp_path / "copy", of=place).read_text() == "x\n1\n"
    (tmp_path / "store" / filed["object_key"]).write_text("changed")
    with pytest.raises(storage.Damaged):
        storage.fetch(filed, tmp_path / "copy2", of=place)
    with pytest.raises(ValueError):
        storage.key("s", "0", "../a.csv")


def test_uploads_stop_before_the_free_limit(tmp_path):
    class Client:
        uploaded = False

        def get_paginator(self, _):
            return self

        def paginate(self, **_):
            return [{"Contents": [{"Size": storage.MAX_BYTES}]}]

        def upload_file(self, *_):
            self.uploaded = True

    path = tmp_path / "a"
    path.write_text("x")
    client = Client()
    with pytest.raises(storage.Full):
        storage.S3("s3://bucket", client).upload(path, "k")
    assert not client.uploaded


def test_training_database_is_postgres_and_never_the_apps(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://a:b@host/app")
    assert db.url("postgres://a:b@host/ml").database == "ml"
    with pytest.raises(SystemExit, match="app's database"):
        db.url("postgresql://other:x@host:5432/app")
    with pytest.raises(SystemExit, match="PostgreSQL"):
        db.url("sqlite:///x.db")


def test_the_split_is_the_models_split_and_order_changes_the_checksum():
    train, cal, test = T.split(list(range(50)))
    got = datasets.splits(50, "health")
    assert [[i for i, s in enumerate(got) if s == n] for n in ("train", "calibration", "test")] == [sorted(train), sorted(cal), sorted(test)]
    a, b = (0, "train", "s", "row-1", "x"), (1, "test", "s", "row-2", "y")
    assert datasets.checksum([a, b]) == datasets.checksum([a, b]) != datasets.checksum([b, a])


@pytest.mark.skipif(not os.getenv("ML_TEST_DATABASE_URL"), reason="needs a throwaway PostgreSQL in ML_TEST_DATABASE_URL")
def test_rows_versions_and_withdrawal_on_postgres(monkeypatch):
    """Rolled back at the end, so nothing stays. Never point this at the real training database."""
    from sqlalchemy import text

    monkeypatch.setenv("ML_DATABASE_URL", os.environ["ML_TEST_DATABASE_URL"])
    monkeypatch.setitem(datasets.SPECS, "probe", {"table": "health_test", "split": "train", "needs": datasets.CAR, "where": {"source": "probe"}})
    db.migrate()

    def rows(health):
        good, bad = pipeline.validate("health_test", [{**Z.convert(i, {**CAR, "Aviloo_SoH": h}), "source": "probe"} for i, h in enumerate(health)])
        assert not bad
        return good

    with db.engine().connect() as c:
        t = c.begin()
        raw = pipeline.record_original(c, {**Z.SOURCE, "id": "probe"}, {"source": "probe", "name": "a", "object_key": "raw/probe/a", "sha256": "0" * 64, "bytes": 1}, "u")
        assert pipeline.write(c, "probe", "health_test", rows(["90", "91"]), [], raw) == 2
        assert pipeline.write(c, "probe", "health_test", rows(["90", "91"]), [], raw) == 0
        first, n, new = datasets.build(c, "probe")
        assert (n, new) == (2, True) and datasets.build(c, "probe") == (first, 2, False)
        # A corrected value is a new row and a new version; the old version keeps its rows.
        assert pipeline.write(c, "probe", "health_test", rows(["90", "92"]), [], raw) == 1
        second, _, _ = datasets.build(c, "probe")
        assert second != first
        # The source goes back to the old value: the same first version again.
        assert pipeline.write(c, "probe", "health_test", rows(["90", "91"]), [], raw) == 0
        assert datasets.build(c, "probe")[0] == first
        c.execute(text("DELETE FROM ml.health_test WHERE source = 'probe' AND measured_health = 92"))
        state = dict(c.execute(text("SELECT id, status FROM ml.dataset_version WHERE name = 'probe'")).all())
        assert state == {first: "ready", second: "withdrawn"}
        t.rollback()


# --- readers: every training script reads a dataset version --------------------------------------


def test_the_real_car_checks_in_the_app_match_the_settings_they_were_built_with():
    """A change to the fleet prior or a reading's allowance needs scripts.ml.build_realworld again."""
    stored = json.loads(realworld.DATA.read_text())
    assert stored["inputs"] == json.loads(json.dumps(realworld.inputs()))
    shipped = json.loads((ROOT / "apps/api/app/data/health_model.json").read_text())
    assert stored["dataset_version"] == shipped["dataset_version"]


def test_no_training_script_reads_a_local_dataset():
    for path in [ROOT / "scripts/train_health_model.py", *sorted((ROOT / "scripts/ml").glob("*.py"))]:
        if path.name != "build_trajectories.py":  # it makes the RWTH table from the hand-downloaded archive
            text = path.read_text()
            for name in ("used_ev_soh", "trajectories.csv", "service_tests.json\"", "openpyxl", "read_csv("):
                assert name not in text or (path.name, name) == ("export_service_tests.py", "service_tests.json\""), (path.name, name)


def test_rwth_rows_keep_order_usage_and_their_own_basis():
    table, found = rwth.rows()
    good, bad = pipeline.validate(table, found)
    assert (len(good), bad) == (27, [])
    assert {r.health_basis for r in good} == {"best_tested_pack"} and {r.measured_method for r in good} == {"measured_capacity"}
    assert len({r.car_key for r in good}) == 9 and good[0].extra["usage"]["km_per_year"] > 0


@pytest.mark.skipif(not os.getenv("ML_DATABASE_URL"), reason="needs the training database (ML_DATABASE_URL)")
def test_the_stored_real_car_checks_are_rebuilt_exactly():
    from scripts.ml import build_realworld

    assert json.loads(json.dumps(build_realworld.build(T.load()))) == json.loads(realworld.DATA.read_text())
