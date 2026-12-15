#!/usr/bin/env python3
"""Layer 1: idempotent loader. Evidence cases -> DuckDB `raw` schema.

Design rules (they mirror the investigator's guardrails):
  * Blinding gate first. Only CSV headers are read until the gate passes. If any data-file
    header holds a prohibited column, NOTHING from that case's data files is loaded; only the
    gate result and the evidence-file ledger are written.
  * Result values (LBORRES, LBORRESU) are never stored. Only a SHA-256 of the pair is kept, which
    is enough to tell whether two rows carry the same result without exposing it.
  * Idempotent. Re-running a case deletes its rows and re-inserts them in one transaction.
  * Log text is data. Lines outside the grammar are stored as UNRECOGNISED and never interpreted.

Usage:
    python -m pipeline.ingest --cases-dir cases --db warehouse/recon.duckdb
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

import duckdb

SPEC_DEFAULT = Path("reference/recon_spec_SYN001_LB_v1.0.json")
DATA_ROLES = ("incoming", "snapshot", "mapping_current", "mapping_previous")
LOG_RE = re.compile(r"^(\S+Z) (START|BATCH|REJECT|RETRY|WARN|END)((?: .*)?)$")

DDL = """
CREATE SCHEMA IF NOT EXISTS raw;
CREATE TABLE IF NOT EXISTS raw.case_gate (
    case_id VARCHAR PRIMARY KEY, blind_status VARCHAR, prohibited_columns VARCHAR, loaded_at TIMESTAMP);
CREATE TABLE IF NOT EXISTS raw.evidence_files (
    case_id VARCHAR, role VARCHAR, file_name VARCHAR, sha256 VARCHAR, bytes BIGINT,
    present BOOLEAN, load_status VARCHAR, loaded_at TIMESTAMP);
CREATE TABLE IF NOT EXISTS raw.manifest (
    case_id VARCHAR PRIMARY KEY, study VARCHAR, run_id VARCHAR, run_date DATE, spec_id VARCHAR,
    spec_version VARCHAR, mapping_version VARCHAR, mapping_previous_version VARCHAR,
    issue_owner VARCHAR);
CREATE TABLE IF NOT EXISTS raw.qc_result (
    case_id VARCHAR PRIMARY KEY, check_id VARCHAR, status VARCHAR, run_id VARCHAR,
    spec_id VARCHAR, spec_version VARCHAR, incoming_file VARCHAR, incoming_count INTEGER,
    loaded_count INTEGER, rejected_count INTEGER, expected_loaded INTEGER, difference INTEGER);
CREATE TABLE IF NOT EXISTS raw.incoming (
    case_id VARCHAR, row_num INTEGER, usubjid VARCHAR, visitnum VARCHAR, lbtestcd VARCHAR,
    lbrefid VARCHAR, result_hash VARCHAR);
CREATE TABLE IF NOT EXISTS raw.snapshot (
    case_id VARCHAR, row_num INTEGER, usubjid VARCHAR, visitnum VARCHAR, src_lbtestcd VARCHAR,
    lbrefid VARCHAR, result_hash VARCHAR, load_run_id VARCHAR, batch_id VARCHAR,
    load_ts VARCHAR, mapping_version VARCHAR);
CREATE TABLE IF NOT EXISTS raw.mapping (
    case_id VARCHAR, role VARCHAR, src_lbtestcd VARCHAR, lbtestcd VARCHAR, include VARCHAR);
CREATE TABLE IF NOT EXISTS raw.ingest_log (
    case_id VARCHAR, line_no INTEGER, ts VARCHAR, line_type VARCHAR, text VARCHAR,
    run_id VARCHAR, file_name VARCHAR, file_sha256 VARCHAR, spec VARCHAR, mapping_version VARCHAR,
    batch_id VARCHAR, batch_rows INTEGER, line_status VARCHAR,
    reject_key VARCHAR, reject_reason VARCHAR, end_loaded INTEGER, end_rejected INTEGER);
