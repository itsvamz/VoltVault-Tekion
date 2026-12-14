"""LangGraph checkpointer on the app database, so a paused run survives a restart.

PostgreSQL: langgraph-checkpoint-postgres on its own psycopg connection.
SQLite: langgraph-checkpoint-sqlite on the same database file.

A connection is opened per call and closed afterwards. Serverless instances freeze
between requests, and nothing about a run is kept in process memory: the next request,
on any instance, reads the checkpoint back from the database.
"""

import sqlite3
from contextlib import contextmanager

from ..store import engine

_ready = set()


def postgres_conninfo(url):
    """libpq URL for psycopg from the app's SQLAlchemy URL (query options such as sslmode kept)."""
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


@contextmanager
def saver():
    if engine.dialect.name == "postgresql":
        import psycopg
        from psycopg.rows import dict_row
        from langgraph.checkpoint.postgres import PostgresSaver

        conninfo = postgres_conninfo(engine.url)
        with psycopg.connect(conninfo, autocommit=True, prepare_threshold=None, row_factory=dict_row) as conn:
            cp = PostgresSaver(conn)
            if conninfo not in _ready:
                cp.setup()
                _ready.add(conninfo)
            yield cp
        return

    from langgraph.checkpoint.sqlite import SqliteSaver

    path = engine.url.database or ":memory:"
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    try:
        cp = SqliteSaver(conn)
        cp.setup()
        yield cp
    finally:
        conn.close()


def forget(thread_ids):
    """Delete the checkpoints of finished or reset runs."""
    if not thread_ids:
        return
    with saver() as cp:
        for t in thread_ids:
            cp.delete_thread(t)
