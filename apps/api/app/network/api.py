"""Battery Network routes of the main API. Each answers 404 until its flag is on, so with the flags
off nothing here exists for a caller. No DuckDB and no bucket here: those belong to api/ingest/."""

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from . import flags, ledger, on, tables


def _off():
    raise HTTPException(404, detail={"code": "not_found", "message": "Not found"})


def need(*names):
    """At least one of these parts is on, and its tables exist."""
    if not any(on(n) for n in names):
        _off()
    if not tables.ready():
        raise HTTPException(503, detail={"code": "not_set_up", "message": "The Battery Network tables are not set up on this database"})


class Consent(BaseModel):
    share: bool


def run_view(dealer, run):
    with tables.reader(dealer) as c:
        found = tables.rows(c, "SELECT * FROM ingest_run WHERE run_id=:r AND dealer_id=:d", r=run, d=dealer)
        if not found:
            _off()
        examples = tables.rows(c, "SELECT row_number, reason, detail, payload FROM quarantine_row WHERE run_id=:r AND dealer_id=:d ORDER BY reason, row_number", r=run, d=dealer)
    r = found[0]
    by = {}
    for e in examples:
        by.setdefault(e["reason"], []).append({"row": e["row_number"], "detail": e["detail"], **json.loads(e["payload"])})
    return _clean(r) | {"examples": by}


def _clean(r):
    r = dict(r, quarantined=json.loads(r["quarantined"]), report=json.loads(r["report"]), synthetic=bool(r["synthetic"]))
    for k in ("object_key", "dealer_id"):
        r.pop(k)
    return r


def router(actor, db, permit, vehicle, detail):
    api = APIRouter(prefix="/api/battery-network")

    @api.get("/features")
    def features(a=Depends(actor)):
        return flags()

    @api.get("/runs")
    def runs(a=Depends(actor)):
        permit(a, ["manager"])
        need("bulk_connector")
        with tables.reader(a["dealer"]) as c:
            found = tables.rows(c, "SELECT * FROM ingest_run WHERE dealer_id=:d ORDER BY started_at DESC LIMIT 10", d=a["dealer"])
        return {"items": [_clean(r) for r in found]}

    @api.get("/runs/{run}")
    def one_run(run: str, a=Depends(actor)):
        permit(a, ["manager"])
        need("bulk_connector")
        return run_view(a["dealer"], run)

    @api.get("/consent")
    def consent(a=Depends(actor)):
        permit(a, ["manager"])
        need("battery_ledger")
        return _consent(a["dealer"])

    @api.post("/consent")
    def set_consent(b: Consent, a=Depends(actor)):
        permit(a, ["manager"])
        need("battery_ledger")
        if not ledger.salt():
            raise HTTPException(503, detail={"code": "not_set_up", "message": "LEDGER_SALT is not set"})
        if b.share:
            ledger.grant(a["dealer"], a["role"])
        else:
            ledger.revoke(a["dealer"])
        return _consent(a["dealer"])

    def _consent(dealer):
        c = ledger.consent(dealer)
        return {"active": c["active"], "version": c["version"], "since": (c["record"] or {}).get("granted_at") if c["active"] else None, "ready": bool(ledger.salt())}

    @api.get("/vehicles/{id}/ledger")
    def car_ledger(id: str, a=Depends(actor), s=Depends(db)):
        permit(a, ["manager", "technician"])
        need("battery_ledger")
        v = vehicle(s, id, a)
        active = bool(ledger.salt()) and ledger.consent(a["dealer"])["active"]
        return {"consent": active, "readings": ledger.timeline(a["dealer"], v["vin"]) if active else []}

    return api


def count(c, sql, **values):
    return c.execute(text(sql), values).scalar()
