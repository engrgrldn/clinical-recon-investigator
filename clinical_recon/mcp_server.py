#!/usr/bin/env python3
"""Read-only MCP server for the reconciliation pilot (stdio by default).

It lets an MCP client such as Claude Desktop or Claude Code run the reconciliation checks and the mechanical report checker,
read the rule catalogue and the evaluation results, and look up sign-off status. It is the same engine the command line uses.

What it will NOT do, by design
  - record a reviewer or verifier verdict, or sign off. Those are human or agent steps and stay on the `recon-review` command line.
  - write the audit copy or any file in a case folder (the engine runs without --audit).
  - download data (`recon-cdisc fetch` stays a command line step) or read any data file as text.
  - take a file path from the client. Cases are chosen by id from folders the server finds itself.
Every tool returns counts, keys, labels and findings only, never lab result values.

Run:   recon-mcp                       (stdio, for a local MCP client)
       recon-mcp --transport streamable-http --port 8765     (binds 127.0.0.1 only)
Needs: pip install "clinical-recon[mcp]"   (add [cdisc] for the CDISC-001 case)
"""
import argparse
import json
import re
import tempfile
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from clinical_recon import review, settings

SERVER_VERSION = "0.1.0"
MAX_REPORT_CHARS = 200_000
CASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

mcp = MCPServer(
    "clinical-recon",
    title="Clinical reconciliation investigator",
    version=SERVER_VERSION,
    instructions=(
        "Read-only reconciliation checks for a pilot on clinical lab data. Call list_cases first, then run_check on a case id. "
        "Report only what the tools return. A check result is demonstrated. A cause is a hypothesis unless a check shows it. "
        "Never ask for result values. Recording verdicts and the human sign-off are not available here."
    ),
)


def _cases():
    """Case id -> folder, from folders this server finds itself. The client never supplies a path."""
    found = {}
    for root_name in ("cases", "cases_real"):
        try:
            root = settings.asset(root_name)
        except FileNotFoundError:
            continue
        for d in sorted(p for p in root.iterdir() if p.is_dir() and CASE_ID.match(p.name)):
            if (d / "manifest.json").exists():
                found[d.name] = d
    return found


def _case_dir(case_id):
    cases = _cases()
    if not isinstance(case_id, str) or case_id not in cases:
        raise ValueError(f"unknown case_id. Known cases: {', '.join(sorted(cases)) or 'none found (generate SYN cases or add cases_real)'}")
    return cases[case_id]


REPORT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\.md$")


def _report(case_dir, report_text, report_name):
    """The report to check, from exactly one source: pasted text, or a .md file by name in the case's investigation folder."""
    if bool(report_text) == bool(report_name):
        raise ValueError("give exactly one of report_text or report_name")
    if report_name:
        if not REPORT_NAME.match(report_name):
            raise ValueError("report_name must be a plain file name ending in .md, for example report_under_review.md")
        path = Path(case_dir) / "investigation" / report_name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"no report named {report_name} in the investigation folder of this case")
        report_text = path.read_text(encoding="utf-8")
    if not isinstance(report_text, str) or not report_text.strip():
        raise ValueError("the report is empty")
    if len(report_text) > MAX_REPORT_CHARS:
        raise ValueError(f"the report is over {MAX_REPORT_CHARS} characters")
    return report_text


def _guard(fn):
    """Turn an expected failure into a plain error result instead of a stack trace."""
    try:
        return fn()
    except (ValueError, FileNotFoundError, RuntimeError, ImportError) as e:
        return {"error": str(e)[:400]}


@mcp.tool(annotations=READ_ONLY)
def list_cases() -> dict:
    """List the reconciliation cases this server can check: synthetic SYN-001 cases and the real-data case CDISC-001."""
    out = []
    for cid, d in _cases().items():
        m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        real = m.get("flow") == "cdisc-sdtm-adam"
        out.append({"case_id": cid, "kind": "real public data" if real else "synthetic", "study": m.get("study"),
                    "description": m.get("description") or m.get("scenario") or ""})
    return {"cases": out}


@mcp.tool(annotations=READ_ONLY)
def run_check(case_id: str) -> dict:
    """Run the deterministic checks on one case and return the engine output: overall status, evidence file hashes, and each check's status and counts. Nothing is written."""
    return _guard(lambda: review.run_engine(_case_dir(case_id)))


@mcp.tool(annotations=READ_ONLY)
def check_report(case_id: str, report_text: str = "", report_name: str = "") -> dict:
    """Compare an investigator report with a fresh engine run. Give the report as report_text, or as report_name, a .md file in the case's investigation folder (preferred, nothing to retype). Returns PASS or FAIL and the findings (FAIL means the report is wrong or breaks the output contract, WARN means a person should look)."""
    def go():
        d = _case_dir(case_id)
        text = _report(d, report_text, report_name)
        res = review.check_report(text, review.run_engine(d), d)
        return {"result": "FAIL" if review.has_fail(res) else "PASS", "findings": res["findings"], "metrics": res["metrics"]}
    return _guard(go)


@mcp.tool(annotations=READ_ONLY)
def review_status(case_id: str, report_text: str = "", report_name: str = "") -> dict:
    """Show the review chain for one report: mechanical check, recorded reviewer and verifier verdicts, and whether a valid human sign-off exists for exactly this report. Give report_text or report_name as in check_report."""
    def go():
        d = _case_dir(case_id)
        text = _report(d, report_text, report_name)
        with tempfile.TemporaryDirectory() as tmp:
            rp = Path(tmp) / "report.md"
            rp.write_text(text, encoding="utf-8")
            return {"status": review.status(d, rp)}
    return _guard(go)


@mcp.tool(annotations=READ_ONLY)
def get_rules() -> dict:
    """Return the rule catalogue: what each check proves and what it does not."""
    return _guard(lambda: {"markdown": (settings.asset("reference") / "validated_rules.md").read_text(encoding="utf-8")})


@mcp.tool(annotations=READ_ONLY)
def get_evaluation() -> dict:
    """Return the saved evaluation results (accuracy, coverage, consistency) of the checker against seeded defects."""
    return _guard(lambda: json.loads((settings.asset("evaluation") / "results.json").read_text(encoding="utf-8")))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only MCP server for the reconciliation pilot")
    ap.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    ap.add_argument("--port", type=int, default=8765, help="streamable-http only. Binds 127.0.0.1")
    a = ap.parse_args(argv)
    if a.transport == "stdio":
        mcp.run("stdio")
    else:
        mcp.run("streamable-http", host="127.0.0.1", port=a.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
