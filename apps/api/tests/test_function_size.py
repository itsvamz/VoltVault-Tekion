"""scripts/check_function_size.py: the budget check itself (no network; install is stubbed)."""

from pathlib import Path

from scripts import check_function_size as size


def _fake_install(mb):
    def install(target, native):
        (Path(target) / "pkg").mkdir()
        (Path(target) / "pkg" / "blob.bin").write_bytes(b"\0" * int(mb * size.MB))
    return install


def test_within_budget_passes(monkeypatch, capsys):
    monkeypatch.setattr(size, "install", _fake_install(2))
    assert size.main([]) == 0
    assert "Within budget" in capsys.readouterr().out


def test_over_budget_fails(monkeypatch):
    monkeypatch.setattr(size, "install", _fake_install(3))
    monkeypatch.setattr(size, "BUDGET_MB", 2)
    result = size.measure()
    assert result["packages_mb"] == 3.0 and not result["within_budget"]
    assert size.main([]) == 1


def test_measures_the_real_requirements_file():
    assert size.REQUIREMENTS == size.ROOT / "api" / "requirements.txt" and size.REQUIREMENTS.is_file()
