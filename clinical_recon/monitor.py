#!/usr/bin/env python3
"""Basic monitoring over the marts. Alerts are written to ops.alerts and returned.

Rules
  COVERAGE   every case directory has exactly one row in marts.fct_reconciliation
  DRIFT      the headline results of each synthetic case match clinical_recon/expected_outcomes.json
  FRESHNESS  the raw load is not older than --max-age-hours
Exit code 1 if any alert has severity ERROR.

Usage: python -m clinical_recon.monitor --cases-dir cases --db warehouse/recon.duckdb
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import duckdb

EXPECTED = Path(__file__).with_name("expected_outcomes.json")
DDL = """CREATE SCHEMA IF NOT EXISTS ops;
CREATE TABLE IF NOT EXISTS ops.alerts (
    alert_ts TIMESTAMP, severity VARCHAR, rule VARCHAR, case_id VARCHAR, detail VARCHAR);"""


def evaluate(con, cases_dir, expected, now, max_age_hours):
    alerts = []
    cur = con.execute("select * from marts.fct_reconciliation")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    by_case = {r["case_id"]: r for r in rows}

    dirs = sorted(json.loads(p.read_text())["case_id"] for p in Path(cases_dir).glob("*/manifest.json"))
    for cid in dirs:
        if cid not in by_case:
            alerts.append(("ERROR", "COVERAGE", cid, "case directory present but no row in fct_reconciliation"))
    for cid in by_case:
        if cid not in dirs:
            alerts.append(("WARN", "COVERAGE", cid, "row in fct_reconciliation but no case directory"))

    for cid, want in expected.items():
        if cid.startswith("_"):
            continue
        row = by_case.get(cid)
        if row is None:
            continue
        for col, val in want.items():
            if row.get(col) != val:
                alerts.append(("ERROR", "DRIFT", cid, f"{col}: expected {val!r}, got {row.get(col)!r}"))

    last = con.execute("select max(loaded_at) from raw.case_gate").fetchone()[0]
    if last is None:
        alerts.append(("ERROR", "FRESHNESS", None, "raw.case_gate is empty"))
    elif (now - last) > dt.timedelta(hours=max_age_hours):
        alerts.append(("WARN", "FRESHNESS", None, f"last load {last:%Y-%m-%d %H:%M}Z is older than {max_age_hours}h"))
    return alerts


def run_monitor(db_path, cases_dir, max_age_hours=24, now=None):
    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0, tzinfo=None)
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    con = duckdb.connect(str(db_path))
    try:
        con.execute(DDL)
        alerts = evaluate(con, cases_dir, expected, now, max_age_hours)
        for sev, rule, cid, detail in alerts:
            con.execute("INSERT INTO ops.alerts VALUES (?,?,?,?,?)", [now, sev, rule, cid, detail])
        return alerts
    finally:
        con.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases-dir", default="cases")
    ap.add_argument("--db", default="warehouse/recon.duckdb")
    ap.add_argument("--max-age-hours", type=float, default=24)
    a = ap.parse_args(argv)
    alerts = run_monitor(a.db, a.cases_dir, a.max_age_hours)
    for sev, rule, cid, detail in alerts:
        print(f"{sev:5s} {rule:9s} {cid or '-':26s} {detail}")
    print(f"{len(alerts)} alert(s)")
    return 1 if any(s == "ERROR" for s, *_ in alerts) else 0


if __name__ == "__main__":
    sys.exit(main())
