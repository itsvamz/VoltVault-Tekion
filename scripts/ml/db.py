"""The training database: ML_DATABASE_URL, PostgreSQL, separate from the app's database.

Training code never reads DATABASE_URL. Only the Tekion adapter does, through the app's own
consent filter, on the private machine that runs the worker.
"""

import os
from functools import lru_cache
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from scripts.ml import settings

ROOT = Path(__file__).resolve().parents[2]


class NotConfigured(SystemExit):
    pass


def url(value=None):
    settings.load()
    given = (value or os.getenv("ML_DATABASE_URL", "")).strip()
    if not given:
        raise NotConfigured("Set ML_DATABASE_URL to the training database, then run: python -m scripts.ml.pipeline all")
    u = make_url(given)
    if u.get_backend_name() not in ("postgresql", "postgres"):
        raise NotConfigured("ML_DATABASE_URL must be PostgreSQL")
    u = u.set(drivername="postgresql+psycopg")
    app = os.getenv("DATABASE_URL", "").strip()
    if app:
        a = make_url(app)
        if (a.host, a.port or 5432, a.database, dict(a.query).get("host")) == (u.host, u.port or 5432, u.database, dict(u.query).get("host")):
            raise NotConfigured("ML_DATABASE_URL is the app's database. Training data needs its own.")
    return u


@lru_cache(maxsize=4)
def _engine(text_url):
    # No prepared statements: Neon's pooled address cannot keep them between transactions.
    return create_engine(text_url, pool_pre_ping=True, connect_args={"prepare_threshold": None})


def engine():
    return _engine(url().render_as_string(hide_password=False))


def migrate(direction="head"):
    from alembic import command
    from alembic.config import Config

    config = Config(str(ROOT / "alembic_ml.ini"))
    config.set_main_option("script_location", str(ROOT / "ml_migrations"))
    with engine().connect() as c:
        config.attributes["connection"] = c
        (command.downgrade if direction == "base" else command.upgrade)(config, direction)
