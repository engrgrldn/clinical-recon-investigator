#!/usr/bin/env python3
"""Run the whole pipeline: ingest -> dbt build -> parity -> monitor.

Every step is timed and written to ops.pipeline_run_log. The run stops at the first failing
step and exits 1, so a scheduler (Airflow, cron, CI) sees the failure.

Usage: python -m clinical_recon.run_pipeline [--cases-dir cases] [--db warehouse/recon.duckdb]
"""
import argparse
import datetime as dt
import os
import subprocess
import sys
import time
from pathlib import Path

import duckdb

from clinical_recon import ingest, monitor, parity, settings

LOG_DDL = """CREATE SCHEMA IF NOT EXISTS ops;
CREATE TABLE IF NOT EXISTS ops.pipeline_run_log (
    run_ts TIMESTAMP, step VARCHAR, status VARCHAR, duration_s DOUBLE, detail VARCHAR);"""


def log_step(db, run_ts, step, status, duration, detail):
    con = duckdb.connect(str(db))
    try:
        con.execute(LOG_DDL)
        con.execute("INSERT INTO ops.pipeline_run_log VALUES (?,?,?,?,?)",
                    [run_ts, step, status, round(duration, 3), detail[:500]])
    finally:
        con.close()


def step_ingest(a):
    results = ingest.ingest_all(a.cases_dir, a.db)
    blocked = sum(r["gate"] == "FAIL" for r in results)
    return f"{len(results)} cases loaded, {blocked} blocked at the blinding gate"


def step_dbt(a):
    # Separate process: dbt keeps its DuckDB connection open until it exits, and the next
    # steps open the file themselves.
    dbt_dir = settings.dbt_project_dir()
    work = Path(a.db).resolve().parent
    env = dict(os.environ, RECON_DB=str(Path(a.db).resolve()),
               DBT_TARGET_PATH=str(work / "dbt_target"), DBT_LOG_PATH=str(work / "dbt_logs"),
               DBT_SEND_ANONYMOUS_USAGE_STATS="False")
    cmd = [sys.executable, "-c", "import sys; from dbt.cli.main import cli; sys.exit(cli())",
           "build", "--profiles-dir", str(dbt_dir), "--project-dir", str(dbt_dir)]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if p.returncode != 0:
        tail = "\n".join(p.stdout.strip().splitlines()[-12:])
        raise RuntimeError(f"dbt build failed (exit {p.returncode}):\n{tail}")
    last = [ln for ln in p.stdout.splitlines() if "Done. PASS=" in ln]
    return last[-1].split("Done. ")[-1] if last else "dbt build passed"


def step_parity(a):
    if parity.main(["--cases-dir", a.cases_dir, "--db", a.db]) != 0:
        raise RuntimeError("SQL marts disagree with the Python engine")
    return "engine and SQL agree on every case"


def step_monitor(a):
    if monitor.main(["--cases-dir", a.cases_dir, "--db", a.db]) != 0:
        raise RuntimeError("monitor raised ERROR alerts")
    return "no ERROR alerts"


STEPS = [("ingest", step_ingest), ("dbt_build", step_dbt), ("parity", step_parity),
         ("monitor", step_monitor)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases-dir", default="cases")
    ap.add_argument("--db", default="warehouse/recon.duckdb")
    a = ap.parse_args(argv)
    run_ts = dt.datetime.now(dt.timezone.utc).replace(microsecond=0, tzinfo=None)
    for name, fn in STEPS:
        t0 = time.time()
        try:
            detail = fn(a)
            status = "OK"
        except Exception as exc:  # noqa: BLE001 - a failed step must be recorded, then re-raised as exit 1
            detail, status = str(exc), "FAIL"
        if Path(a.db).exists() or name == "ingest":
            log_step(a.db, run_ts, name, status, time.time() - t0, detail)
        print(f"[{status}] {name}: {detail}")
        if status == "FAIL":
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
