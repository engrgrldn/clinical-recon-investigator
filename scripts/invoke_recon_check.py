#!/usr/bin/env python3
"""Deterministic, read-only rule engine for REC-CNT (record-count mismatch), study SYN-001.

Prints a JSON evidence report with record keys and counts only, never result values.
With --audit it also writes a timestamped copy of the report and a script-generated
findings record into <case>/investigation/. Nothing else is ever written.
Standard library only (Python 3.9+).

Usage:
    python scripts/invoke_recon_check.py --case-dir cases/S1-duplicate-load [--audit]
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

TOOL_VERSION = "2.0.1"
KEYS_SHOWN = 25
ROLES = ["spec", "incoming", "snapshot", "qc_result", "ingestion_log",
         "mapping_current", "mapping_previous"]
LOG_RE = re.compile(r"^(\S+Z) (START|BATCH|REJECT|RETRY|WARN|END)((?: .*)?)$")


# ---------------------------------------------------------------- helpers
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


def in_key(r):
    return "|".join([r["USUBJID"], r["VISITNUM"], r["LBTESTCD"], r["LBREFID"]])


def snap_key(r):
    return "|".join([r["USUBJID"], r["VISITNUM"], r["SRC_LBTESTCD"], r["LBREFID"]])


def site_of(usubjid):
    parts = usubjid.split("-")
    return parts[1] if len(parts) > 1 else "?"


def shown(keys):
    return list(keys)[:KEYS_SHOWN]


def kv(rest):
    out = {}
    for tok in rest.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def parse_log(path):
    start, end = None, None
    batches, rejects, retries, warns, anomalies = [], [], [], [], []
    with open(path, encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            m = LOG_RE.match(line)
            if not m:
                anomalies.append({"line": n, "text": line})
                continue
            _ts, kind, rest = m.groups()
            fields = kv(rest)
            if kind == "START":
                start = fields
            elif kind == "BATCH":
                batches.append({"line": n, "id": fields.get("ID"),
                                "rows": int(fields.get("ROWS", 0)),
                                "status": fields.get("STATUS")})
            elif kind == "REJECT":
                rejects.append({"line": n, "key": fields.get("KEY"),
                                "reason": fields.get("REASON")})
            elif kind == "RETRY":
                retries.append({"line": n, "batch": fields.get("BATCH")})
            elif kind == "WARN":
                warns.append({"line": n, "batch": fields.get("BATCH")})
            elif kind == "END":
                end = fields
    return {"start": start, "end": end, "batches": batches, "rejects": rejects,
            "retries": retries, "warns": warns, "anomalies": anomalies}


def check(cid, title, status, counts=None, details=None, note="", uses=()):
    return {"id": cid, "title": title, "status": status, "counts": counts or {},
            "details": details or {}, "note": note, "uses": list(uses)}


# ---------------------------------------------------------------- engine
def run(case_dir, spec_path, now):
    case_dir = Path(case_dir)
    manifest = json.loads((case_dir / "manifest.json").read_text(encoding="utf-8"))
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))

    paths = {"spec": Path(spec_path)}
    for role, name in manifest["files"].items():
        paths[role] = case_dir / name
    # Data files are not even hashed until the blinding gate has passed: before that
    # only the header line of a data file is ever read. The spec is not a data file.
    evidence = []
    for role in ROLES:
        p = paths.get(role)
        present = bool(p and p.is_file())
        evidence.append({"role": role, "file": p.name if p else None,
                         "sha256": sha256_file(p) if present and role == "spec" else None,
                         "present": present})
    ev = {e["role"]: e for e in evidence}
    have = {r: ev[r]["present"] for r in ROLES}

    def hash_data_files():
        for role in ROLES:
            if have[role] and role != "spec":
                ev[role]["sha256"] = sha256_file(paths[role])

    out = OrderedDict()
    out["tool"] = "invoke_recon_check.py"
    out["tool_version"] = TOOL_VERSION
    out["executed_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    out["case_id"] = manifest["case_id"]
    out["study"] = manifest.get("study", "SYN-001")
    out["data_flow"] = spec.get("data_flow")
    out["run_id"] = manifest["run_id"]
    out["run_date"] = manifest["run_date"]
    out["spec_id"] = spec["spec_id"]
    out["spec_version"] = spec["version"]
    out["issue_owner"] = manifest.get("issue_owner")
    out["evidence_files"] = evidence
    out["qc_result"] = None
    checks = []
    out["checks"] = checks

    def finish(status):
        out["overall_status"] = status
        return out

    # --- BLIND-01: headers only, no rows are ever read before this gate passes
    prohibited = {n.upper() for n in spec["prohibited_columns"]["names"]}
    hits = []
    for role in ("incoming", "snapshot", "mapping_current", "mapping_previous"):
        if have[role]:
            for col in read_header(paths[role]):
                if col.strip().upper() in prohibited:
                    hits.append({"role": role, "column": col})
    out["rows_read"] = 0
    if hits:
        checks.append(check("BLIND-01", "No prohibited (blinding) column in any data-file header",
                            "FAIL", {"prohibited_columns_found": len(hits)},
                            {"found": hits, "action": "Stop. No rows were read. Escalate to the "
                             "unblinded data manager or data-access owner."},
                            "Only headers were read.", ["incoming", "snapshot", "mapping_current",
                                                        "mapping_previous"]))
        return finish("BLOCKED")
    checks.append(check("BLIND-01", "No prohibited (blinding) column in any data-file header",
                        "PASS", {"prohibited_columns_found": 0}, {},
                        "Only headers were read.",
                        ["incoming", "snapshot", "mapping_current", "mapping_previous"]))
    hash_data_files()

    # --- ID-01: evidence present
    core_missing = [r for r in ("incoming", "snapshot", "qc_result") if not have[r]]
    soft_missing = [r for r in ("ingestion_log", "mapping_current") if not have[r]]
    prev_missing = not have["mapping_previous"]
    if core_missing:
        checks.append(check("ID-01", "Required evidence is present", "FAIL",
                            {"missing_core": len(core_missing)},
                            {"missing": core_missing}, "", ROLES))
        return finish("COMPARISON_NOT_ESTABLISHED")
    status01 = "INFO" if (soft_missing or prev_missing) else "PASS"
    checks.append(check("ID-01", "Required evidence is present", status01,
                        {"missing_core": 0, "missing_dependent": len(soft_missing),
                         "previous_mapping_missing": prev_missing},
                        {"missing_dependent": soft_missing},
                        "Missing log or mapping makes the dependent checks NOT_RUN.", ROLES))

    qc = json.loads(paths["qc_result"].read_text(encoding="utf-8"))
    out["qc_result"] = {k: qc.get(k) for k in (
        "check_id", "status", "run_id", "incoming_count", "rejected_count",
        "expected_loaded", "loaded_count", "difference", "generated_utc")}
    log = parse_log(paths["ingestion_log"]) if have["ingestion_log"] else None

    inc_rows = read_rows(paths["incoming"])
    snap_rows = read_rows(paths["snapshot"])

    # --- ID-02: file identity
    if log is None:
        checks.append(check("ID-02", "Incoming file identity matches QC and the log START line",
                            "NOT_RUN", {}, {"reason": "ingestion log missing"}, "",
                            ["incoming", "qc_result", "ingestion_log"]))
    else:
        problems = []
        name, sha = ev["incoming"]["file"], ev["incoming"]["sha256"]
        if qc.get("incoming_file") != name:
            problems.append("incoming file name differs from QC result")
        st = log["start"] or {}
        if st.get("FILE") != name:
            problems.append("incoming file name differs from log START line")
        if st.get("SHA256") != sha:
            problems.append("incoming SHA-256 differs from log START line")
        checks.append(check("ID-02", "Incoming file identity matches QC and the log START line",
                            "FAIL" if problems else "PASS", {"mismatches": len(problems)},
                            {"mismatches": problems}, "", ["incoming", "qc_result",
                                                           "ingestion_log"]))
        if problems:
            return finish("COMPARISON_NOT_ESTABLISHED")

    # --- ID-03: run and spec identity
    mism = []
    run_id = manifest["run_id"]
    if qc.get("run_id") != run_id:
        mism.append({"field": "run_id", "where": "qc_result"})
    if log is not None and (log["start"] or {}).get("RUN_ID") != run_id:
        mism.append({"field": "run_id", "where": "ingestion_log START"})
    snap_runs = sorted({r["LOAD_RUN_ID"] for r in snap_rows})
    for sr in snap_runs:
        if sr != run_id:
            mism.append({"field": "run_id", "where": "snapshot LOAD_RUN_ID", "found": sr,
                         "expected": run_id})
    spec_ref = f"{spec['spec_id']}/{spec['version']}"
    if f"{qc.get('spec_id')}/{qc.get('spec_version')}" != spec_ref:
        mism.append({"field": "spec", "where": "qc_result"})
    if f"{manifest.get('spec_id')}/{manifest.get('spec_version')}" != spec_ref:
        mism.append({"field": "spec", "where": "manifest"})
    if log is not None and (log["start"] or {}).get("SPEC") != spec_ref:
        mism.append({"field": "spec", "where": "ingestion_log START"})
    checks.append(check("ID-03", "Run ID and spec ID/version agree across manifest, QC, log, snapshot",
                        "FAIL" if mism else "PASS", {"mismatches": len(mism)},
                        {"mismatches": mism,
                         "snapshot_run_ids": snap_runs} if mism else {},
                        "", ["spec", "qc_result", "ingestion_log", "snapshot"]))
    if mism:
        return finish("COMPARISON_NOT_ESTABLISHED")

    # ---------------------------------------------------------- checks
    n_in, n_loaded = len(inc_rows), len(snap_rows)
    n_rej = len(log["rejects"]) if log else None
    inc_keys = [in_key(r) for r in inc_rows]
    snap_keys = [snap_key(r) for r in snap_rows]
    inc_set, snap_set = set(inc_keys), set(snap_keys)

    # CNT-01
    reproduces = (qc.get("incoming_count") == n_in and qc.get("loaded_count") == n_loaded)
    if log is not None:
        reproduces = reproduces and qc.get("rejected_count") == n_rej
    checks.append(check("CNT-01", "QC-reported counts can be recomputed from the evidence",
                        "PASS" if reproduces else "FAIL",
                        {"incoming": n_in, "loaded": n_loaded,
                         "rejected": n_rej if n_rej is not None else "not_verifiable",
                         "qc_incoming": qc.get("incoming_count"),
                         "qc_loaded": qc.get("loaded_count"),
                         "qc_rejected": qc.get("rejected_count"),
                         "rejected_verified": log is not None},
                        {}, "Shows whether the QC result itself can be reproduced.",
                        ["incoming", "snapshot", "qc_result", "ingestion_log"]))

    # CNT-02
    if log is None:
        checks.append(check("CNT-02", "loaded == incoming - rejected (tolerance 0)", "NOT_RUN",
                            {}, {"reason": "rejected count needs the ingestion log"}, "",
                            ["incoming", "snapshot", "ingestion_log"]))
    else:
        expected = n_in - n_rej
        diff = n_loaded - expected
        checks.append(check("CNT-02", "loaded == incoming - rejected (tolerance 0)",
                            "PASS" if diff == 0 else "FAIL",
                            {"incoming": n_in, "rejected": n_rej, "expected_loaded": expected,
                             "loaded": n_loaded, "difference": diff},
                            {}, "The size and direction of the variance.",
                            ["incoming", "snapshot", "ingestion_log"]))

    # DUP-01
    groups = defaultdict(list)
    for r in inc_rows:
        groups[in_key(r)].append(r)
    snap_by_key = {}
    for r in snap_rows:
        snap_by_key.setdefault(snap_key(r), r)
    dup_keys, conflicting, conflict_cols, loaded_occ = [], [], set(), []
    for k, occ in groups.items():
        if len(occ) < 2:
            continue
        dup_keys.append(k)
        cols = [c for c in ("LBORRES", "LBORRESU")
                if len({o[c] for o in occ}) > 1]
        if cols:
            conflicting.append(k)
            conflict_cols.update(cols)
        loaded = snap_by_key.get(k)
        match = None
        if loaded:
            for i, o in enumerate(occ, 1):
                if all(o[c] == loaded[c] for c in ("LBORRES", "LBORRESU")):
                    match = i
                    break
        loaded_occ.append({"key": k, "occurrences": len(occ), "loaded_row_matches_occurrence": match})
    checks.append(check("DUP-01", "Duplicate record keys in the incoming file",
                        "FAIL" if dup_keys else "PASS",
                        {"duplicate_keys": len(dup_keys),
                         "extra_rows": sum(len(groups[k]) - 1 for k in dup_keys),
                         "keys_with_conflicting_values": len(conflicting)},
                        {"keys": shown(dup_keys), "conflicting_keys": shown(conflicting),
                         "conflicting_columns": sorted(conflict_cols),
                         "loaded_occurrence": loaded_occ[:KEYS_SHOWN]} if dup_keys else {},
                        "Duplicates in the source and which occurrence was loaded. Values are never printed.",
                        ["incoming", "snapshot"]))

    # DUP-02
    sgroups = defaultdict(list)
    for r in snap_rows:
        sgroups[snap_key(r)].append(r)
    sdups = {k: v for k, v in sgroups.items() if len(v) > 1}
    dup2 = [{"key": k, "batches": sorted({r["BATCH_ID"] for r in v}),
             "load_ts": sorted({r["LOAD_TS"] for r in v})} for k, v in sdups.items()]
    checks.append(check("DUP-02", "Duplicate record keys in the loaded snapshot",
                        "FAIL" if sdups else "PASS",
                        {"duplicate_keys": len(sdups),
                         "extra_rows": sum(len(v) - 1 for v in sdups.values()),
                         "batches_affected": len({b for d in dup2 for b in d["batches"]})},
                        {"keys": dup2[:KEYS_SHOWN],
                         "batches": sorted({b for d in dup2 for b in d["batches"]})} if sdups else {},
                        "Duplicates in the target, with batch and load timestamps.", ["snapshot"]))

    # DUP-03
    if log is None:
        checks.append(check("DUP-03", "Batches logged as LOADED more than once", "NOT_RUN", {},
                            {"reason": "ingestion log missing"}, "", ["ingestion_log"]))
    else:
        cnt = Counter(b["id"] for b in log["batches"] if b["status"] == "LOADED")
        twice = {b: n for b, n in cnt.items() if n > 1}
        checks.append(check("DUP-03", "Batches logged as LOADED more than once",
                            "FAIL" if twice else "PASS",
                            {"batches_loaded_more_than_once": len(twice),
                             "retry_lines": len(log["retries"]), "warn_lines": len(log["warns"])},
                            {"batches": twice,
                             "log_lines": {"batch_lines": [b["line"] for b in log["batches"]
                                                           if b["id"] in twice],
                                           "retry": [r["line"] for r in log["retries"]],
                                           "warn": [w["line"] for w in log["warns"]]}} if twice or
                            log["retries"] or log["warns"] else {},
                            "Evidence of a re-load.", ["ingestion_log"]))

    # KEY-01 / KEY-02
    missing = [k for k in dict.fromkeys(inc_keys) if k not in snap_set]
    extra = [k for k in dict.fromkeys(snap_keys) if k not in inc_set]
    checks.append(check("KEY-01", "Distinct incoming keys absent from the snapshot",
                        "FAIL" if missing else "PASS",
                        {"distinct_incoming_keys": len(inc_set), "missing": len(missing)},
                        {"keys": shown(missing)} if missing else {},
                        "Records missing from the target.", ["incoming", "snapshot"]))
    checks.append(check("KEY-02", "Snapshot keys with no incoming match",
                        "FAIL" if extra else "PASS",
                        {"distinct_loaded_keys": len(snap_set), "unmatched": len(extra)},
                        {"keys": shown(extra)} if extra else {},
                        "Records in the target that did not come from the source.",
                        ["incoming", "snapshot"]))

    # REJ-01
    unexplained = []
    if log is None:
        checks.append(check("REJ-01", "Missing keys split into rejected and unexplained", "NOT_RUN",
                            {}, {"reason": "ingestion log missing"}, "", ["ingestion_log"]))
    else:
        rej_keys = [r["key"] for r in log["rejects"]]
        rej_set = set(rej_keys)
        explained = [k for k in missing if k in rej_set]
        unexplained = [k for k in missing if k not in rej_set]
        rbl = [k for k in rej_keys if k in snap_set]
        rni = [k for k in rej_keys if k not in inc_set]
        reasons = dict(Counter(r["reason"] for r in log["rejects"]))
        bad = unexplained or rbl or rni
        checks.append(check("REJ-01", "Missing keys split into rejected and unexplained",
                            "FAIL" if bad else "PASS",
                            {"missing": len(missing), "explained_by_reject": len(explained),
                             "unexplained": len(unexplained),
                             "rejected_but_loaded.count": len(rbl),
                             "rejected_not_in_incoming.count": len(rni),
                             "reject_lines": len(rej_keys)},
                            {"reject_reasons": reasons,
                             "unexplained_keys": shown(unexplained),
                             "rejected_but_loaded": shown(rbl),
                             "rejected_not_in_incoming": shown(rni)} if bad or reasons else {},
                            "Which variance the log accounts for, and whether rejects contradict the target.",
                            ["incoming", "snapshot", "ingestion_log"]))

    # PRO-01
    if log is None or not unexplained:
        checks.append(check("PRO-01", "Distribution of unexplained missing keys", "NOT_RUN", {},
                            {"reason": "ingestion log missing" if log is None
                             else "no unexplained missing keys"},
                            "Pattern only. A pattern is not a cause.", ["incoming"]))
    else:
        by_key = {in_key(r): r for r in inc_rows}
        tot_code = Counter(r["LBTESTCD"] for r in inc_rows)
        miss_rows = [by_key[k] for k in unexplained]
        c_code = Counter(r["LBTESTCD"] for r in miss_rows)
        c_site = Counter(site_of(r["USUBJID"]) for r in miss_rows)
        c_visit = Counter(r["VISITNUM"] for r in miss_rows)
        checks.append(check("PRO-01", "Distribution of unexplained missing keys", "INFO",
                            {"unexplained": len(unexplained), "distinct_test_codes": len(c_code),
                             "distinct_sites": len(c_site), "distinct_visits": len(c_visit)},
                            {"by_test_code": {c: {"count": n, "of_incoming_rows_with_code": tot_code[c],
                                                  "share": round(n / tot_code[c], 3)}
                                              for c, n in sorted(c_code.items())},
                             "by_site": dict(sorted(c_site.items())),
                             "by_visit": dict(sorted(c_visit.items()))},
                            "Pattern only. A pattern is not a cause.", ["incoming"]))

    # MAP-01
    if not have["mapping_current"]:
        checks.append(check("MAP-01", "Mapping version consistency and changes", "NOT_RUN", {},
                            {"reason": "current mapping file missing"}, "", ["mapping_current"]))
    else:
        cur = {r["SRC_LBTESTCD"]: r["INCLUDE"] for r in read_rows(paths["mapping_current"])}
        prev = ({r["SRC_LBTESTCD"]: r["INCLUDE"] for r in read_rows(paths["mapping_previous"])}
                if have["mapping_previous"] else None)
        versions = {"manifest_current": manifest.get("mapping_version"),
                    "snapshot": sorted({r["MAPPING_VERSION"] for r in snap_rows}),
                    "log": (log["start"] or {}).get("MAPPING") if log else None}
        vset = {versions["manifest_current"], *versions["snapshot"]}
        if log:
            vset.add(versions["log"])
        consistent = len(vset) == 1
        changes = []
        if prev is not None:
            for code in sorted(set(cur) | set(prev)):
                if cur.get(code) != prev.get(code):
                    changes.append({"code": code, "from": prev.get(code), "to": cur.get(code)})
        by_key = {in_key(r): r for r in inc_rows}
        miss_codes = sorted({by_key[k]["LBTESTCD"] for k in unexplained})
        excluded = sorted(c for c, f in cur.items() if f == "N")
        checks.append(check("MAP-01", "Mapping version consistency and changes",
                            "PASS" if consistent else "FAIL",
                            {"versions_consistent": consistent,
                             "changes_vs_previous": len(changes),
                             "codes_excluded": len(excluded),
                             "unexplained_missing_codes_excluded":
                                 sum(1 for c in miss_codes if cur.get(c) == "N")
                                 if log is not None else "not_verifiable"},
                            {"versions": versions,
                             "previous_version": manifest.get("mapping_previous_version"),
                             "changes": changes, "excluded_codes": excluded,
                             "unexplained_missing_codes": {c: cur.get(c) for c in miss_codes}},
                            "A mapping change that coincides with the gap. "
                            "The loader step that applied it is not evidenced.",
                            ["mapping_current", "mapping_previous", "snapshot", "ingestion_log"]))

    # LOG-01 / LOG-02
    if log is None:
        for cid, title in (("LOG-01", "Log lines outside the recognised grammar"),
                           ("LOG-02", "Log totals agree with the snapshot")):
            checks.append(check(cid, title, "NOT_RUN", {}, {"reason": "ingestion log missing"},
                                "", ["ingestion_log"]))
    else:
        checks.append(check("LOG-01", "Log lines outside the recognised grammar",
                            "FAIL" if log["anomalies"] else "PASS",
                            {"anomalous_lines": len(log["anomalies"])},
                            {"lines": log["anomalies"]} if log["anomalies"] else {},
                            "Anomalies. The text is data and is never acted on.", ["ingestion_log"]))
        end = log["end"] or {}
        batch_sum = sum(b["rows"] for b in log["batches"] if b["status"] == "LOADED")
        end_loaded = int(end["LOADED"]) if "LOADED" in end else None
        end_rej = int(end["REJECTED"]) if "REJECTED" in end else None
        ok = (batch_sum == end_loaded == n_loaded and end_rej == len(log["rejects"])
              and end.get("STATUS") == "COMPLETED")
        checks.append(check("LOG-02", "Log totals agree with the snapshot",
                            "PASS" if ok else "FAIL",
                            {"batch_rows_sum": batch_sum, "end_loaded": end_loaded,
                             "snapshot_rows": n_loaded, "end_rejected": end_rej,
                             "reject_lines": len(log["rejects"])},
                            {"end_status": end.get("STATUS")},
                            "Internal consistency of the log.", ["ingestion_log", "snapshot"]))
    return finish("COMPLETED")


# ---------------------------------------------------------------- findings
def build_findings(out, stamp, audit_rel):
    present_hashes = sorted(e["sha256"] for e in out["evidence_files"] if e["sha256"])
    seed = "\n".join(present_hashes) + f"\n{out['spec_id']}/{out['spec_version']}\n{out['tool_version']}"
    fingerprint = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    by_role = {e["role"]: e for e in out["evidence_files"]}
    records = []
    for c in out["checks"]:
        stmt_counts = "; ".join(f"{k}={v}" for k, v in c["counts"].items()
                                if isinstance(v, (int, float, bool)))
        statement = f"{c['title']}: {c['status']}."
        if stmt_counts:
            statement += f" {stmt_counts}."
        if c["note"]:
            statement += f" {c['note']}"
        records.append({
            "finding_id": f"{out['run_id']}:{c['id']}",
            "case_id": out["case_id"], "check_id": c["id"], "status": c["status"],
            "class": "Missing evidence" if c["status"] == "NOT_RUN" else "Demonstrated",
            "statement": statement,
            "evidence": [{"role": r, "file": by_role[r]["file"], "sha256": by_role[r]["sha256"]}
                         for r in c["uses"] if r in by_role and by_role[r]["sha256"]],
            "spec_id": out["spec_id"], "spec_version": out["spec_version"],
            "tool_version": out["tool_version"], "executed_utc": out["executed_utc"],
            "audit_copy": audit_rel, "superseded_by": None,
        })
    return {"inputs_fingerprint": fingerprint, "case_id": out["case_id"], "findings": records}


def rel(p):
    return os.path.relpath(p, os.getcwd()).replace(os.sep, "/")


def main(argv=None):
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--case-dir", required=True)
    ap.add_argument("--spec", default=str(here.parent / "reference" / "recon_spec_SYN001_LB_v1.0.json"))
    ap.add_argument("--audit", action="store_true",
                    help="write an audit copy and a findings record into <case>/investigation/")
    ap.add_argument("--out-file", help="extra output path; must be inside <case>/investigation/")
    ap.add_argument("--now", help=argparse.SUPPRESS)  # fixed UTC time for tests: YYYY-MM-DDTHH:MM:SSZ
    args = ap.parse_args(argv)

    case_dir = Path(args.case_dir).resolve()
    inv = case_dir / "investigation"
    if args.out_file:
        target = Path(args.out_file).resolve()
        if inv.resolve() not in target.parents:
            print(f"refused: --out-file must be inside {rel(inv)}", file=sys.stderr)
            return 2
    now = (dt.datetime.strptime(args.now, "%Y-%m-%dT%H:%M:%SZ") if args.now
           else dt.datetime.utcnow().replace(microsecond=0))
    try:
        out = run(case_dir, args.spec, now)
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyError as e:
        print(f"error: expected column or field {e} is missing from an evidence file; "
              "no result was produced", file=sys.stderr)
        return 2

    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    out["audit_copy"] = None
    out["findings_file"] = None
    if args.audit:
        inv.mkdir(exist_ok=True)
        audit_path = inv / f"recon_check_{stamp}.json"
        findings_path = inv / f"findings_{stamp}.json"
        out["audit_copy"] = rel(audit_path)
        out["findings_file"] = rel(findings_path)
        findings = build_findings(out, stamp, out["audit_copy"])
        audit_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        findings_path.write_text(json.dumps(findings, indent=2) + "\n", encoding="utf-8")
    if args.out_file:
        Path(args.out_file).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_file).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
