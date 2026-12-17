"""The synthetic network generator: exact, repeatable, and honest about its own faults.

numpy is not in .venv, so these skip there. Run them with .venv-scale/bin/python -m pytest, or
run the same checks with .venv-ml/bin/python -m scripts.synth.tekion_network --selfcheck.
"""

import csv
import gzip
import json

import pytest

np = pytest.importorskip("numpy")

from scripts.synth import tekion_network as T

ROWS = 5_000
RATES = {name: 0.04 for name in T.FAULTS}


@pytest.fixture(scope="module")
def network():
    return T.generate(ROWS, seed=7, knobs=RATES)


def test_export_agrees_with_its_answer_key(network):
    assert T.check(network) == []
    assert T.check(T.generate(50_000)) == []


def test_every_fault_and_charge_variant_is_present(network):
    counts = network.meta["counts"]
    assert set(counts["faults"]) == set(T.FAULTS) and all(counts["faults"].values())
    assert all(counts["charge_as_health_variants"].values())
    assert counts["charge_as_health_variants"]["session"] % 3 == 0


def test_the_check_notices_a_wrong_answer_key(network):
    moved = T.Network(**{**vars(network), "manifest": [(n + 1, f, d) for n, f, d in network.manifest]})
    assert T.check(moved)


def test_same_seed_same_export_and_other_seed_differs(network):
    assert T.fingerprint(T.generate(ROWS, 7, RATES)) == T.fingerprint(network)
    assert T.fingerprint(T.generate(ROWS, 8, RATES)) != T.fingerprint(network)


def test_faults_can_be_turned_off_and_unknown_knobs_are_refused():
    clean = T.generate(ROWS, knobs={name: 0 for name in T.FAULTS})
    assert clean.manifest == [] and "synth-test" not in clean.columns["dealerId"]
    assert T.check(clean) == []
    with pytest.raises(ValueError, match="unknown knobs"):
        T.generate(ROWS, knobs={"typo": 1})


def test_truth_never_rises_and_cohort_keys_match_the_cars(network):
    everyone = np.arange(len(network.cars["vin"]))
    path = np.array([T.health_at(network.cars, everyone, d) for d in range(0, T.END + 1, 10)])
    assert (np.diff(path, axis=0) <= 1e-9).all()
    at_end = T.health_at(network.cars, everyone, T.END)
    assert np.allclose(at_end, network.truth["true_health"], atol=0.001)
    c, cohort = network.columns, dict(zip(network.truth["vin"], network.truth["cohort"]))
    for i in np.flatnonzero((c["fuelType"] == "ELECTRIC") & (c["dealerId"] != "synth-test")):
        if c["vin"][i]:
            key = f"{c['make'][i]}|{c['model'][i]}|{c['modelYear'][i]}|{c['packKwh'][i]:g}"
            assert cohort[c["vin"][i]] == key


def test_dashboard_noise_comes_from_the_health_model():
    model = json.loads(T.HEALTH_MODEL.read_text())["reading_model"]
    assert T.reading_model() == (model["bias"], model["noise_sd"])


def test_files_match_the_schema_and_repeat_byte_for_byte(network, tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    paths = T.write(network, tmp_path / "a", "t")
    again = T.write(network, tmp_path / "b", "t")
    assert [p.read_bytes() for p in paths] == [p.read_bytes() for p in again]
    with gzip.open(tmp_path / "a/network_t.csv.gz", "rt") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == ROWS and list(rows[0]) == T.COLUMNS
    assert pq.read_table(tmp_path / "a/network_t.parquet").num_rows == ROWS
    with (tmp_path / "a/network_t.manifest.csv").open() as f:
        for m in csv.DictReader(f):
            if m["fault"] == "missing_vin":
                assert rows[int(m["row_number"]) - 1]["vin"] == ""
    with (tmp_path / "a/network_t.drift.csv").open() as f:
        names = next(csv.reader(f))
    assert "mileageIn" in names and "hvBatterySoh" in names
    assert "odometer" not in names and "batteryHealthPct" not in names
    assert json.loads((tmp_path / "a/network_t.meta.json").read_text())["synthetic"] is True
