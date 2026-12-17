"""Battery Network routes of the main API. Each answers 404 until its flag is on, so with the flags
off nothing here exists for a caller. No DuckDB and no bucket here: those belong to deploy/ingest/."""

import json
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..forecast import _age_anchor, _years
from ..ml import cohort
from ..store import all_records, today
from . import flags, ledger, on, tables

PAGE = Path(__file__).resolve().parents[1] / "data" / "network_page.json"
KM_A_YEAR = 17855  # the real cars' mean distance over mean age (docs/finals/SYNTH_CALIBRATION.md)
KIND = {"OEM dashboard": "dashboard", "OEM diagnostic tool": "scan_tool", "Independent test": "lab_test"}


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
    def car_ledger(id: str, a=Depends(actor), s=Depends(db, scope="function")):
        permit(a, ["manager", "technician"])
        need("battery_ledger")
        v = vehicle(s, id, a)
        active = bool(ledger.salt()) and ledger.consent(a["dealer"])["active"]
        return {"consent": active, "readings": ledger.timeline(a["dealer"], v["vin"]) if active else []}

    @api.get("/vehicles/{id}/estimate")
    def estimate(id: str, a=Depends(actor), s=Depends(db, scope="function")):
        """Shown beside the estimate in use. It never feeds the offer."""
        permit(a, ["manager", "technician"])
        if not on("cohort_model"):
            _off()
        v = vehicle(s, id, a)
        d = detail(s, v, a)
        eligible = set(d["assessment"].get("input_ids") or [])
        own = [r for r in d["readings"] if r["id"] in eligible]
        events = [e for e in all_records(s, "event", a["dealer"]) if e["vehicle"] == v["id"]]
        anchor, _ = _age_anchor(v, events, min((date.fromisoformat(r["date"]) for r in own), default=None))
        if anchor is None:
            return {"status": "unavailable", "reason": "The age of the pack is not known"}
        seen = {}  # one reading a day and source, whoever took it
        for r in own:
            if r["source"] in KIND:
                seen[(r["date"], KIND[r["source"]])] = r["value"]
        shared, made_up = 0, False
        if on("battery_ledger") and ledger.salt() and tables.ready():
            for r in ledger.timeline(a["dealer"], v["vin"]):
                if (r["date"], r["source"]) not in seen:
                    seen[(r["date"], r["source"])] = r["health"]
                    shared += 1
                    made_up = made_up or r["synthetic"]
        readings = sorted((_years(date.fromisoformat(d), anchor), h, k) for (d, k), h in seen.items())
        e = cohort.network_estimate(v, readings, _years(today(), anchor))
        return e | {"shared_readings": shared, "synthetic": e.get("synthetic", False) or made_up}

    @api.get("/overview")
    def overview(a=Depends(actor)):
        permit(a, ["manager", "technician"])
        if not (on("cohort_model") or on("battery_ledger")):
            _off()
        params = cohort.load()
        groups = []
        for key, g in sorted((params or {"cohorts": {}})["cohorts"].items(), key=lambda x: -x[1]["cars"]):
            if g["cars"] < cohort.MIN_CARS or len(groups) == 6:
                break
            make, model, year, kwh = key.split("|")
            car = {"make": make, "model": model, "year": int(year), "kwh": float(kwh) if kwh else None, "readings": [], "km_per_year": KM_A_YEAR}
            groups.append({"name": f"{make} {model} {year}" + (f", {kwh} kWh" if kwh else ""), "cars": g["cars"], "curve": cohort.curve(params, car)})
        live = None
        if on("battery_ledger") and ledger.salt() and tables.ready() and ledger.consent(a["dealer"])["active"]:
            with tables.reader(a["dealer"]) as c:
                live = tables.rows(c, "SELECT count(*) AS readings, count(DISTINCT vin_hash) AS cars, count(DISTINCT contributing_dealer_hash) AS dealers FROM ledger_entry")[0]
        return json.loads(PAGE.read_text()) | {
            "cohorts": groups, "km_per_year": KM_A_YEAR, "min_cars": cohort.MIN_CARS, "ledger": live,
            "model": {k: params[k] for k in ("version", "synthetic", "cars", "readings", "dealers", "cohorts_of_30_or_more")} | {"cohorts": len(params["cohorts"])} if params else None,
        }

    return api
