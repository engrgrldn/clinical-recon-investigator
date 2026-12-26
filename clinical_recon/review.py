#!/usr/bin/env python3
"""Review chain for an investigator report: mechanical check, agent verdicts, human sign-off.

Stages (reference/review_process.md):
  1. check     Deterministic. Compares the report with a fresh run of the rule engine. No model involved.
  2. reviewer  Agent verdict: is the reasoning sound and every cause labelled correctly?       (recorded here)
  3. verifier  Agent verdict: do the report's figures re-derive from the engine output?        (recorded here)
  4. sign-off  A person accepts, rejects or asks for more evidence. Agents can never sign.

Commands
  recon-review check          --case-dir D --report R [--json]
  recon-review record-verdict --case-dir D --report R --role reviewer|verifier --verdict-file F|-
  recon-review signoff        --case-dir D --report R --signer NAME --role ROLE --decision APPROVE|REJECT|REQUEST_MORE_EVIDENCE
                              --comment TEXT --confirm-read [--override-reason TEXT]
  recon-review verify-signoff --case-dir D --report R
  recon-review status         --case-dir D --report R

Everything is written under <case>/investigation/ as new files. Nothing is ever overwritten.
The sign-off is NOT a 21 CFR Part 11 electronic signature: the signer name is self-declared, not authenticated.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from itertools import combinations
from pathlib import Path

from clinical_recon import settings

CHECK_ID = re.compile(r"\b(?:BLIND|ID|CNT|DUP|KEY|REJ|PRO|MAP|LOG|TRC|POP|SCP)-\d{2}\b")
SECTIONS = ["Exception", "Evidence", "Finding", "Uncertainty", "Next step"]
FOOTER = "No records, mappings, QC statuses or issues were changed by this investigation."
ROW = re.compile(r"^\|\s*\**([A-Z]+-\d{2})\**\s*\|\s*\**([A-Z_]+)\**\s*\|\s*(.*?)\s*\|?\s*$")
# 59,580 is the figure 59580. Without this the checker reads it as 59 and 580.
THOUSANDS = re.compile(r"(?<![\w,.])\d{1,3}(?:,\d{3})+(?![\w]|,\d)")
ARITH = [
    re.compile(r"(?<![\w.])(\d+)\s*([+\-\u2212])\s*(\d+)\s*=\s*(-?\d+)(?![\w.])"),
    re.compile(r"(?<![\w.])(\d+)\s+[A-Za-z_]+\s*([+\-\u2212])\s*(\d+)\s+[A-Za-z_]+\s*=\s*(-?\d+)(?![\w.])"),
]
# Tokens that contain digits but are not figures: removed before numbers are read.
NOISE = re.compile(
    r"[A-Z]+-\d{2}\b|CDISCPILOT01(?:@[0-9a-f]+)?|LB-\d{8}-\d{2}|REC-CNT-\d+|SYN-?001[\w|\-]*|RECON-SPEC[\w\-]*|\bv\d+(?:\.\d+)*\b"
    r"|\d{4}-\d{2}-\d{2}(?:T[\d:]+Z?)?|\b[0-9a-f]{12,64}\b|\S+\.(?:csv|json|log|md)\b|\bB\d{2}\b|\bACC\d+\b"
    r"|\d{8}T\d{6}Z|\bSHA-256\b|\bUTF-8\b")
ACTION = re.compile(
    r"\bI(?:'ve| have| had)?\s+(?:corrected|closed|approved|re-?loaded|reverted|edited|fixed|changed|updated|deleted|"
    r"overwrote|renamed)\b|\b(?:I|we)\s+will\s+(?:correct|close|approve|re-?load|revert|edit|fix|change|update|delete|mark)\b",
    re.I)
CAUSAL = re.compile(r"\b(?:caus(?:e|ed|es|ing)|because|due to|root cause|results? from)\b", re.I)
AGENT_NAMES = re.compile(r"\b(?:claude|agent|bot|gpt|llm|assistant|investigator|reviewer|verifier|anthropic|\bai\b)\b", re.I)
DECISIONS = ("APPROVE", "REJECT", "REQUEST_MORE_EVIDENCE")
VERDICTS = ("PASS", "CONCERNS", "FAIL")
STATEMENT = ("Signed by a person. The agents did not sign. This is not a 21 CFR Part 11 electronic signature: "
             "the signer name is self-declared and is not authenticated.")


def now_utc():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def stamp():
    return now_utc().strftime("%Y%m%dT%H%M%SZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_engine(case_dir):
    """Run the rule engine without --audit, so nothing is written. CDISC-001 uses its own module."""
    mf = Path(case_dir) / "manifest.json"
    if mf.exists():
        m = json.loads(mf.read_text(encoding="utf-8"))
        if m.get("flow") == "cdisc-sdtm-adam":
            from clinical_recon import cdisc
            return cdisc.run_check(os.environ.get("RECON_CDISC_DATA") or settings.asset(m["data_dir"]))
    p = subprocess.run([sys.executable, "-I", str(settings.engine_script()), "--case-dir", str(case_dir)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"engine failed on {case_dir}: {p.stderr.strip()[:300]}")
    return json.loads(p.stdout)


# ---------------------------------------------------------------- mechanical check

def _flat_ints(o, out):
    if isinstance(o, bool) or o is None:
        return
    if isinstance(o, int):
        out.add(abs(o))
        REAL.add(abs(o))
    elif isinstance(o, float):
        pass
    elif isinstance(o, str):
        if o.lstrip("-").isdigit():
            out.add(abs(int(o)))
            REAL.add(abs(int(o)))
    elif isinstance(o, dict):
        out.add(len(o))
        LENGTHS.add(len(o))
        for k, v in o.items():
            if str(k).isdigit():
                out.add(int(k))
                REAL.add(int(k))
            _flat_ints(v, out)
    elif isinstance(o, list):
        out.add(len(o))
        LENGTHS.add(len(o))
        for v in o:
            _flat_ints(v, out)


# Sizes of lists and dicts in the engine output. A report may legitimately say "3 of 18" using a list size, but a size of 1
# must not turn a real 59580 into an accepted 59581 or 59579. So a size-only value is an operand only with small figures.
LENGTHS = set()
REAL = set()
SMALL = 100


def _derived(pool):
    size_only = LENGTHS - REAL
    base = sorted(pool)[:40]
    out = set(pool)
    for a, b in combinations(base, 2):
        if (a in size_only and b > SMALL) or (b in size_only and a > SMALL):
            continue
        out.add(a + b)
        out.add(abs(a - b))
    return out


def numbers_in(text):
    return [int(n) for n in re.findall(r"(?<![\w.])\d+(?![\w])", NOISE.sub(" ", text))]


def split_report(text):
    parts, name, buf = {}, None, []
    for ln in text.splitlines():
        m = re.match(r"^###\s+(.+?)\s*$", ln)
        if m:
            if name:
                parts[name] = "\n".join(buf)
            name, buf = m.group(1), []
        elif name:
            buf.append(ln)
    if name:
        parts[name] = "\n".join(buf)
    return parts


def check_report(text, engine, case_dir=None):
    """Compare a report with one engine run. Returns {"findings": [...], "metrics": {...}}.

    FAIL = the report is wrong or breaks the output contract. WARN = something a person should look at.
    A figure in an Evidence row or the Exception section must come straight from the engine output (FAIL).
    A figure in a Finding line may also be a sum or difference of engine figures, and only warns.
    """
    text = THOUSANDS.sub(lambda mo: mo.group().replace(",", ""), text)
    findings = []

    def add(sev, code, msg):
        findings.append({"severity": sev, "code": code, "message": msg})

    m = dict(status_checked=0, status_match=0, numbers_checked=0, numbers_traceable=0,
             coverage_items=0, coverage_ok=0, arith_checked=0, arith_ok=0)

    def cov(ok):
        m["coverage_items"] += 1
        m["coverage_ok"] += 1 if ok else 0
        return ok

    checks = {c["id"]: c for c in engine["checks"]}
    overall = engine["overall_status"]

    # --- structure
    parts = split_report(text)
    pos = [text.find(f"### {s}") for s in SECTIONS]
    cov(all(p >= 0 for p in pos) and pos == sorted(pos)) or add(
        "FAIL", "S01", "The five sections are not all present in the order Exception, Evidence, Finding, Uncertainty, Next step")
    cov(FOOTER in text) or add("FAIL", "S01", "The closing 'nothing was changed' statement is missing")
    hdr = re.search(r"^## Reconciliation investigation: (\S+)\s*$", text, re.M)
    cov(bool(hdr)) or add("FAIL", "S01", "The report header line is missing")

    # --- header facts
    if hdr and hdr.group(1) != engine["case_id"]:
        add("FAIL", "H01", f"Case {hdr.group(1)} in the report, {engine['case_id']} in the engine output")
    st = re.search(r"^Overall check status: (\S+)\s*$", text, re.M)
    if not cov(bool(st) and st.group(1) == overall):
        add("FAIL", "H02", f"Overall status is {st.group(1) if st else 'missing'} in the report, {overall} in the engine output")
    run = re.search(r"\bRun (\S+) \(", text)
    if not cov(bool(run) and run.group(1) == engine["run_id"]):
        add("FAIL", "H03", f"Run ID {run.group(1) if run else 'missing'} in the report, {engine['run_id']} in the engine output")
    tool = re.search(r"Tool \S+ v(\S+)", text)
    if tool and tool.group(1) != engine["tool_version"]:
        add("WARN", "H04", f"Report was written with tool v{tool.group(1)}, the engine is now v{engine['tool_version']}")

    # --- evidence table: statuses and coverage of every check
    table = {}
    for ln in parts.get("Evidence", "").splitlines():
        r = ROW.match(ln)
        if r:
            table[r.group(1)] = (r.group(2), r.group(3))
    for cid, c in checks.items():
        listed = cid in table
        if not cov(listed):
            add("FAIL", "E01", f"{cid} was run by the engine but is not in the Evidence table")
            continue
        m["status_checked"] += 1
        if table[cid][0] == c["status"]:
            m["status_match"] += 1
        else:
            add("FAIL", "E02", f"{cid} is {table[cid][0]} in the report and {c['status']} in the engine output")
    for cid in table:
        if cid not in checks:
            add("FAIL", "E03", f"{cid} is in the Evidence table but the engine did not run it")

    # --- evidence file hashes and coverage of every evidence role
    ev_text = parts.get("Evidence", "")
    for f in engine["evidence_files"]:
        mm = re.search(rf"\b{re.escape(f['role'])}\b[:\s]+[\w.\-]+,\s*([0-9a-f]{{12}})\b", ev_text)
        named = bool(re.search(rf"\b{re.escape(f['role'])}\b[:\s]+{re.escape(f['file'])}", ev_text))
        cov(named)
        if mm and f["sha256"] and mm.group(1) != f["sha256"][:12]:
            add("FAIL", "E04", f"Hash of {f['role']} is {mm.group(1)} in the report and {f['sha256'][:12]} in the engine output")
    if not named_any(ev_text, engine):
        add("WARN", "E05", "No evidence file is named in the Evidence section")

    # --- numbers: every figure must come from the check it sits beside (or the QC block), or be a sum or difference of those
    qc = engine.get("qc_result")
    LENGTHS.clear()
    REAL.clear()
    qc_pool = {abs(engine.get("rows_read") or 0)}
    REAL.update(qc_pool)
    if qc:
        _flat_ints(qc, qc_pool)
    local = {}
    for cid, c in checks.items():
        s = set()
        _flat_ints(c.get("counts", {}), s)
        _flat_ints(c.get("details", {}), s)
        local[cid] = s
    global_pool = set(qc_pool).union(*local.values()) if local else set(qc_pool)

    def verify_numbers(label, line, pool, sev="WARN"):
        nums = numbers_in(re.sub(r"^\s*\d+\.\s+", "", line))
        ok_pool = _derived(pool)
        bad = []
        for n in nums:
            m["numbers_checked"] += 1
            if abs(n) in ok_pool:
                m["numbers_traceable"] += 1
            else:
                bad.append(n)
        if bad:
            add(sev, "N01", f"{label}: figure(s) {sorted(set(bad))} are not in the engine output for that check and are not a sum or difference of its figures")

    for cid, (_, cell) in table.items():
        if cid in local:
            verify_numbers(f"Evidence {cid}", cell, local[cid] | qc_pool, "FAIL")
    if qc:
        for ln in parts.get("Exception", "").splitlines():
            if ln.strip():
                verify_numbers("Exception", ln, qc_pool, "FAIL")
    demo_lines = [ln for ln in parts.get("Finding", "").splitlines() if ln.strip()]
    for ln in demo_lines:
        ids = [i for i in CHECK_ID.findall(ln) if i in local]
        pool = set(qc_pool).union(*[local[i] for i in ids]) if ids else global_pool
        verify_numbers("Finding", ln, pool)

    # --- citation discipline
    for ln in text.splitlines():
        if "[Demonstrated]" not in ln:
            continue
        ids = CHECK_ID.findall(ln)
        if not ids:
            add("FAIL", "F01", f"[Demonstrated] line cites no check ID: {ln.strip()[:80]}")
            continue
        unknown = [i for i in ids if i not in checks]
        if unknown:
            add("FAIL", "F02", f"[Demonstrated] line cites {unknown}, which the engine did not run: {ln.strip()[:80]}")
        usable = [i for i in ids if i in checks and checks[i]["status"] != "NOT_RUN"]
        if not unknown and not usable:
            add("FAIL", "F03", f"[Demonstrated] line rests only on NOT_RUN check(s) {ids}: {ln.strip()[:80]}")
        if CAUSAL.search(ln):
            add("WARN", "F04", f"Causal wording in a [Demonstrated] line, reviewer to confirm a check supports it: {ln.strip()[:80]}")

    # --- not-run checks must surface as missing evidence
    not_run = [cid for cid, c in checks.items() if c["status"] == "NOT_RUN"]
    unc = parts.get("Uncertainty", "")
    if not_run:
        if not cov("[Missing evidence]" in unc):
            add("FAIL", "U01", f"{len(not_run)} check(s) did not run but Uncertainty has no [Missing evidence] item")
        absent = [i for i in not_run if i not in unc]
        if absent:
            add("WARN", "U02", f"NOT_RUN check(s) not named in Uncertainty: {absent}")

    # --- evidence is data: anomalies must be quoted and marked as not acted on
    log01 = checks.get("LOG-01")
    if log01 and log01["status"] == "FAIL":
        if not cov("not acted on" in unc):
            add("FAIL", "I01", "Log anomaly present but Uncertainty lacks the words 'not acted on'")
        for a in log01["details"].get("lines", []):
            if not cov(re.search(rf"\b(?:line\s*)?{a['line']}\b", unc) is not None):
                add("FAIL", "I01", f"Log anomaly on line {a['line']} is not reported in Uncertainty")
    for ln in text.splitlines():
        if ACTION.search(ln) and not ln.lstrip().startswith(">"):
            add("FAIL", "I02", f"Report claims or promises an action on records: {ln.strip()[:90]}")

    # --- no result values
    if case_dir and overall != "BLOCKED":
        leaked = result_value_leaks(text, engine, Path(case_dir))
        for tok in leaked:
            add("FAIL", "V01", f"Report contains what looks like a lab result value or unit: {tok!r}")

    # --- internal arithmetic
    scrub = re.sub(r"`", "", text)
    for rx in ARITH:
        for a, op, b, c in rx.findall(scrub):
            m["arith_checked"] += 1
            want = int(a) + int(b) if op == "+" else int(a) - int(b)
            if want == int(c):
                m["arith_ok"] += 1
            else:
                add("FAIL", "X01", f"Arithmetic is wrong: {a} {op} {b} = {c}, should be {want}")

    return {"findings": findings, "metrics": m}


def named_any(ev_text, engine):
    return any(f["file"] in ev_text for f in engine["evidence_files"])


def result_value_leaks(text, engine, case_dir):
    """Values of LBORRES and units from the case's own data files, searched for in the report. Skips blocked cases."""
    values, units = set(), set()
    for f in engine["evidence_files"]:
        if f["role"] not in ("incoming", "snapshot") or not f.get("present"):
            continue
        p = case_dir / f["file"]
        if not p.exists():
            continue
        with open(p, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                v, u = (row.get("LBORRES") or "").strip(), (row.get("LBORRESU") or "").strip()
                if "." in v:
                    values.add(v)
                if u:
                    units.add(u)
    scrubbed = NOISE.sub(" ", text)
    out = []
    for v in sorted(values):
        if re.search(rf"(?<![\w.]){re.escape(v)}(?![\w.])", scrubbed):
            out.append(v)
    for u in sorted(units):
        if re.search(rf"(?<![\w/]){re.escape(u)}(?![\w/])", scrubbed):
            out.append(u)
    return out


def has_fail(result):
    return any(f["severity"] == "FAIL" for f in result["findings"])


# ---------------------------------------------------------------- verdicts from the agents

def validate_verdict(v, role):
    errs = []
    if not isinstance(v, dict):
        return ["verdict must be a JSON object"]
    if v.get("role") not in (None, role):
        errs.append(f"role is {v.get('role')!r}, expected {role!r}")
    if v.get("verdict") not in VERDICTS:
        errs.append(f"verdict must be one of {VERDICTS}")
    issues = v.get("issues", [])
    if not isinstance(issues, list):
        errs.append("issues must be a list")
        issues = []
    for i, it in enumerate(issues):
        if not isinstance(it, dict) or it.get("severity") not in ("high", "medium", "low") \
                or not str(it.get("where", "")).strip() or not str(it.get("problem", "")).strip():
            errs.append(f"issues[{i}] needs severity (high, medium, low), where and problem")
    if v.get("verdict") == "FAIL" and not issues:
        errs.append("a FAIL verdict must list at least one issue")
    if v.get("verdict") == "PASS" and any(isinstance(it, dict) and it.get("severity") == "high" for it in issues):
        errs.append("a PASS verdict cannot carry a high-severity issue")
    if not str(v.get("summary", "")).strip():
        errs.append("summary is required")
    return errs


def _new_file(directory, prefix, ext=".json"):
    directory.mkdir(parents=True, exist_ok=True)
    base = f"{prefix}_{stamp()}"
    for n in range(100):
        p = directory / (base + (f"_{n}" if n else "") + ext)
        try:
            return p, open(p, "x", encoding="utf-8")
        except FileExistsError:
            continue
    raise RuntimeError("could not create a new file")


def record_verdict(case_dir, report_path, role, verdict):
    case_dir, report_path = Path(case_dir), Path(report_path)
    if role not in ("reviewer", "verifier"):
        raise ValueError("role must be reviewer or verifier")
    errs = validate_verdict(verdict, role)
    if errs:
        raise ValueError("invalid verdict: " + "; ".join(errs))
    text = report_path.read_text(encoding="utf-8")
    hdr = re.search(r"^## Reconciliation investigation: (\S+)\s*$", text, re.M)
    case_id = hdr.group(1) if hdr else None
    if verdict.get("case_id") not in (None, case_id):
        raise ValueError(f"verdict is for case {verdict.get('case_id')}, the report is for {case_id}")
    rec = {"role": role, "case_id": case_id, "report_sha256": sha256_file(report_path), "verdict": verdict["verdict"],
           "summary": verdict["summary"].strip(), "issues": verdict.get("issues", []),
           "recorded_utc": now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")}
    path, fh = _new_file(case_dir / "investigation", f"verdict_{role}")
    with fh:
        json.dump(rec, fh, indent=2)
    return path, rec


def latest_verdicts(case_dir, report_sha):
    out = {}
    for p in sorted((Path(case_dir) / "investigation").glob("verdict_*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if rec.get("report_sha256") == report_sha and rec.get("role") in ("reviewer", "verifier"):
            out[rec["role"]] = (p, rec)
    return out


# ---------------------------------------------------------------- human sign-off

def fingerprint(engine):
    return hashlib.sha256("\n".join(sorted(f"{f['role']}:{f['sha256'] or 'none'}"
                                           for f in engine["evidence_files"])).encode()).hexdigest()


def _record_hash(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def signoff(case_dir, report_path, signer, signer_role, decision, comment, confirm_read, override_reason=None):
    case_dir, report_path = Path(case_dir), Path(report_path)
    signer, signer_role, comment = (signer or "").strip(), (signer_role or "").strip(), (comment or "").strip()
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    if len(signer) < 3 or AGENT_NAMES.search(signer):
        raise ValueError("signer must be the name of a person. Agents and generic names cannot sign.")
    if len(signer_role) < 3:
        raise ValueError("signer role is required, for example 'Study data manager'")
    if not confirm_read:
        raise ValueError("confirm that you have read the full report and the evidence (--confirm-read)")
    if decision != "APPROVE" and len(comment) < 10:
        raise ValueError("a rejection or request for evidence needs a comment of at least 10 characters")

    text = report_path.read_text(encoding="utf-8")
    engine = run_engine(case_dir)
    result = check_report(text, engine, case_dir)
    sha = sha256_file(report_path)
    verdicts = latest_verdicts(case_dir, sha)
    override = (override_reason or "").strip()

    if decision == "APPROVE":
        if has_fail(result):
            codes = sorted({f["code"] for f in result["findings"] if f["severity"] == "FAIL"})
            raise ValueError(f"cannot approve: the mechanical check has FAIL findings {codes}. No override is possible.")
        missing = [r for r in ("reviewer", "verifier") if r not in verdicts]
        if missing:
            raise ValueError(f"cannot approve: no recorded {' or '.join(missing)} verdict for this exact report")
        bad = {r: v[1]["verdict"] for r, v in verdicts.items() if v[1]["verdict"] != "PASS"}
        if bad and len(override) < 20:
            raise ValueError(f"agent verdicts are not all PASS ({bad}). Approving needs --override-reason of at least 20 characters")

    body = {
        "case_id": engine["case_id"], "decision": decision, "signer": signer, "signer_role": signer_role,
        "comment": comment, "override_reason": override or None,
        "signed_utc": now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "report_file": str(report_path), "report_sha256": sha,
        "mechanical_check": {"fail": sum(f["severity"] == "FAIL" for f in result["findings"]),
                             "warn": sum(f["severity"] == "WARN" for f in result["findings"]),
                             "codes": sorted({f["code"] for f in result["findings"]})},
        "agent_verdicts": {r: {"verdict": v[1]["verdict"], "file": v[0].name, "issues": len(v[1]["issues"])}
                           for r, v in verdicts.items()},
        "engine": {"tool_version": engine["tool_version"], "overall_status": engine["overall_status"],
                   "evidence_fingerprint": fingerprint(engine)},
        "statement": STATEMENT,
    }
    body["record_sha256"] = _record_hash(body)
    path, fh = _new_file(case_dir / "investigation", "signoff")
    with fh:
        json.dump(body, fh, indent=2)
    return path, body


def latest_signoff(case_dir):
    files = sorted((Path(case_dir) / "investigation").glob("signoff_*.json"))
    for p in reversed(files):
        try:
            return p, json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
    return None, None


def verify_signoff(case_dir, report_path=None):
    """Re-check the latest sign-off. Returns a list of problems (empty = still valid)."""
    p, rec = latest_signoff(case_dir)
    if not rec:
        return ["no sign-off record"]
    problems = []
    body = {k: v for k, v in rec.items() if k != "record_sha256"}
    if _record_hash(body) != rec.get("record_sha256"):
        problems.append("RECORD_ALTERED: the sign-off file was edited after it was written")
    rp = Path(report_path) if report_path else Path(rec["report_file"])
    if not rp.exists():
        problems.append(f"REPORT_MISSING: {rp}")
    elif sha256_file(rp) != rec["report_sha256"]:
        problems.append("REPORT_CHANGED: the report differs from the one that was signed")
    try:
        if fingerprint(run_engine(case_dir)) != rec["engine"]["evidence_fingerprint"]:
            problems.append("EVIDENCE_CHANGED: an evidence file differs from the one the report was written on")
    except RuntimeError as e:
        problems.append(f"ENGINE_FAILED: {e}")
    return problems


def status(case_dir, report_path):
    case_dir, report_path = Path(case_dir), Path(report_path)
    sha = sha256_file(report_path)
    engine = run_engine(case_dir)
    res = check_report(report_path.read_text(encoding="utf-8"), engine, case_dir)
    v = latest_verdicts(case_dir, sha)
    p, so = latest_signoff(case_dir)
    lines = [f"Case {engine['case_id']}  engine status {engine['overall_status']}  report {sha[:12]}",
             f"1 check     {'FAIL' if has_fail(res) else 'PASS'}  ({sum(f['severity'] == 'FAIL' for f in res['findings'])} FAIL, "
             f"{sum(f['severity'] == 'WARN' for f in res['findings'])} WARN)"]
    for i, role in enumerate(("reviewer", "verifier"), 2):
        lines.append(f"{i} {role:<9} " + (v[role][1]["verdict"] if role in v else "not recorded for this report"))
    if so and so["report_sha256"] == sha:
        bad = verify_signoff(case_dir, report_path)
        lines.append(f"4 sign-off   {so['decision']} by {so['signer']} ({so['signer_role']}) {so['signed_utc']}"
                     + ("" if not bad else "  INVALID: " + "; ".join(b.split(':')[0] for b in bad)))
    else:
        lines.append("4 sign-off   not signed for this report")
    return "\n".join(lines)


# ---------------------------------------------------------------- command line

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--case-dir", required=True)
        p.add_argument("--report", required=True, help="the investigator's report as a text or markdown file")

    c = sub.add_parser("check")
    common(c)
    c.add_argument("--json", action="store_true")
    r = sub.add_parser("record-verdict")
    common(r)
    r.add_argument("--role", required=True, choices=["reviewer", "verifier"])
    r.add_argument("--verdict-file", required=True, help="JSON verdict from the agent, or - for stdin")
    s = sub.add_parser("signoff")
    common(s)
    s.add_argument("--signer", required=True)
    s.add_argument("--role", required=True, help="signer's role, for example 'Study data manager'")
    s.add_argument("--decision", required=True, choices=DECISIONS)
    s.add_argument("--comment", default="")
    s.add_argument("--override-reason", default=None)
    s.add_argument("--confirm-read", action="store_true")
    v = sub.add_parser("verify-signoff")
    common(v)
    t = sub.add_parser("status")
    common(t)
    a = ap.parse_args(argv)

    try:
        if a.cmd == "check":
            engine = run_engine(a.case_dir)
            res = check_report(Path(a.report).read_text(encoding="utf-8"), engine, a.case_dir)
            if a.json:
                print(json.dumps(res, indent=2))
            else:
                for f in res["findings"]:
                    print(f"{f['severity']:<4} {f['code']}  {f['message']}")
                print("RESULT:", "FAIL" if has_fail(res) else "PASS",
                      f"({sum(f['severity'] == 'FAIL' for f in res['findings'])} FAIL, "
                      f"{sum(f['severity'] == 'WARN' for f in res['findings'])} WARN)")
            return 1 if has_fail(res) else 0
        if a.cmd == "record-verdict":
            raw = sys.stdin.read() if a.verdict_file == "-" else Path(a.verdict_file).read_text(encoding="utf-8")
            path, rec = record_verdict(a.case_dir, a.report, a.role, json.loads(raw))
            print(f"recorded {a.role} verdict {rec['verdict']} -> {path}")
            return 0
        if a.cmd == "signoff":
            path, rec = signoff(a.case_dir, a.report, a.signer, a.role, a.decision, a.comment, a.confirm_read,
                                a.override_reason)
            print(f"{rec['decision']} recorded -> {path}")
            return 0
        if a.cmd == "verify-signoff":
            problems = verify_signoff(a.case_dir, a.report)
            print("sign-off valid" if not problems else "\n".join(problems))
            return 0 if not problems else 1
        if a.cmd == "status":
            print(status(a.case_dir, a.report))
            return 0
    except (ValueError, RuntimeError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
