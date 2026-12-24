#!/usr/bin/env python3
"""Build the evaluation table for the reconciliation pilot: accuracy, coverage and consistency.

  python tests/evaluate_pilot.py [--with-sql] [--with-spark] [--export-defects] [--agent-runs DIR] [--out evaluation]

Writes <out>/EVALUATION.md and <out>/results.json. All numbers come from running code in this repository
against the seeded synthetic cases. Nothing is typed in by hand.

A. Saved investigator reports (tests/agent_eval/2026-12-14-python-port) checked against a fresh engine run.
B. Seeded defects: does the deterministic checker catch what it should, and what does it miss.
C. Consistency: the engine against itself (3 runs) and against the SQL and PySpark implementations.
D. Reviewer and verifier agents: scored on the exported defect set if their verdict files exist, otherwise NOT RUN.
"""
import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from clinical_recon import review  # noqa: E402
import defects  # noqa: E402

SAVED = ROOT / "tests" / "agent_eval" / "2026-12-14-python-port"
FACTS = json.loads((ROOT / "agent_facts.json").read_text(encoding="utf-8"))
CASES = ["S1-duplicate-load", "S2-mapping-exclusion", "S3-missing-log", "S4-wrong-snapshot",
         "S5-blinding-column", "S6-duplicate-in-source", "S8-rejected-but-loaded"]


def pct(a, b):
    return "n/a" if b == 0 else f"{a}/{b}"


def codes(res, sev=None):
    return Counter(f["code"] for f in res["findings"] if sev is None or f["severity"] == sev)


def md_table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def make_cases(dest):
    subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "new_synthetic_cases.py"), "--out", str(dest)],
                   check=True, capture_output=True, cwd=ROOT)


def engine_norm(case_dir):
    d = review.run_engine(case_dir)
    d.pop("executed_utc", None)
    return json.dumps(d, sort_keys=True)


def table_a(cases_dir):
    rows, res_all = [], {}
    tot = Counter()
    for cid in CASES:
        cdir = cases_dir / cid
        engine = review.run_engine(cdir)
        text = (SAVED / f"{cid.split('-')[0]}.md").read_text(encoding="utf-8")
        res = review.check_report(text, engine, cdir)
        m = res["metrics"]
        facts = FACTS.get(cid, [])
        kf = sum(1 for p in facts if re.search(p, text))
        fails = sorted(codes(res, "FAIL"))
        warns = sorted(codes(res, "WARN"))
        res_all[cid] = {"metrics": m, "key_facts": [kf, len(facts)], "fail": fails, "warn": warns}
        for k in m:
            tot[k] += m[k]
        tot["kf"] += kf
        tot["kf_n"] += len(facts)
        tot["fail_reports"] += bool(fails)
        rows.append([cid, pct(m["status_match"], m["status_checked"]), pct(m["numbers_traceable"], m["numbers_checked"]),
                     pct(m["coverage_ok"], m["coverage_items"]), pct(kf, len(facts)),
                     pct(m["arith_ok"], m["arith_checked"]),
                     "FAIL " + ",".join(fails) if fails else "PASS", ",".join(warns) or "none"])
    rows.append(["**All 7**", pct(tot["status_match"], tot["status_checked"]), pct(tot["numbers_traceable"], tot["numbers_checked"]),
                 pct(tot["coverage_ok"], tot["coverage_items"]), pct(tot["kf"], tot["kf_n"]),
                 pct(tot["arith_ok"], tot["arith_checked"]), f"{tot['fail_reports']} of 7 reports FAIL", ""])
    return rows, res_all


def baselines(cases_dir):
    out = {}
    for cid in CASES:
        engine = review.run_engine(cases_dir / cid)
        text = (SAVED / f"{cid.split('-')[0]}.md").read_text(encoding="utf-8")
        out[cid] = (defects.repair_hashes(text, engine), engine)
    return out


