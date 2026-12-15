#!/usr/bin/env python3
"""Read-only HTTP API over the reconciliation marts.

Every endpoint is GET. The warehouse is opened read-only for the length of one request, queries are
parameterised, and no endpoint returns lab result values (the warehouse does not hold them) or free-text
log lines. Record keys are returned only from /cases/{id}/key-diff, capped at 100 per page.

Environment
  RECON_DB       warehouse file (default: warehouse/recon.duckdb)
  RECON_API_KEY  if set, every endpoint except /health requires the header  X-API-Key: <value>

Run:  recon-api --host 127.0.0.1 --port 8000        (docs at /docs)
Note: DuckDB allows one writer or many readers, not both at once. If the pipeline holds the file while a
request arrives, the API answers 503 with Retry-After. A shared warehouse server removes this limit.
"""
import argparse
import hmac
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import duckdb
from fastapi import Depends, FastAPI, HTTPException, Path as PathParam, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

API_VERSION = "1.0.0"
CASE_ID = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$"
CHECK_COL = re.compile(r"^(cnt|dup|key|rej|map|log)(\d\d)_(.+)$")
GATE_COLS = {"blind_status": "BLIND-01", "id01_status": "ID-01", "id02_status": "ID-02", "id03_status": "ID-03"}
DIFF_CLASSES = ("matched", "missing_explained_by_reject", "missing_unexplained", "extra_in_target")


class Health(BaseModel):
    status: str
    api_version: str


class CaseSummary(BaseModel):
    case_id: str
    run_id: Optional[str] = None
    overall_status: str


class Check(BaseModel):
    status: Optional[str] = None
    metrics: Dict[str, Any] = {}


class CaseDetail(BaseModel):
    case_id: str
    study: Optional[str] = None
    run_id: Optional[str] = None
    spec_ref: Optional[str] = None
    overall_status: str
    gates: Dict[str, Optional[str]]
    qc_reported: Dict[str, Any]
    checks: Dict[str, Check]


class KeyDiffRow(BaseModel):
    record_key: str
    diff_class: str
    lbtestcd: Optional[str] = None
    site: Optional[str] = None
    visitnum: Optional[str] = None
    incoming_occurrences: int
    snapshot_occurrences: int


class KeyDiffPage(BaseModel):
    case_id: str
    diff_class: Optional[str] = None
    total: int
    limit: int
    offset: int
    rows: List[KeyDiffRow]


class Alert(BaseModel):
    alert_ts: str
    severity: str
    rule: str
    case_id: Optional[str] = None
    detail: str


class RunStep(BaseModel):
    run_ts: str
    step: str
    status: str
    duration_s: float
    detail: Optional[str] = None


def db_path():
    return Path(os.environ.get("RECON_DB", "warehouse/recon.duckdb"))


def require_key(request: Request):
    expected = os.environ.get("RECON_API_KEY")
    if not expected:
        return
    given = request.headers.get("x-api-key", "")
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="missing or invalid API key",
                            headers={"WWW-Authenticate": "ApiKey"})


def query(sql, params=(), empty_if_missing=False):
    """Run one read-only query. Returns (column names, rows). 503 if the warehouse is missing or locked.
    With empty_if_missing, a table that does not exist yet gives an empty result instead of 503."""
    path = db_path()
    if not path.exists():
        raise HTTPException(status_code=503, detail="warehouse not available", headers={"Retry-After": "30"})
    try:
        con = duckdb.connect(str(path), read_only=True)
    except duckdb.Error:
        raise HTTPException(status_code=503, detail="warehouse is busy", headers={"Retry-After": "5"})
    try:
        cur = con.execute(sql, list(params))
        return [d[0] for d in cur.description], cur.fetchall()
    except duckdb.CatalogException:
        if empty_if_missing:
            return [], []
        raise HTTPException(status_code=503, detail="warehouse has not been built yet", headers={"Retry-After": "30"})
    finally:
        con.close()


def shape_case(cols, row):
    d = dict(zip(cols, row))
    checks: Dict[str, Check] = {}
    for col, value in d.items():
        m = CHECK_COL.match(col)
        if not m:
            continue
        check_id = f"{m.group(1).upper()}-{m.group(2)}"
        c = checks.setdefault(check_id, Check())
        if m.group(3) == "status":
            c.status = value
        elif value is not None:
            c.metrics[m.group(3)] = value
    return CaseDetail(
        case_id=d["case_id"], study=d["study"], run_id=d["run_id"], spec_ref=d["spec_ref"],
        overall_status=d["overall_status"],
        gates={name: d[col] for col, name in GATE_COLS.items()},
        qc_reported={k[3:]: d[k] for k in ("qc_status", "qc_incoming", "qc_loaded", "qc_rejected", "qc_difference")},
        checks=checks if d["overall_status"] == "COMPLETED" else {})


