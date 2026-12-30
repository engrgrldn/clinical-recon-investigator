"""MCP server: read-only by construction. Skipped when the mcp package is not installed (pip install ".[mcp]")."""
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

HAVE_MCP = importlib.util.find_spec("mcp") is not None and importlib.util.find_spec("mcp.server.mcpserver") is not None
SAVED = ROOT / "tests" / "agent_eval" / "2026-12-14-python-port"


def call(name, args):
    from clinical_recon import mcp_server
    res = asyncio.run(mcp_server.mcp.call_tool(name, args))
    return json.loads(res.content[0].text)


@unittest.skipUnless(HAVE_MCP, "mcp 2.x not installed")
class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "new_synthetic_cases.py"), "--out", str(Path(cls.tmp.name) / "cases")],
                       check=True, capture_output=True, cwd=ROOT)
        cls.old = os.environ.get("RECON_HOME")
        os.environ["RECON_HOME"] = cls.tmp.name  # cases from the temp folder, everything else falls back to the repository

    @classmethod
    def tearDownClass(cls):
        if cls.old is None:
            os.environ.pop("RECON_HOME", None)
        else:
            os.environ["RECON_HOME"] = cls.old
        cls.tmp.cleanup()

    def test_only_read_only_tools_and_no_write_tool_names(self):
        from clinical_recon import mcp_server
        tools = asyncio.run(mcp_server.mcp.list_tools())
        names = {t.name for t in tools}
        self.assertEqual(names, {"list_cases", "run_check", "check_report", "review_status", "get_rules", "get_evaluation"})
        for t in tools:
            self.assertTrue(t.annotations.read_only_hint, t.name)
            self.assertFalse(t.annotations.destructive_hint, t.name)
        for banned in ("signoff", "record", "fetch", "write", "delete", "audit"):
            self.assertFalse(any(banned in n for n in names), banned)

    def test_list_and_run(self):
        ids = {c["case_id"] for c in call("list_cases", {})["cases"]}
        self.assertIn("S1-duplicate-load", ids)
        env = call("run_check", {"case_id": "S1-duplicate-load"})
        self.assertEqual(env["case_id"], "S1-duplicate-load")
        self.assertIn(env["overall_status"], {"COMPLETED", "COMPARISON_NOT_ESTABLISHED", "BLOCKED"})

    def test_client_cannot_choose_a_path(self):
        for bad in ("../../etc", "/etc", "S1-duplicate-load/../S2-mapping-exclusion", "", "nope"):
            out = call("run_check", {"case_id": bad})
            self.assertIn("error", out, bad)
            self.assertIn("unknown case_id", out["error"])

    def test_report_checks(self):
        text = (SAVED / "S3.md").read_text(encoding="utf-8")
        out = call("check_report", {"case_id": "S3-missing-log", "report_text": text})
        self.assertIn(out["result"], {"PASS", "FAIL"})
        self.assertIn("findings", out)
        self.assertIn("error", call("check_report", {"case_id": "S3-missing-log", "report_text": "   "}))
        self.assertIn("error", call("check_report", {"case_id": "S3-missing-log", "report_text": "x" * 200_001}))

    def test_nothing_is_written_to_the_case_folder(self):
        d = Path(self.tmp.name) / "cases" / "S1-duplicate-load"
        before = sorted(p.relative_to(d).as_posix() for p in d.rglob("*"))
        call("run_check", {"case_id": "S1-duplicate-load"})
        call("review_status", {"case_id": "S1-duplicate-load", "report_text": (SAVED / "S1.md").read_text(encoding="utf-8")})
        self.assertEqual(before, sorted(p.relative_to(d).as_posix() for p in d.rglob("*")))

    def test_rules_and_evaluation(self):
        self.assertIn("CDISC-001", call("get_rules", {})["markdown"])
        self.assertTrue(call("get_evaluation", {}))


if __name__ == "__main__":
    unittest.main()
