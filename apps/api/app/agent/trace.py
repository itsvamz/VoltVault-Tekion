"""Audit trail for agent runs: the agent_runs and agent_steps tables (dealer-scoped).

Each step row keeps the node's inputs, outputs, tool calls, model versions, timestamps,
and for the approval step the approver and reason (TECH_PLAN production requirement
"Audit trail"). Writes use their own short transactions, so they never hold a lock
while the graph runs.
"""

import json

from sqlalchemy import text

from ..store import engine, now, serialize_write


def create_run(run_id, dealer, vehicle, payload):
    at = now()
    with engine.begin() as c:
        serialize_write(c)
        c.execute(
            text(
                "INSERT INTO agent_runs (id,dealer,vehicle,status,created_at,updated_at,payload) VALUES (:i,:d,:v,:s,:c,:u,:p)"
            ),
            {"i": run_id, "d": dealer, "v": vehicle, "s": "running", "c": at, "u": at, "p": json.dumps(payload)},
        )


def update_run(run_id, dealer, status=None, **changes):
    with engine.begin() as c:
        serialize_write(c)
        row = c.execute(
            text("SELECT status,payload FROM agent_runs WHERE id=:i AND dealer=:d"), {"i": run_id, "d": dealer}
        ).first()
        if not row:
            return None
        payload = dict(json.loads(row[1]), **changes)
        c.execute(
            text("UPDATE agent_runs SET status=:s, updated_at=:u, payload=:p WHERE id=:i AND dealer=:d"),
            {"s": status or row[0], "u": now(), "p": json.dumps(payload), "i": run_id, "d": dealer},
        )
        return payload


def claim(run_id, dealer, expected, new):
    """Atomically move a run from one status to another; False if it was not in `expected`."""
    with engine.begin() as c:
        serialize_write(c)
        r = c.execute(
            text("UPDATE agent_runs SET status=:n, updated_at=:u WHERE id=:i AND dealer=:d AND status=:e"),
            {"n": new, "u": now(), "i": run_id, "d": dealer, "e": expected},
        )
        return r.rowcount == 1


def _run_row(row):
    return dict(
        json.loads(row[6]), id=row[0], dealer=row[1], vehicle=row[2], status=row[3], created_at=row[4], updated_at=row[5]
    )


def get_run(run_id, dealer):
    with engine.connect() as c:
        row = c.execute(
            text("SELECT id,dealer,vehicle,status,created_at,updated_at,payload FROM agent_runs WHERE id=:i AND dealer=:d"),
            {"i": run_id, "d": dealer},
        ).first()
    return _run_row(row) if row else None


def list_runs(dealer, status=None, vehicle=None, limit=50):
    sql = "SELECT id,dealer,vehicle,status,created_at,updated_at,payload FROM agent_runs WHERE dealer=:d"
    args = {"d": dealer, "l": limit}
    if status:
        sql += " AND status=:s"
        args["s"] = status
    if vehicle:
        sql += " AND vehicle=:v"
        args["v"] = vehicle
    sql += " ORDER BY created_at DESC LIMIT :l"
    with engine.connect() as c:
        return [_run_row(r) for r in c.execute(text(sql), args).all()]


def begin_step(run_id, dealer, node, inputs):
    """Open a step row. A node resumed after a pause (approve) reuses its waiting row."""
    with engine.begin() as c:
        serialize_write(c)
        last = c.execute(
            text("SELECT id,node,status,seq FROM agent_steps WHERE run_id=:r AND dealer=:d ORDER BY seq DESC LIMIT 1"),
            {"r": run_id, "d": dealer},
        ).first()
        if last and last[1] == node and last[2] == "waiting":
            return last[0]
        seq = (last[3] + 1) if last else 1
        step_id = f"{run_id}:{seq}"
        c.execute(
            text(
                "INSERT INTO agent_steps (id,run_id,dealer,seq,node,status,started_at,finished_at,payload) VALUES (:i,:r,:d,:q,:n,:s,:a,NULL,:p)"
            ),
            {
                "i": step_id, "r": run_id, "d": dealer, "q": seq, "n": node, "s": "running", "a": now(),
                "p": json.dumps({"inputs": inputs, "outputs": None, "tool_calls": [], "model_versions": {}}),
            },
        )
        return step_id


def end_step(step_id, dealer, status, **payload):
    with engine.begin() as c:
        serialize_write(c)
        row = c.execute(text("SELECT payload FROM agent_steps WHERE id=:i AND dealer=:d"), {"i": step_id, "d": dealer}).first()
        merged = dict(json.loads(row[0]) if row else {}, **payload)
        c.execute(
            text("UPDATE agent_steps SET status=:s, finished_at=:f, payload=:p WHERE id=:i AND dealer=:d"),
            {"s": status, "f": None if status == "waiting" else now(), "p": json.dumps(merged, default=str), "i": step_id, "d": dealer},
        )


def steps(run_id, dealer):
    with engine.connect() as c:
        rows = c.execute(
            text("SELECT id,seq,node,status,started_at,finished_at,payload FROM agent_steps WHERE run_id=:r AND dealer=:d ORDER BY seq"),
            {"r": run_id, "d": dealer},
        ).all()
    return [
        dict(json.loads(r[6]), id=r[0], seq=r[1], node=r[2], status=r[3], started_at=r[4], finished_at=r[5]) for r in rows
    ]
