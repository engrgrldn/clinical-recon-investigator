"""CDISC-001: real public CDISC pilot data, SDTM LB against ADaM ADLBC and ADLBH.

The data-dependent tests need pandas and the pinned files in data/cdisc (python -m clinical_recon.cdisc fetch). They skip if
either is missing. The expected numbers are facts of the pinned real files, not choices. The gate and fetch tests use
empty or junk files in a temp folder, which are test fixtures and not project data.
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import defects  # noqa: E402
from clinical_recon import cdisc, review  # noqa: E402

DATA = ROOT / "data" / "cdisc"
HAVE_PANDAS = importlib.util.find_spec("pandas") is not None
HAVE_DATA = DATA.exists() and (DATA / "lb.xpt").exists()
CASE = ROOT / "cases_real" / "CDISC-001"


def render(env):
    """A faithful report written from the engine output, as the investigator agent would. Test code only."""
    rows = []
    for c in env["checks"]:
        cell = ", ".join(f"{k} {v}" for k, v in c["counts"].items())
        rows.append(f"| {c['id']} | {c['status']} | {cell} |")
    files = " · ".join(f"{e['role']}: {e['file']}, {e['sha256'][:12]}" for e in env["evidence_files"])
    ids = {c["id"]: c for c in env["checks"]}
    lines = [f"## Reconciliation investigation: {env['case_id']}",
             f"Study {env['study']} · Flow: SDTM LB against ADaM ADLBC and ADLBH · Run {env['run_id']} (2026-12-26) · "
             f"Spec {env['spec_ref'].split()[0]} v1.0 · Tool cdisc v{env['tool_version']} @ {env['executed_utc']}",
             f"Overall check status: {env['overall_status']}", "",
             "### Exception", "There is no QC result for this flow. `qc_result` is null.", "",
             "### Evidence", "| Check | Status | Traceable result |", "|---|---|---|", *rows, "", f"Evidence files: {files}", "",
             "### Finding"]
    if "KEY-01" in ids:
        n = ids["KEY-01"]["counts"]
        lines.append(f"1. [Demonstrated] {n['adam_adlbc_without_adam_record']} chemistry SDTM records have no ADaM record (KEY-01).")
    lines += ["", "### Uncertainty", "- **[Hypothesis]** The records may fall outside the analysis visits. The ADaM define.xml would settle it.",
              "", "### Next step", "1. **Study statistician:** Confirm from the analysis plan which visits are analysed.", "",
              "_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._"]
    return "\n".join(lines)


class Fetch(unittest.TestCase):
    def test_hash_mismatch_discards_the_file(self):
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as dest:
            for rel, _ in cdisc.FILES.values():
                p = Path(src) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"not the real file")
            with self.assertRaisesRegex(RuntimeError, "SHA-256 differs"):
                cdisc.fetch(dest, from_dir=src)
            self.assertEqual([p.name for p in Path(dest).iterdir()], [])

    def test_pins_cover_every_role_and_are_sha256(self):
        for role, (rel, pin) in cdisc.FILES.items():
            self.assertRegex(pin, r"^[0-9a-f]{64}$", role)
        self.assertRegex(cdisc.COMMIT, r"^[0-9a-f]{40}$")


class Gate(unittest.TestCase):
    def test_missing_or_wrong_files_stop_the_comparison(self):
        with tempfile.TemporaryDirectory() as d:
            env = cdisc.run_check(d)
            self.assertEqual(env["overall_status"], "COMPARISON_NOT_ESTABLISHED")
            self.assertEqual([c["id"] for c in env["checks"]], ["ID-02"])
            self.assertEqual(env["checks"][0]["status"], "FAIL")
            self.assertEqual(env["checks"][0]["counts"]["mismatched_or_missing"], len(cdisc.FILES))
            for name in ("lb.xpt", "dm.xpt", "adlbc.xpt", "adlbh.xpt", "define.xml", "README.md"):
                (Path(d) / name).write_bytes(b"x")
            self.assertEqual(cdisc.run_check(d)["overall_status"], "COMPARISON_NOT_ESTABLISHED")


@unittest.skipUnless(HAVE_PANDAS and HAVE_DATA, "pandas or data/cdisc missing (python -m clinical_recon.cdisc fetch)")
class RealData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = cdisc.run_check(DATA)
        cls.c = {c["id"]: c for c in cls.env["checks"]}

    def test_gate_and_status(self):
        self.assertEqual(self.env["overall_status"], "COMPLETED")
        self.assertEqual(self.c["ID-02"]["status"], "PASS")
        self.assertTrue(all(e["sha256"] == e["pinned_sha256"] for e in self.env["evidence_files"]))

    def test_counts_of_the_pinned_files(self):
        n = self.c["CNT-01"]["counts"]
        self.assertEqual((n["sdtm_lb_rows"], n["adam_adlbc_rows"], n["adam_adlbh_rows"]), (59580, 74264, 49932))
        self.assertEqual(n["sdtm_lb_subjects"], 254)

    def test_everything_traces_and_values_agree(self):
        for cid in ("DUP-01", "DUP-02", "TRC-01", "TRC-02"):
            self.assertEqual(self.c[cid]["status"], "PASS", cid)
        t = self.c["TRC-02"]["counts"]
        self.assertEqual(t["adam_adlbc_compared"], 74264)
        self.assertEqual(t["adam_adlbh_compared"], 49932)
        self.assertEqual(sum(v for k, v in t.items() if not k.endswith("compared")), 0)

    def test_sdtm_records_without_an_adam_record(self):
        k = self.c["KEY-01"]
        self.assertEqual(k["status"], "FAIL")
        self.assertEqual((k["counts"]["adam_adlbc_without_adam_record"], k["counts"]["adam_adlbh_without_adam_record"]), (36, 48))
        d = self.c["PRO-01"]["details"]
        self.assertEqual(d["adam_adlbc_by_visit"], {"AMBUL ECG REMOVAL": 18, "RETRIEVAL": 18})

    def test_structure_and_scope(self):
        s = self.c["TRC-03"]["counts"]
        self.assertEqual(s["adam_adlbc_parameter_rows"] * 2, s["adam_adlbc_rows"])
        self.assertEqual(s["adam_adlbc_source_records_used_twice"], 4428)
        sc = self.c["SCP-01"]
        self.assertEqual(sc["counts"]["records"], 4921)
        self.assertEqual(sc["counts"]["records"] + sc["counts"]["records_in_scope_categories"], 59580)
        self.assertEqual(self.c["POP-01"]["counts"]["dm_subjects_without_lb"], 52)

    def test_output_holds_no_result_values_and_no_treatment_data(self):
        def walk(o):
            if isinstance(o, float):
                self.fail("a float in the output could be a lab result")
            if isinstance(o, dict):
                for v in o.values():
                    walk(v)
            if isinstance(o, list):
                for v in o:
                    walk(v)
        walk(self.env)
        text = json.dumps(self.env)
        for banned in ("TRTP", "TRTA", "ARM", "XANOMELINE", "PLACEBO", "mg/dL", "mmol/L", "g/dL"):
            self.assertNotIn(banned, text)

    def test_source_files_are_not_modified(self):
        before = {p.name: p.stat().st_mtime_ns for p in DATA.iterdir()}
        cdisc.run_check(DATA)
        self.assertEqual(before, {p.name: p.stat().st_mtime_ns for p in DATA.iterdir()})

    def test_review_chain_reads_this_flow(self):
        eng = review.run_engine(CASE)
        self.assertEqual(eng["overall_status"], "COMPLETED")
        text = render(eng)
        res = review.check_report(text, eng, CASE)
        self.assertEqual([f for f in res["findings"] if f["severity"] == "FAIL"], [])
        m = res["metrics"]
        self.assertEqual(m["status_match"], m["status_checked"])
        self.assertEqual(m["numbers_traceable"], m["numbers_checked"])
        for fn in (defects.d_status_flip, defects.d_number_off_by_one, defects.d_hash_char, defects.d_row_removed,
                   defects.d_overall_status, defects.d_footer):
            bad = fn(text, eng, CASE)
            self.assertIsNotNone(bad, fn.__name__)
            self.assertTrue(any(f["severity"] == "FAIL" for f in review.check_report(bad, eng, CASE)["findings"]), fn.__name__)

    def test_agent_style_formatting_is_read(self):
        """The investigator agent writes 59,580 with a comma and **FAIL** in bold, and a run header with no date."""
        import re
        eng = review.run_engine(CASE)
        text = render(eng)
        text = re.sub(r"\b(\d{1,3})(\d{3})\b", r"\1,\2", text)
        text = text.replace("| FAIL |", "| **FAIL** |")
        text = re.sub(r"\(2026-12-26\)", "(commit pin, no load run date)", text)
        res = review.check_report(text, eng, CASE)
        self.assertEqual([f for f in res["findings"] if f["severity"] == "FAIL"], [])
        bad = text.replace("59,580", "59,581")
        self.assertTrue(any(f["code"] == "N01" and f["severity"] == "FAIL" for f in review.check_report(bad, eng, CASE)["findings"]))

    def test_audit_copy_is_new_and_never_overwritten(self):
        import io
        import contextlib
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cdisc.main(["check", "--data-dir", str(DATA), "--case-dir", d, "--audit"]), 0)
            out = json.loads(buf.getvalue())
            self.assertTrue(Path(out["audit_copy"]).exists())
            self.assertEqual(Path(out["audit_copy"]).parent, Path(d) / "investigation")


if __name__ == "__main__":
    unittest.main()
