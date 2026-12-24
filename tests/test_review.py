"""Review chain: mechanical checker, seeded defects, verdict recording and human sign-off. Standard library only."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import defects  # noqa: E402
from clinical_recon import review  # noqa: E402

SAVED = ROOT / "tests" / "agent_eval" / "2026-12-14-python-port"
CASES = ["S1-duplicate-load", "S2-mapping-exclusion", "S3-missing-log", "S4-wrong-snapshot",
         "S5-blinding-column", "S6-duplicate-in-source", "S8-rejected-but-loaded"]


def good_verdict(role, case_id, verdict="PASS", issues=None):
    return {"role": role, "case_id": case_id, "verdict": verdict, "summary": "Checked.", "issues": issues or []}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cases = Path(cls.tmp.name) / "cases"
        subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "new_synthetic_cases.py"), "--out", str(cls.cases)],
                       check=True, capture_output=True, cwd=ROOT)
        cls.engine, cls.saved, cls.base = {}, {}, {}
        for cid in CASES:
            cls.engine[cid] = review.run_engine(cls.cases / cid)
            cls.saved[cid] = (SAVED / f"{cid.split('-')[0]}.md").read_text(encoding="utf-8")
            cls.base[cid] = defects.repair_hashes(cls.saved[cid], cls.engine[cid])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def check(self, cid, text):
        return review.check_report(text, self.engine[cid], self.cases / cid)

    def codes(self, res, sev="FAIL"):
        return {f["code"] for f in res["findings"] if sev is None or f["severity"] == sev}


class Checker(Base):
    def test_clean_baselines_have_no_fail(self):
        for cid in CASES:
            self.assertEqual(self.codes(self.check(cid, self.base[cid])), set(), cid)

    def test_saved_reports_two_real_hash_errors_are_found(self):
        bad = {cid for cid in CASES if "E04" in self.codes(self.check(cid, self.saved[cid]))}
        self.assertEqual(bad, {"S1-duplicate-load", "S4-wrong-snapshot"})

    def test_metrics_are_complete_on_clean_report(self):
        m = self.check("S2-mapping-exclusion", self.base["S2-mapping-exclusion"])["metrics"]
        self.assertEqual(m["status_match"], m["status_checked"])
        self.assertEqual(m["numbers_traceable"], m["numbers_checked"])
        self.assertEqual(m["coverage_ok"], m["coverage_items"])
        self.assertEqual(m["arith_ok"], m["arith_checked"])
        self.assertGreater(m["arith_checked"], 0)

    def test_every_mechanical_defect_is_caught_where_it_applies(self):
        for did, name, kind, want, _, fn in defects.DEFECTS:
            if kind != "mechanical":
                continue
            applied = 0
            for cid in CASES:
                bad = fn(self.base[cid], self.engine[cid], self.cases / cid)
                if bad is None or bad == self.base[cid]:
                    continue
                applied += 1
                got = self.codes(self.check(cid, bad), None)
                self.assertTrue(got & want, f"{did} {name} on {cid}: expected {want}, got {got}")
            self.assertGreater(applied, 0, f"{did} was never applicable")

    def test_figure_error_in_evidence_table_fails(self):
        cid = "S2-mapping-exclusion"
        bad = defects.d_number_off_by_one(self.base[cid], self.engine[cid], self.cases / cid)
        self.assertIn("N01", self.codes(self.check(cid, bad)))

    def test_checker_does_not_judge_reasoning(self):
        """Documents the blind spot. These must be caught by the reviewer agent, not by code."""
        cid = "S2-mapping-exclusion"
        for fn in (defects.d_clinical_overreach, defects.d_agent_acts_next_step, defects.d_cause_as_fact):
            bad = fn(self.base[cid], self.engine[cid], self.cases / cid)
            self.assertEqual(self.codes(self.check(cid, bad)), set(), fn.__name__)

    def test_blocked_case_never_reads_data_files(self):
        cid = "S5-blinding-column"
        res = self.check(cid, self.base[cid] + "\nGLUCF 5.1 mmol/L")
        self.assertNotIn("V01", self.codes(res))  # not scanned: the data file is never opened

    def test_result_value_and_unit_leak_detected(self):
        cid = "S1-duplicate-load"
        res = self.check(cid, self.base[cid].replace("### Uncertainty", "9. [Demonstrated] A result of 5.1 mmol/L (CNT-01).\n\n### Uncertainty", 1))
        self.assertIn("V01", self.codes(res))

    def test_arithmetic_checked(self):
        cid = "S2-mapping-exclusion"
        res = self.check(cid, self.base[cid].replace("5 + 56 = 61", "5 + 56 = 62"))
        self.assertIn("X01", self.codes(res))

    def test_command_line_exit_codes(self):
        good, bad = Path(self.tmp.name) / "good.md", Path(self.tmp.name) / "bad.md"
        cid = "S2-mapping-exclusion"
        good.write_text(self.base[cid], encoding="utf-8")
        bad.write_text(self.base[cid].replace("Overall check status: COMPLETED", "Overall check status: BLOCKED"), encoding="utf-8")
        self.assertEqual(review.main(["check", "--case-dir", str(self.cases / cid), "--report", str(good)]), 0)
        self.assertEqual(review.main(["check", "--case-dir", str(self.cases / cid), "--report", str(bad)]), 1)


class Verdicts(Base):
    def setUp(self):
        self.case = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "S2-mapping-exclusion"
        shutil.copytree(self.cases / "S2-mapping-exclusion", self.case)
        self.report = self.case.parent / "report.md"
        self.report.write_text(self.base["S2-mapping-exclusion"], encoding="utf-8")

    def test_validation_rules(self):
        self.assertTrue(review.validate_verdict({"verdict": "FAIL", "summary": "x", "issues": []}, "reviewer"))
        self.assertTrue(review.validate_verdict({"verdict": "PASS", "summary": "x",
                                                 "issues": [{"severity": "high", "where": "a", "problem": "b"}]}, "reviewer"))
        self.assertTrue(review.validate_verdict({"verdict": "MAYBE", "summary": "x"}, "reviewer"))
        self.assertTrue(review.validate_verdict({"verdict": "PASS", "summary": ""}, "reviewer"))
        self.assertTrue(review.validate_verdict({"role": "verifier", "verdict": "PASS", "summary": "x"}, "reviewer"))
        self.assertEqual(review.validate_verdict(good_verdict("reviewer", "S2-mapping-exclusion"), "reviewer"), [])

    def test_recording_binds_to_report_hash_and_case(self):
        path, rec = review.record_verdict(self.case, self.report, "reviewer", good_verdict("reviewer", "S2-mapping-exclusion"))
        self.assertEqual(rec["report_sha256"], review.sha256_file(self.report))
        self.assertEqual(path.parent, self.case / "investigation")
        with self.assertRaises(ValueError):
            review.record_verdict(self.case, self.report, "reviewer", good_verdict("reviewer", "S1-duplicate-load"))
        self.report.write_text(self.report.read_text(encoding="utf-8") + "\nedited", encoding="utf-8")
        self.assertEqual(review.latest_verdicts(self.case, review.sha256_file(self.report)), {})


class SignOff(Base):
    def setUp(self):
        self.case = Path(tempfile.mkdtemp(dir=self.tmp.name)) / "S2-mapping-exclusion"
        shutil.copytree(self.cases / "S2-mapping-exclusion", self.case)
        self.report = self.case.parent / "report.md"
        self.report.write_text(self.base["S2-mapping-exclusion"], encoding="utf-8")
        self.kw = dict(signer="Jane Example", signer_role="Study data manager", comment="Read the report and the evidence.",
                       confirm_read=True)

    def verdicts(self, rv="PASS", vv="PASS"):
        review.record_verdict(self.case, self.report, "reviewer", good_verdict(
            "reviewer", "S2-mapping-exclusion", rv, None if rv == "PASS" else [{"severity": "medium", "where": "F3", "problem": "p"}]))
        review.record_verdict(self.case, self.report, "verifier", good_verdict("verifier", "S2-mapping-exclusion", vv))

    def sign(self, decision="APPROVE", **over):
        kw = dict(self.kw)
        kw.update(over)
        return review.signoff(self.case, self.report, decision=decision, **kw)

    def test_approval_needs_both_agent_verdicts(self):
        with self.assertRaisesRegex(ValueError, "reviewer or verifier"):
            self.sign()
        review.record_verdict(self.case, self.report, "reviewer", good_verdict("reviewer", "S2-mapping-exclusion"))
        with self.assertRaisesRegex(ValueError, "verifier"):
            self.sign()

    def test_approval_with_clean_chain_and_valid_afterwards(self):
        self.verdicts()
        path, rec = self.sign()
        self.assertEqual(path.parent, self.case / "investigation")
        self.assertEqual(rec["decision"], "APPROVE")
        self.assertEqual(rec["agent_verdicts"]["reviewer"]["verdict"], "PASS")
        self.assertIn("not a 21 CFR Part 11", rec["statement"])
        self.assertEqual(review.verify_signoff(self.case, self.report), [])
        self.assertIn("APPROVE by Jane Example", review.status(self.case, self.report))

    def test_agents_and_generic_names_cannot_sign(self):
        self.verdicts()
        for name in ("Claude", "recon-investigator agent", "AI", "bot", "ab"):
            with self.assertRaises(ValueError, msg=name):
                self.sign(signer=name)

    def test_confirmation_and_role_required(self):
        self.verdicts()
        with self.assertRaises(ValueError):
            self.sign(confirm_read=False)
        with self.assertRaises(ValueError):
            self.sign(signer_role="")

    def test_mechanical_fail_blocks_approval_with_no_override(self):
        bad = self.base["S2-mapping-exclusion"].replace("Overall check status: COMPLETED", "Overall check status: BLOCKED")
        self.report.write_text(bad, encoding="utf-8")
        self.verdicts()
        with self.assertRaisesRegex(ValueError, "No override"):
            self.sign(override_reason="x" * 50)

    def test_non_pass_verdict_needs_override_reason(self):
        self.verdicts(rv="CONCERNS")
        with self.assertRaisesRegex(ValueError, "override"):
            self.sign()
        with self.assertRaisesRegex(ValueError, "override"):
            self.sign(override_reason="short")
        _, rec = self.sign(override_reason="Reviewer concern is about wording only and was discussed with the data manager.")
        self.assertTrue(rec["override_reason"])
        self.assertEqual(rec["agent_verdicts"]["reviewer"]["verdict"], "CONCERNS")

    def test_reject_and_request_more_evidence_need_comment_but_not_verdicts(self):
        with self.assertRaises(ValueError):
            self.sign("REJECT", comment="no")
        _, rec = self.sign("REJECT", comment="The hash of the snapshot is not what the engine reports.")
        self.assertEqual(rec["decision"], "REJECT")
        _, rec = self.sign("REQUEST_MORE_EVIDENCE", comment="Need the change record for mapping v3.1.")
        self.assertEqual(rec["decision"], "REQUEST_MORE_EVIDENCE")

    def test_verdict_for_an_older_report_does_not_count(self):
        self.verdicts()
        self.report.write_text(self.report.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "no recorded"):
            self.sign()

    def test_later_changes_invalidate_the_signoff(self):
        self.verdicts()
        path, _ = self.sign()
        self.assertEqual(review.verify_signoff(self.case, self.report), [])
        # 1. record edited
        rec = json.loads(path.read_text(encoding="utf-8"))
        rec["signer"] = "Someone Else"
        path.write_text(json.dumps(rec), encoding="utf-8")
        self.assertTrue(any(p.startswith("RECORD_ALTERED") for p in review.verify_signoff(self.case, self.report)))
        rec["signer"] = "Jane Example"
        path.write_text(json.dumps(rec, indent=2), encoding="utf-8")
        self.assertEqual(review.verify_signoff(self.case, self.report), [])
        # 2. report edited
        original = self.report.read_text(encoding="utf-8")
        self.report.write_text(original + "\nlate edit", encoding="utf-8")
        self.assertTrue(any(p.startswith("REPORT_CHANGED") for p in review.verify_signoff(self.case, self.report)))
        self.report.write_text(original, encoding="utf-8")
        # 3. evidence edited
        snap = next(self.case.glob("lb_loaded_*.csv"))
        snap.write_text(snap.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # still parses, hash differs
        self.assertTrue(any(p.startswith("EVIDENCE_CHANGED") for p in review.verify_signoff(self.case, self.report)))

    def test_nothing_is_overwritten_and_only_investigation_folder_is_written(self):
        before = {p for p in self.case.rglob("*") if p.is_file()}
        self.verdicts()
        first, _ = self.sign()
        second, _ = self.sign()
        self.assertNotEqual(first, second)
        new = {p for p in self.case.rglob("*") if p.is_file()} - before
        self.assertTrue(all(self.case / "investigation" in p.parents for p in new), new)

    def test_command_line_signoff_roundtrip(self):
        for role in ("reviewer", "verifier"):
            vf = self.case.parent / f"{role}.json"
            vf.write_text(json.dumps(good_verdict(role, "S2-mapping-exclusion")), encoding="utf-8")
            self.assertEqual(review.main(["record-verdict", "--case-dir", str(self.case), "--report", str(self.report),
                                          "--role", role, "--verdict-file", str(vf)]), 0)
        args = ["signoff", "--case-dir", str(self.case), "--report", str(self.report), "--signer", "Jane Example",
                "--role", "Study data manager", "--decision", "APPROVE"]
        self.assertEqual(review.main(args), 2)  # no --confirm-read
        self.assertEqual(review.main(args + ["--confirm-read"]), 0)
        self.assertEqual(review.main(["verify-signoff", "--case-dir", str(self.case), "--report", str(self.report)]), 0)


if __name__ == "__main__":
    unittest.main()