"""
CASE_TABLES = ("case_gate", "evidence_files", "manifest", "qc_result", "incoming", "snapshot",
               "mapping", "ingest_log")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def read_header(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return next(csv.reader(f), [])


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def result_hash(row):
    return hashlib.sha256(f"{row['LBORRES']}|{row['LBORRESU']}".encode("utf-8")).hexdigest()


def kv(rest):
    out = {}
    for tok in rest.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def parse_log_rows(case_id, path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            m = LOG_RE.match(line)
            if not m:
                rows.append((case_id, n, None, "UNRECOGNISED", line) + (None,) * 12)
                continue
            ts, kind, rest = m.groups()
            k = kv(rest)
            spec = k.get("SPEC")
            rows.append((
                case_id, n, ts, kind, line,
                k.get("RUN_ID"), k.get("FILE"), k.get("SHA256"), spec, k.get("MAPPING"),
                k.get("ID") if kind == "BATCH" else k.get("BATCH"),
                int(k["ROWS"]) if kind == "BATCH" and "ROWS" in k else None,
                k.get("STATUS") if kind in ("BATCH", "END") else None,
                k.get("KEY"), k.get("REASON"),
                int(k["LOADED"]) if kind == "END" and "LOADED" in k else None,
                int(k["REJECTED"]) if kind == "END" and "REJECTED" in k else None))
    return rows


def load_case(con, case_dir, spec, now):
    case_dir = Path(case_dir)
    manifest = json.loads((case_dir / "manifest.json").read_text(encoding="utf-8"))
    case_id = manifest["case_id"]
    paths = {role: case_dir / name for role, name in manifest["files"].items()}
    prohibited = {c.upper() for c in spec["prohibited_columns"]["names"]}

    # --- Gate: headers only ---------------------------------------------------------------
    flagged = []
    for role in DATA_ROLES:
        p = paths.get(role)
        if p and p.is_file():
            hit = sorted(c for c in read_header(p) if c.strip().upper() in prohibited)
            flagged += [f"{role}:{c}" for c in hit]
    blocked = bool(flagged)

    con.execute("BEGIN")
    try:
        for t in CASE_TABLES:
            con.execute(f"DELETE FROM raw.{t} WHERE case_id = ?", [case_id])
        con.execute("INSERT INTO raw.case_gate VALUES (?,?,?,?)",
                    [case_id, "FAIL" if blocked else "PASS", ";".join(flagged) or None, now])

        ledger = []
        for role, p in paths.items():
            present = p.is_file()
            if not present:
                status = "MISSING"
            elif blocked and role in DATA_ROLES:
                status = "BLOCKED_NOT_READ"
            else:
                status = "LOADED"
            digest = sha256_file(p) if present and status == "LOADED" else None
            size = p.stat().st_size if present and status == "LOADED" else None
            ledger.append((case_id, role, p.name, digest, size, present, status, now))
        con.executemany("INSERT INTO raw.evidence_files VALUES (?,?,?,?,?,?,?,?)", ledger)

        if blocked:
            con.execute("COMMIT")
            return {"case_id": case_id, "gate": "FAIL", "rows": 0}

        con.execute("INSERT INTO raw.manifest VALUES (?,?,?,?,?,?,?,?,?)", [
            case_id, manifest.get("study"), manifest.get("run_id"), manifest.get("run_date"),
            manifest.get("spec_id"), manifest.get("spec_version"), manifest.get("mapping_version"),
            manifest.get("mapping_previous_version"), manifest.get("issue_owner")])

        if paths["qc_result"].is_file():
            q = json.loads(paths["qc_result"].read_text(encoding="utf-8"))
            con.execute("INSERT INTO raw.qc_result VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
                case_id, q.get("check_id"), q.get("status"), q.get("run_id"), q.get("spec_id"),
                q.get("spec_version"), q.get("incoming_file"), q.get("incoming_count"),
                q.get("loaded_count"), q.get("rejected_count"), q.get("expected_loaded"),
                q.get("difference")])

        n_rows = 0
        if paths["incoming"].is_file():
            rows = [(case_id, i, r["USUBJID"], r["VISITNUM"], r["LBTESTCD"], r["LBREFID"],
                     result_hash(r)) for i, r in enumerate(read_rows(paths["incoming"]), 1)]
            con.executemany("INSERT INTO raw.incoming VALUES (?,?,?,?,?,?,?)", rows)
            n_rows += len(rows)
        if paths["snapshot"].is_file():
            rows = [(case_id, i, r["USUBJID"], r["VISITNUM"], r["SRC_LBTESTCD"], r["LBREFID"],
                     result_hash(r), r["LOAD_RUN_ID"], r["BATCH_ID"], r["LOAD_TS"],
                     r["MAPPING_VERSION"]) for i, r in enumerate(read_rows(paths["snapshot"]), 1)]
            con.executemany("INSERT INTO raw.snapshot VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
            n_rows += len(rows)
        for role in ("mapping_current", "mapping_previous"):
            if paths.get(role) and paths[role].is_file():
                rows = [(case_id, role, r["SRC_LBTESTCD"], r["LBTESTCD"], r["INCLUDE"])
                        for r in read_rows(paths[role])]
                con.executemany("INSERT INTO raw.mapping VALUES (?,?,?,?,?)", rows)
        if paths.get("ingestion_log") and paths["ingestion_log"].is_file():
            rows = parse_log_rows(case_id, paths["ingestion_log"])
            con.executemany("INSERT INTO raw.ingest_log VALUES "
                            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        con.execute("COMMIT")
        return {"case_id": case_id, "gate": "PASS", "rows": n_rows}
    except Exception:
        con.execute("ROLLBACK")
        raise


def ingest_all(cases_dir, db_path, spec_path=SPEC_DEFAULT, now=None):
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0, tzinfo=None)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        con.execute(DDL)
        results = []
        for manifest in sorted(Path(cases_dir).glob("*/manifest.json")):
            results.append(load_case(con, manifest.parent, spec, now))
        return results
    finally:
        con.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases-dir", default="cases")
    ap.add_argument("--db", default="warehouse/recon.duckdb")
    ap.add_argument("--spec", default=str(SPEC_DEFAULT))
    a = ap.parse_args(argv)
    results = ingest_all(a.cases_dir, a.db, a.spec)
    for r in results:
        print(f"{r['case_id']:28s} gate={r['gate']:7s} rows_loaded={r['rows']}")
    print(f"{len(results)} cases loaded into {a.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