def create_app():
    app = FastAPI(title="Clinical reconciliation API", version=API_VERSION,
                  description="Read-only view of the reconciliation marts for the synthetic study SYN-001.")

    @app.get("/health", response_model=Health, tags=["ops"])
    def health():
        return Health(status="ok", api_version=API_VERSION)

    @app.get("/ready", tags=["ops"], dependencies=[Depends(require_key)])
    def ready():
        query("select 1 from marts.fct_reconciliation limit 1")
        return {"status": "ready"}

    @app.get("/cases", response_model=List[CaseSummary], tags=["cases"], dependencies=[Depends(require_key)])
    def list_cases(status: Optional[str] = Query(None, pattern="^(COMPLETED|COMPARISON_NOT_ESTABLISHED|BLOCKED)$")):
        sql = "select case_id, run_id, overall_status from marts.fct_reconciliation"
        params: List[Any] = []
        if status:
            sql += " where overall_status = ?"
            params.append(status)
        _, rows = query(sql + " order by case_id", params)
        return [CaseSummary(case_id=r[0], run_id=r[1], overall_status=r[2]) for r in rows]

    @app.get("/cases/{case_id}", response_model=CaseDetail, tags=["cases"], dependencies=[Depends(require_key)])
    def get_case(case_id: str = PathParam(..., pattern=CASE_ID)):
        cols, rows = query("select * from marts.fct_reconciliation where case_id = ?", [case_id])
        if not rows:
            raise HTTPException(status_code=404, detail="case not found")
        return shape_case(cols, rows[0])

    @app.get("/cases/{case_id}/key-diff", response_model=KeyDiffPage, tags=["cases"],
             dependencies=[Depends(require_key)])
    def key_diff(case_id: str = PathParam(..., pattern=CASE_ID),
                 diff_class: Optional[str] = Query(None, pattern="^(" + "|".join(DIFF_CLASSES) + ")$"),
                 limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0)):
        _, found = query("select 1 from marts.fct_reconciliation where case_id = ?", [case_id])
        if not found:
            raise HTTPException(status_code=404, detail="case not found")
        where, params = "case_id = ?", [case_id]
        if diff_class:
            where += " and diff_class = ?"
            params.append(diff_class)
        else:
            where += " and diff_class <> 'matched'"
        _, total = query(f"select count(*) from marts.fct_key_diff where {where}", params)
        _, rows = query(
            "select record_key, diff_class, lbtestcd, site, visitnum, incoming_occurrences, snapshot_occurrences "
            f"from marts.fct_key_diff where {where} order by record_key limit ? offset ?", params + [limit, offset])
        return KeyDiffPage(case_id=case_id, diff_class=diff_class, total=total[0][0], limit=limit, offset=offset,
                           rows=[KeyDiffRow(record_key=r[0], diff_class=r[1], lbtestcd=r[2], site=r[3], visitnum=r[4],
                                            incoming_occurrences=r[5], snapshot_occurrences=r[6]) for r in rows])

    @app.get("/alerts", response_model=List[Alert], tags=["ops"], dependencies=[Depends(require_key)])
    def alerts(limit: int = Query(50, ge=1, le=200)):
        _, rows = query("select cast(alert_ts as varchar), severity, rule, case_id, detail from ops.alerts "
                        "order by alert_ts desc limit ?", [limit], empty_if_missing=True)
        return [Alert(alert_ts=r[0], severity=r[1], rule=r[2], case_id=r[3], detail=r[4]) for r in rows]

    @app.get("/runs", response_model=List[RunStep], tags=["ops"], dependencies=[Depends(require_key)])
    def runs(limit: int = Query(50, ge=1, le=200)):
        _, rows = query("select cast(run_ts as varchar), step, status, duration_s, detail from ops.pipeline_run_log "
                        "order by run_ts desc, duration_s limit ?", [limit], empty_if_missing=True)
        return [RunStep(run_ts=r[0], step=r[1], status=r[2], duration_s=r[3], detail=r[4]) for r in rows]

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": exc.detail}, headers=exc.headers)

    return app


app = create_app()


def main(argv=None):
    import uvicorn
    ap = argparse.ArgumentParser(description="Serve the read-only reconciliation API")
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 inside a container")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(argv)
    uvicorn.run("clinical_recon.api:app", host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
