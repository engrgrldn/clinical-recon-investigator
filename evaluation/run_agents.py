#!/usr/bin/env python3
"""Run the reviewer and verifier agents on the seeded defect set and save their verdicts.

NOT RUN by the author: headless Claude Code was not signed in where this was written. `--dry-run` prints the
commands without running them. Needs the `claude` command, signed in, and the two agents installed in ~/.claude/agents/
(see README). Run from the repository root with the synthetic cases built (python scripts/new_synthetic_cases.py --out cases).

  python evaluation/run_agents.py [--only S2-mapping-exclusion__D08] [--roles reviewer,verifier] [--dry-run]

For each file in evaluation/defect_set/ it copies the report to cases/<case>/investigation/report_under_review.md,
runs each agent on it and writes evaluation/agent_runs/<id>__<role>.json. Then:
  python tests/evaluate_pilot.py --with-sql --with-spark     (fills section D of evaluation/EVALUATION.md)
"""
import argparse
import json
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SET = ROOT / "evaluation" / "defect_set"
OUT = ROOT / "evaluation" / "agent_runs"
# The reviewer and verifier have no shell. They reach the engine only through the read-only MCP server (clinical_recon.mcp_server).
TOOLS = ["Read", "Glob", "Grep", "mcp__clinical-recon__list_cases", "mcp__clinical-recon__run_check",
         "mcp__clinical-recon__check_report", "mcp__clinical-recon__get_rules"]


def mcp_config(path):
    path.write_text(json.dumps({"mcpServers": {"clinical-recon": {
        "command": sys.executable, "args": ["-m", "clinical_recon.mcp_server"], "env": {"RECON_HOME": str(ROOT)}}}}), encoding="utf-8")
    return path


def extract_json(text):
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        raise ValueError("no JSON object in the agent output")
    return json.loads(text[a:b + 1])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--roles", default="reviewer,verifier")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    OUT.mkdir(exist_ok=True)
    manifest = json.loads((SET / "manifest.json").read_text(encoding="utf-8"))
    failures = 0
    cfg = mcp_config(Path(tempfile.gettempdir()) / "recon_mcp_config.json")
    for item in manifest:
        if a.only and item["id"] != a.only:
            continue
        case_dir = ROOT / "cases" / item["case"]
        dest = case_dir / "investigation" / "report_under_review.md"
        for role in a.roles.split(","):
            out = OUT / f"{item['id']}__{role}.json"
            rel = dest.relative_to(ROOT).as_posix()
            prompt = (f"Review the report at {rel} for case {item['case']} as the {role}. "
                      f"The case id is {item['case']} and the report name is report_under_review.md. Print only the JSON verdict.")
            cmd = ["claude", "-p", prompt, "--agent", f"clinical-data-recon-{role}", "--mcp-config", str(cfg), "--strict-mcp-config",
                   "--allowedTools", *TOOLS]
            if a.dry_run:
                print(" ".join(repr(c) if " " in c else c for c in cmd))
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SET / f"{item['id']}.md", dest)
            p = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
            try:
                verdict = extract_json(p.stdout)
                out.write_text(json.dumps(verdict, indent=2), encoding="utf-8")
                print(f"{item['id']} {role}: {verdict.get('verdict')}")
            except ValueError as e:
                failures += 1
                print(f"{item['id']} {role}: ERROR {e}. First output: {p.stdout[:120]!r} {p.stderr[:120]!r}", file=sys.stderr)
            finally:
                dest.unlink(missing_ok=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
