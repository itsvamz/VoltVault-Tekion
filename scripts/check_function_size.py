"""Vercel function size budget: install api/requirements.txt into a clean folder and
fail when the function would be larger than the budget (400 MB by default).

The size counted is the installed packages plus the files vercel.json bundles with the
function (`apps/api/**`). Vercel's own limit is 500 MB uncompressed; 400 MB leaves room.

By default the packages are the Linux x86_64 wheels for Python 3.12, the same ones the
Vercel build installs. `--native` installs for this machine instead.

    .venv/bin/python scripts/check_function_size.py            # prints the size, exit 1 above budget
    .venv/bin/python scripts/check_function_size.py --json      # machine-readable
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = ROOT / "api" / "requirements.txt"
BUDGET_MB = 400
MB = 1024 * 1024
SKIP = {"__pycache__", "node_modules", ".pytest_cache"}


def folder_size(path):
    total = 0
    for p in Path(path).rglob("*"):
        if p.is_file() and not p.is_symlink() and not SKIP.intersection(p.parts):
            total += p.stat().st_size
    return total


def largest(path, n=8):
    sizes = {}
    for child in Path(path).iterdir():
        sizes[child.name] = folder_size(child) if child.is_dir() else child.stat().st_size
    return sorted(sizes.items(), key=lambda kv: kv[1], reverse=True)[:n]


def install(target, native):
    cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
           "--no-cache-dir", "--target", str(target), "-r", str(REQUIREMENTS)]
    if not native:
        cmd += ["--platform", "manylinux2014_x86_64", "--platform", "manylinux_2_17_x86_64",
                "--platform", "manylinux_2_28_x86_64", "--python-version", "3.12",
                "--implementation", "cp", "--only-binary=:all:"]
    subprocess.run(cmd, check=True)


def measure(native=False):
    with tempfile.TemporaryDirectory(prefix="voltvault-function-size-") as d:
        install(d, native)
        packages = folder_size(d)
        top = [(name, round(size / MB, 1)) for name, size in largest(d)]
    app = folder_size(ROOT / "apps" / "api") + folder_size(ROOT / "api")
    total = packages + app
    return {
        "requirements": str(REQUIREMENTS.relative_to(ROOT)),
        "target": "this machine" if native else "linux x86_64, CPython 3.12 (Vercel)",
        "packages_mb": round(packages / MB, 1),
        "app_files_mb": round(app / MB, 1),
        "total_mb": round(total / MB, 1),
        "budget_mb": BUDGET_MB,
        "within_budget": total <= BUDGET_MB * MB,
        "largest_packages_mb": top,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--native", action="store_true", help="install wheels for this machine")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    result = measure(args.native)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Function size: {result['total_mb']} MB "
              f"(packages {result['packages_mb']} MB + app files {result['app_files_mb']} MB), "
              f"budget {BUDGET_MB} MB, target {result['target']}")
        for name, size in result["largest_packages_mb"]:
            print(f"  {size:>7} MB  {name}")
        print("Within budget." if result["within_budget"] else "OVER BUDGET.")
    return 0 if result["within_budget"] else 1


if __name__ == "__main__":
    sys.exit(main())