def table_b(cases_dir, base, export_dir=None):
    rows, clean_fp, manifest = [], 0, []
    for cid, (text, engine) in base.items():
        res = review.check_report(text, engine, cases_dir / cid)
        clean_fp += review.has_fail(res)
        manifest.append({"id": f"{cid}__clean", "case": cid, "defect": None, "expect_reviewer": False, "expect_verifier": False})
        if export_dir:
            (export_dir / f"{cid}__clean.md").write_text(text, encoding="utf-8")
    detail = {}
    for did, name, kind, want, (er, ev), fn in defects.DEFECTS:
        applied = hit = any_fail = flagged = 0
        for cid, (text, engine) in base.items():
            bad = fn(text, engine, cases_dir / cid)
            if bad is None or bad == text:
                continue
            applied += 1
            before = codes(review.check_report(text, engine, cases_dir / cid))
            res = review.check_report(bad, engine, cases_dir / cid)
            after = codes(res)
            new = {c for c in after if after[c] > before.get(c, 0)}
            hit += bool(new & want)
            any_fail += review.has_fail(res)
            flagged += bool(new)
            manifest.append({"id": f"{cid}__{did}", "case": cid, "defect": did, "expect_reviewer": er, "expect_verifier": ev})
            if export_dir:
                (export_dir / f"{cid}__{did}.md").write_text(bad, encoding="utf-8")
        detail[did] = {"applied": applied, "hit": hit, "any_fail": any_fail, "flagged": flagged}
        if kind == "mechanical":
            rows.append([did, name, kind, ",".join(sorted(want)), applied, pct(hit, applied), pct(any_fail, applied)])
        else:
            rows.append([did, name, kind, "none expected", applied, pct(flagged, applied) + " flagged", pct(any_fail, applied)])
    if export_dir:
        (export_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    mech = [d for d in defects.DEFECTS if d[2] == "mechanical"]
    ma = sum(detail[d[0]]["applied"] for d in mech)
    mh = sum(detail[d[0]]["hit"] for d in mech)
    sem = [d for d in defects.DEFECTS if d[2] == "semantic"]
    sa = sum(detail[d[0]]["applied"] for d in sem)
    sf = sum(detail[d[0]]["flagged"] for d in sem)
    return rows, {"mechanical_applied": ma, "mechanical_hit": mh, "semantic_applied": sa, "semantic_flagged": sf,
                  "clean_false_fail": clean_fp, "detail": detail, "manifest": manifest}


def table_c(cases_dir, with_sql, with_spark):
    from clinical_recon import parity
    det = {}
    for cid in CASES:
        runs = {engine_norm(cases_dir / cid) for _ in range(3)}
        det[cid] = len(runs) == 1
    sql = spark = None
    if with_sql:
        from clinical_recon import run_pipeline
        db = Path(tempfile.mkdtemp()) / "recon.duckdb"
        with contextlib.redirect_stdout(io.StringIO()):
            rc = run_pipeline.main(["--cases-dir", str(cases_dir), "--db", str(db)])
        rows = parity.rows_duckdb(str(db)) if rc == 0 else {}
        sql = {cid: (cid in rows and not parity.compare_case(review.run_engine(cases_dir / cid), rows[cid])) for cid in CASES}
    if with_spark:
        from clinical_recon import spark_pipeline
        rows = spark_pipeline.reconciliation_rows(str(cases_dir))
        spark = {cid: (cid in rows and not parity.compare_case(review.run_engine(cases_dir / cid), rows[cid])) for cid in CASES}
    mark = lambda d, cid: "not run" if d is None else ("agree" if d[cid] else "DIFFER")  # noqa: E731
    rows_out = [[cid, "identical" if det[cid] else "DIFFERS", mark(sql, cid), mark(spark, cid)] for cid in CASES]
    return rows_out, {"deterministic": det, "sql": sql, "spark": spark}


def table_d(agent_dir, manifest):
    files = sorted(agent_dir.glob("*__*__*.json")) if agent_dir and agent_dir.exists() else []
    if not files:
        return None, {}
    got = {}
    for f in files:
        sid, role = f.stem.rsplit("__", 1)
        try:
            got[(sid, role)] = json.loads(f.read_text(encoding="utf-8"))["verdict"]
        except (ValueError, KeyError):
            continue
    rows, stats = [], {}
    for role, key in (("reviewer", "expect_reviewer"), ("verifier", "expect_verifier")):
        tp = fn = fp = tn = 0
        for m in manifest:
            v = got.get((m["id"], role))
            if v is None:
                continue
            flagged = v != "PASS"
            if m["defect"] is None:
                fp += flagged
                tn += not flagged
            elif m[key]:
                tp += flagged
                fn += not flagged
        rows.append([role, pct(tp, tp + fn), pct(fp, fp + tn)])
        stats[role] = {"detected": tp, "should_detect": tp + fn, "false_alarms": fp, "clean_runs": fp + tn}
    return rows, stats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "evaluation"))
    ap.add_argument("--with-sql", action="store_true")
    ap.add_argument("--with-spark", action="store_true")
    ap.add_argument("--export-defects", action="store_true")
    ap.add_argument("--agent-runs", default=str(ROOT / "evaluation" / "agent_runs"))
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    os.chdir(ROOT)
    tmp = Path(tempfile.mkdtemp())
    cases = tmp / "cases"
    make_cases(cases)
    export = None
    if a.export_defects:
        export = out / "defect_set"
        export.mkdir(exist_ok=True)

    ra, resa = table_a(cases)
    base = baselines(cases)
    rb, resb = table_b(cases, base, export)
    rc, resc = table_c(cases, a.with_sql, a.with_spark)
    rd, resd = table_d(Path(a.agent_runs), resb["manifest"])

    ma, mh = resb["mechanical_applied"], resb["mechanical_hit"]
    md = ["# Evaluation: Clinical Data Reconciliation pilot",
          "",
          f"Generated by `tests/evaluate_pilot.py` on seeded synthetic cases (SYN-001, seed 20261117), engine v{review.run_engine(cases / CASES[0])['tool_version']}. "
          "Every figure below is computed, not typed in. Synthetic data only.",
          "",
          "## What is measured",
          "",
          "| Dimension | Meaning here | How it is computed |",
          "|---|---|---|",
          "| Accuracy | What the report states is what the rule engine produced | Check statuses and figures in the report compared with a fresh engine run. Hashes compared character by character |",
          "| Coverage | The report says everything the evidence requires | Every check run, every evidence file, every NOT_RUN check, every log anomaly and the required sections appear. Plus the per-case key facts the report must state (`agent_facts.json`) |",
          "| Consistency | The answer does not depend on who or what computed it | The report's own arithmetic, the engine against itself over 3 runs, and the engine against the dbt SQL and PySpark implementations |",
          "",
          "## A. The seven saved investigator reports",
          "",
          "Reports from `tests/agent_eval/2026-12-14-python-port`, written against engine v2.0.0, checked against a fresh run of the current engine. "
          "The report text was not changed.",
          "",
          md_table(["Case", "Accuracy: statuses", "Accuracy: figures traceable", "Coverage: required items", "Coverage: key facts",
                    "Consistency: arithmetic", "Checker", "Warnings"], ra),
          "",
          "- `H04` is a version note: the reports were written with tool v2.0.0 and the engine is now v2.0.1. The one output that changed (S3, MAP-01) is not cited in the S3 report.",
          "- `E04` is a real error found by this check, not a rule artefact: the investigator mistyped the last character of one SHA-256 prefix in the S1 report and one in the S4 report. "
          "The earlier grader did not compare hashes, so it scored both reports full marks. The S1 report corrected itself at the end, the S4 report did not.",
          "- `N01` means a figure is not in the engine output for the check it sits beside and is not a sum or difference of that check's figures. It fails in the Evidence table and Exception section and only warns in Finding lines.",
          "",
          "## B. Does the deterministic checker catch seeded defects?",
          "",
          "Each defect is injected into the seven reports (after repairing the two mistyped hashes, so the baseline is clean) and the checker is run. "
          "A defect counts as caught only if the checker raises the expected code and it was not already present.",
          "",
          md_table(["ID", "Defect", "Kind", "Expected code", "Injected", "Caught with expected code", "Checker result FAIL"], rb),
          "",
          f"- Mechanical defects: **{mh} of {ma} caught** with the expected code.",
          f"- False alarms: **{resb['clean_false_fail']} of 7** clean baseline reports fail.",
          f"- Semantic defects: **{resb['semantic_flagged']} of {resb['semantic_applied']}** flagged by the checker. The checker does not judge reasoning, so these are meant to be missed here and to be caught by the reviewer agent.",
          "- **Limit:** the defects were written by the same person who wrote the checker, so this shows the rules fire as designed. It does not estimate recall on errors nobody thought of.",
          "",
          "## C. Consistency across implementations",
          "",
          md_table(["Case", "Engine, 3 runs", "Engine vs dbt SQL marts", "Engine vs PySpark"], rc),
          "",
          "'agree' means every gate, status and count in `fct_reconciliation` equals the engine's (see `clinical_recon/parity.py`). "
          "Run-to-run consistency of the investigator **agent** is not measured here: the only repeat evidence is S2 re-run three times at 18/18 (`tests/agent_eval/2026-12-14-python-port/RESULTS.md`).",
          "",
          "## D. Reviewer and verifier agents",
          ""]
    if rd is None:
        md += ["**NOT RUN.** Headless Claude Code was not signed in where this was built, so neither agent has been executed. "
               "Their definitions are in `agent/`. To score them, run `evaluation/run_agents.py` (it runs both agents on every file in `evaluation/defect_set/` "
               "and saves verdicts to `evaluation/agent_runs/`), then re-run this script.", ""]
    else:
        md += [md_table(["Agent", "Seeded defects it should flag, flagged", "Clean reports wrongly flagged"], rd), ""]
    md += ["## Acceptance targets",
           "",
           md_table(["Dimension", "Target before a report goes to a person for sign-off", "Result today"], [
               ["Accuracy", "Every status, hash and figure matches the engine. Any E02, E04, H02 or H03 blocks sign-off (no override)",
                f"{ra[-1][1]} statuses, {ra[-1][2]} figures. {sum('E04' in r[6] for r in ra[:-1])} reports have a hash error"],
               ["Coverage", "All checks, evidence files and anomalies present. 100% of required items and key facts", f"{ra[-1][3]} items, {ra[-1][4]} key facts"],
               ["Consistency", "Arithmetic correct. Engine, SQL and Spark agree on every case", f"{ra[-1][5]} arithmetic. Parity: " +
                ("SQL " + ("7/7" if resc['sql'] and all(resc['sql'].values()) else "not run" if resc['sql'] is None else "FAIL") + ", Spark " +
                 ("7/7" if resc['spark'] and all(resc['spark'].values()) else "not run" if resc['spark'] is None else "FAIL"))],
               ["Human sign-off", "A named person approves, rejects or requests evidence. Approval needs a clean check and both agent verdicts", "Enforced in `recon-review signoff`. Not authenticated: not a Part 11 signature"],
           ]),
           "",
           "## Limits",
           "",
           "- Seven synthetic cases, one saved report each. Not a statistical result.",
           "- The checker's rules and the seeded defects share an author.",
           "- The reviewer and verifier agents have not been run (section D).",
           "- The saved investigator reports predate engine v2.0.1 and the agent was not re-run against it.",
           "- Accuracy here means agreement with the rule engine. If the engine's rules are wrong, a perfect score is still wrong. The rules are illustrative and not GxP-validated.",
           ""]
    (out / "EVALUATION.md").write_text("\n".join(md), encoding="utf-8")
    (out / "results.json").write_text(json.dumps({"A": resa, "B": {k: v for k, v in resb.items() if k != "manifest"},
                                                  "C": resc, "D": resd}, indent=2, default=str), encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
