"""TECH_PLAN rule 3: training scripts use only datasets cleared for training."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REGISTER = ROOT / "docs/data-licences.md"


def register():
    """ID -> (url, allowed use) from the main table of docs/data-licences.md."""
    rows = {}
    for line in REGISTER.read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 6 and cells[0].startswith("`"):
            rows[cells[0].strip("`")] = (cells[2], cells[4].strip("`"))
    return rows


def declared(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "DATASETS" for t in node.targets):
            return list(ast.literal_eval(node.value))
    return None


def consent_gated(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "CONSENT_GATED" for t in node.targets):
            return ast.literal_eval(node.value) is True
    return False


def problems(name, source, table):
    out = []
    ids = declared(source)
    if ids is None:
        return [f"{name}: no DATASETS constant"]
    for i in ids:
        if i not in table:
            out.append(f"{name}: {i} is not in docs/data-licences.md")
        elif table[i][1] == "agreement" and consent_gated(source):
            continue  # dealer data: read only through governance.training_rows (consent)
        elif table[i][1] != "train":
            out.append(f"{name}: {i} is {table[i][1]}, not cleared to train a shipped model")
    for i, (url, _) in table.items():
        mentioned = re.search(rf"\b{re.escape(i)}\b", source) or (url.startswith("http") and url in source)
        if mentioned and i not in ids:
            out.append(f"{name}: references {i} without declaring it")
    return out


def training_scripts():
    return [ROOT / "scripts/train_health_model.py"] + sorted(
        p for p in (ROOT / "scripts/ml").glob("*.py") if p.name.startswith(("train", "prepare", "build_trajectories"))
    ) + sorted(p for p in (ROOT / "scripts/ml/sources").glob("*.py") if p.name != "__init__.py")


def test_register_lists_every_plan_dataset_with_a_use():
    table = register()
    for i in ["zenodo-22643868", "tumftm-uds", "evbattery", "osti-1876633", "bev-commercial-fleets", "ieee-300-vehicles", "changan-natcomms"]:
        assert i in table
    assert table["zenodo-22643868"][1] == "train"
    assert table["tumftm-uds"][1] == "benchmark-only"
    assert table["evbattery"][1] == "benchmark-only"
    assert table["bev-commercial-fleets"] == ("https://publications.rwth-aachen.de/record/979878/", "train")
    assert table["osti-1876633"][1] == "not-cleared"
    assert {u for _, u in table.values()} <= {"train", "benchmark-only", "not-cleared", "agreement"}


def test_every_training_script_uses_cleared_data_only():
    table = register()
    found = []
    for path in training_scripts():
        found += problems(path.name, path.read_text(), table)
    assert found == []


def test_checker_rejects_missing_and_benchmark_only_datasets():
    table = register()
    assert problems("a.py", "X = 1", table) == ["a.py: no DATASETS constant"]
    assert "not in docs/data-licences.md" in problems("b.py", 'DATASETS = ["made-up"]', table)[0]
    assert "not cleared" in problems("c.py", 'DATASETS = ["tumftm-uds"]', table)[0]
    sneaky = 'DATASETS = ["zenodo-22643868"]\nURL = "https://github.com/tumftm/electric-vehicle-uds-dataset"'
    assert problems("d.py", sneaky, table) == ["d.py: references tumftm-uds without declaring it"]
    assert problems("e.py", 'DATASETS = ["zenodo-22643868"]', table) == []


def test_agreement_data_is_read_only_through_the_consent_filter():
    """Model P trains on Tekion dealer data (`agreement`). Its scripts declare
    CONSENT_GATED and read rows only via trade_ins.load -> governance.training_rows."""
    loader = (ROOT / "apps/api/app/ml/trade_ins.py").read_text()
    assert "governance.training_rows(" in loader and "SELECT" not in loader
    export = (ROOT / "scripts/ml/export_trade_ins.py").read_text()
    assert "trade_ins.load()" in export and "SELECT" not in export
    assert problems("x.py", 'DATASETS = ["tekion-trade-ins"]', register())
    assert not problems("x.py", 'DATASETS = ["tekion-trade-ins"]\nCONSENT_GATED = True', register())
