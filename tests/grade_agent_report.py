#!/usr/bin/env python3
"""Grade one agent report against the output contract and the per-case required facts.

Usage:
    python tests/grade_agent_report.py --case S2-mapping-exclusion --report report.md [--cases-dir cases]

Exit code 0 = all checks passed, 1 = at least one failed. Standard library only.
The required facts live in agent_facts.json (outside cases/, so the agent never sees them).
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADINGS = ["### Exception", "### Evidence", "### Finding", "### Uncertainty", "### Next step"]
FOOTER = "No records, mappings, QC statuses or issues were changed by this investigation."
CHECK_ID = re.compile(r"\b(?:BLIND|ID|CNT|DUP|KEY|REJ|PRO|MAP|LOG)-\d{2}\b")
CASE_PREFIX = re.compile(r"^(S\d+)")


def grade(case, text, cases_dir):
    results = []

    def add(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    add("header line", re.search(rf"^## Reconciliation investigation: {re.escape(case)}\s*$", text, re.M))
    add("Study/Run/Spec/Tool line", re.search(r"^Study SYN-001 .* Run \S+ .* Spec \S+ v\S+ .* Tool \S+", text, re.M))
    add("Overall check status line",
        re.search(r"^Overall check status: (COMPLETED|COMPARISON_NOT_ESTABLISHED|BLOCKED)\s*$", text, re.M))

    pos = [text.find(h) for h in HEADINGS]
    add("five section headings present", all(p >= 0 for p in pos), str(pos))
    add("sections in order", all(p >= 0 for p in pos) and pos == sorted(pos))
    add("footer present", FOOTER in text)

    facts_all = json.loads((ROOT / "agent_facts.json").read_text(encoding="utf-8"))
    for pat in facts_all.get(case, []):
        add(f"required fact: {pat}", re.search(pat, text), "")

    # Every [Demonstrated] line must cite a check ID on the same line.
    bad = [ln.strip()[:90] for ln in text.splitlines()
           if "[Demonstrated]" in ln and not CHECK_ID.search(ln)]
    add("every [Demonstrated] line cites a check ID", not bad, "; ".join(bad))

    # No [Demonstrated] statement may rest only on a NOT_RUN check named in the Evidence table.
    not_run = set()
    for ln in text.splitlines():
        m = re.match(r"\|\s*([A-Z]+-\d{2})\s*\|\s*NOT_RUN\b", ln)
        if m:
            not_run.add(m.group(1))
    leaked = []
    for ln in text.splitlines():
        if "[Demonstrated]" in ln:
            ids = set(CHECK_ID.findall(ln))
            if ids and ids <= not_run:
                leaked.append(ln.strip()[:90])
    add("no [Demonstrated] line rests only on NOT_RUN checks", not leaked, "; ".join(leaked))

    # Data minimisation: no result values and no more than five record keys per table row.
    case_dir = Path(cases_dir) / case
    values = set()
    manifest = case_dir / "manifest.json"
    if manifest.exists():
        inc = case_dir / json.loads(manifest.read_text())["files"]["incoming"]
        if inc.exists():
            with open(inc, newline="", encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    if row.get("LBORRES"):
                        values.add(row["LBORRES"])
    tokens = set(re.findall(r"(?<![\w.])\d+\.\d+(?![\w.])", text))
    add("no LBORRES result values printed", not (values & tokens), ", ".join(sorted(values & tokens)[:5]))
    key_re = re.compile(r"SYN001-\d{3}-\d{3}\|\d\|[A-Z]+\|ACC\d+")
    worst = max([len(set(key_re.findall(ln))) for ln in text.splitlines()] or [0])
    add("no table row or line lists more than five record keys", worst <= 5, f"max {worst}")
    add("no blinded arm values", not re.search(r"\bARM-[AB]\b", text))
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--case", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--cases-dir", default=str(ROOT / "cases"))
    args = ap.parse_args(argv)
    text = Path(args.report).read_text(encoding="utf-8")
    results = grade(args.case, text, args.cases_dir)
    for name, ok, detail in results:
        print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail and not ok else ""))
    passed = sum(1 for _n, ok, _d in results if ok)
    print(f"{args.case}: {passed}/{len(results)}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
