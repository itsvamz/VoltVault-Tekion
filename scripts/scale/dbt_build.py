"""Run `dbt build` for the scale profile's clean models (models plus dbt tests).

    DBT_PG_USER=... DBT_PG_PASSWORD=... .venv-scale/bin/python -m scripts.scale.dbt_build
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

if __name__ == "__main__":
    dbt = Path(sys.executable).with_name("dbt")
    env = dict(os.environ, DBT_PROFILES_DIR=str(ROOT / "dbt"), DBT_TARGET_PATH=str(ROOT / "data/dbt/target"), DBT_LOG_PATH=str(ROOT / "data/dbt/logs"))
    sys.exit(subprocess.call([str(dbt), "build", "--project-dir", str(ROOT / "dbt")], env=env))
