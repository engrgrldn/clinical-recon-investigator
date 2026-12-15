#!/usr/bin/env python3
"""Cross-check: the SQL marts (or the PySpark job) must agree with the Python rule engine.

Two independent implementations of the same rule catalogue (reference/validated_rules.md):
  * scripts/invoke_recon_check.py  - reads the evidence files directly
  * dbt_recon marts                - SQL over the loaded warehouse
Any disagreement on a gate, check status or count is a defect in one of them. Exit code 1 on any.

Usage: python -m clinical_recon.parity --cases-dir cases --db warehouse/recon.duckdb [--backend spark]
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import duckdb

from clinical_recon import settings


# (engine check id, engine counts key or None for the status, fct_reconciliation column)
COMPARE = [
    ("CNT-01", None, "cnt01_status"),
    ("CNT-02", None, "cnt02_status"), ("CNT-02", "expected_loaded", "cnt02_expected_loaded"),
    ("CNT-02", "difference", "cnt02_difference"),
    ("DUP-01", None, "dup01_status"), ("DUP-01", "duplicate_keys", "dup01_duplicate_keys"),
    ("DUP-01", "extra_rows", "dup01_extra_rows"),
    ("DUP-01", "keys_with_conflicting_values", "dup01_conflicting_keys"),
    ("DUP-02", None, "dup02_status"), ("DUP-02", "duplicate_keys", "dup02_duplicate_keys"),
    ("DUP-02", "extra_rows", "dup02_extra_rows"),
    ("DUP-03", None, "dup03_status"),
    ("DUP-03", "batches_loaded_more_than_once", "dup03_batches_loaded_more_than_once"),
    ("DUP-03", "retry_lines", "dup03_retry_lines"), ("DUP-03", "warn_lines", "dup03_warn_lines"),
    ("KEY-01", None, "key01_status"), ("KEY-01", "missing", "key01_missing"),
    ("KEY-02", None, "key02_status"), ("KEY-02", "unmatched", "key02_unmatched"),
    ("REJ-01", None, "rej01_status"), ("REJ-01", "explained_by_reject", "rej01_explained"),
    ("REJ-01", "unexplained", "rej01_unexplained"),
    ("REJ-01", "rejected_but_loaded.count", "rej01_rejected_but_loaded"),
    ("REJ-01", "rejected_not_in_incoming.count", "rej01_rejected_not_in_incoming"),
    ("MAP-01", None, "map01_status"), ("MAP-01", "versions_consistent", "map01_versions_consistent"),
    ("MAP-01", "changes_vs_previous", "map01_changes_vs_previous"),
    ("MAP-01", "codes_excluded", "map01_codes_excluded"),
    ("MAP-01", "unexplained_missing_codes_excluded", "map01_unexplained_missing_codes_excluded"),
    ("LOG-01", None, "log01_status"), ("LOG-01", "anomalous_lines", "log01_anomalous_lines"),
    ("LOG-02", None, "log02_status"),
]
GATES = [("ID-01", "id01_status"), ("ID-02", "id02_status"), ("ID-03", "id03_status")]


def run_engine(case_dir):
    p = subprocess.run([sys.executable, "-I", str(settings.engine_script()), "--case-dir", str(case_dir)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"engine failed on {case_dir}: {p.stderr.strip()[:300]}")
    return json.loads(p.stdout)


def compare_case(engine_out, row):
    """Return a list of human-readable mismatches for one case."""
    bad = []
    if engine_out["overall_status"] != row["overall_status"]:
        bad.append(f"overall_status engine={engine_out['overall_status']} sql={row['overall_status']}")
    by_id = {c["id"]: c for c in engine_out["checks"]}
    blind = by_id.get("BLIND-01", {}).get("status")
    if blind and blind != row["blind_status"]:
        bad.append(f"BLIND-01 engine={blind} sql={row['blind_status']}")
    for cid, col in GATES:
        e = by_id.get(cid, {}).get("status")
        if e != row[col]:
            bad.append(f"{cid} engine={e} sql={row[col]}")
    for cid, key, col in COMPARE:
        c = by_id.get(cid)
        e = None if c is None else (c["status"] if key is None else c["counts"].get(key))
        s = row[col]
        if e == "not_verifiable":
            e = None
        if isinstance(e, bool) or isinstance(s, bool):
            e, s = (None if e is None else bool(e)), (None if s is None else bool(s))
        if e != s:
            bad.append(f"{cid}{'.' + key if key else ''} engine={e!r} sql={s!r}")
    return bad


def rows_duckdb(db):
    con = duckdb.connect(db, read_only=True)
    try:
        cur = con.execute("select * from marts.fct_reconciliation order by case_id")
        cols = [d[0] for d in cur.description]
        return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}
    finally:
        con.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases-dir", default="cases")
    ap.add_argument("--db", default="warehouse/recon.duckdb")
    ap.add_argument("--backend", choices=["duckdb", "spark"], default="duckdb",
                    help="duckdb: compare the dbt marts in --db. spark: run the PySpark job and compare it")
    a = ap.parse_args(argv)
    if a.backend == "spark":
        from clinical_recon import spark_pipeline
        rows = spark_pipeline.reconciliation_rows(a.cases_dir)
    else:
        rows = rows_duckdb(a.db)
    failures = 0
    for case_dir in sorted(Path(a.cases_dir).glob("*/manifest.json")):
        case_dir = case_dir.parent
        case_id = json.loads((case_dir / "manifest.json").read_text())["case_id"]
        if case_id not in rows:
            print(f"FAIL {case_id}: missing from the {a.backend} output")
            failures += 1
            continue
        bad = compare_case(run_engine(case_dir), rows[case_id])
        print(f"{'PASS' if not bad else 'FAIL'} {case_id}" + ("" if not bad else ": " + "; ".join(bad)))
        failures += bool(bad)
    print(f"{len(rows)} cases compared against the {a.backend} backend, {failures} with differences")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
