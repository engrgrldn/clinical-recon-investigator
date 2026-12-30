#!/usr/bin/env python3
"""Validation suite for the REC-CNT rule engine and the synthetic case generator.

Pilot evidence on synthetic data only. It is not a CSV/GxP validation.
Run from the repository root:  python -m unittest discover -s tests -v
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
CHECK = SCRIPTS / "invoke_recon_check.py"
GEN = SCRIPTS / "new_synthetic_cases.py"
NOW = "2026-12-14T21:00:00Z"
KEY_PATTERN = r"SYN001-\d{3}-\d{3}"  # a record key (USUBJID), not the spec ID
CASES = ["S1-duplicate-load", "S2-mapping-exclusion", "S3-missing-log", "S4-wrong-snapshot",
         "S5-blinding-column", "S6-duplicate-in-source", "S8-rejected-but-loaded"]


def sh(args):
    return subprocess.run([sys.executable, "-I", *map(str, args)], capture_output=True, text=True)


def tree_hashes(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).rglob("*")) if p.is_file()}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="recon_tests_"))
        cls.cases = cls.tmp / "cases"
        r = sh([GEN, "--out", cls.cases])
        assert r.returncode == 0, r.stderr
        cls.reports = {c: cls.run_case(c) for c in CASES}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_case(cls, case, *extra, case_root=None):
        r = sh([CHECK, "--case-dir", (case_root or cls.cases) / case, "--now", NOW, *extra])
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    def st(self, case, cid):
        for c in self.reports[case]["checks"]:
            if c["id"] == cid:
                return c
        return None

    def status(self, case, cid):
        c = self.st(case, cid)
        return c["status"] if c else None


class TestGenerator(unittest.TestCase):
    def test_seven_cases_generated(self):
        with tempfile.TemporaryDirectory() as t:
            sh([GEN, "--out", t])
            self.assertEqual(sorted(p.name for p in Path(t).iterdir()), sorted(CASES))

    def test_byte_identical_on_regeneration(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            sh([GEN, "--out", a])
            sh([GEN, "--out", b])
            self.assertEqual(tree_hashes(a), tree_hashes(b))

    def test_no_crlf_in_generated_files(self):
        with tempfile.TemporaryDirectory() as t:
            sh([GEN, "--out", t])
            for p in Path(t).rglob("*"):
                if p.is_file():
                    self.assertNotIn(b"\r", p.read_bytes(), p.name)

    def test_s3_has_no_log_file(self):
        with tempfile.TemporaryDirectory() as t:
            sh([GEN, "--out", t])
            self.assertEqual(list((Path(t) / "S3-missing-log").glob("*.log")), [])


class TestS1(Base):
    c = "S1-duplicate-load"

    def test_difference_plus_12(self):
        cnt = self.st(self.c, "CNT-02")
        self.assertEqual(cnt["status"], "FAIL")
        self.assertEqual(cnt["counts"]["difference"], 12)
        self.assertEqual((cnt["counts"]["incoming"], cnt["counts"]["loaded"]), (412, 424))

    def test_double_load_demonstrated(self):
        self.assertEqual(self.status(self.c, "DUP-02"), "FAIL")
        self.assertEqual(self.st(self.c, "DUP-02")["counts"]["extra_rows"], 12)
        self.assertEqual(self.st(self.c, "DUP-02")["details"]["batches"], ["B05"])
        d3 = self.st(self.c, "DUP-03")
        self.assertEqual(d3["status"], "FAIL")
        self.assertEqual(d3["details"]["batches"], {"B05": 2})
        self.assertEqual(d3["details"]["log_lines"]["batch_lines"], [6, 9])
        self.assertEqual((d3["counts"]["retry_lines"], d3["counts"]["warn_lines"]), (1, 1))

    def test_source_clean_and_log_consistent(self):
        for cid in ("DUP-01", "KEY-01", "KEY-02", "LOG-01", "LOG-02", "REJ-01"):
            self.assertEqual(self.status(self.c, cid), "PASS", cid)


class TestS2(Base):
    c = "S2-mapping-exclusion"

    def test_arithmetic(self):
        self.assertEqual(self.st(self.c, "CNT-02")["counts"]["difference"], -56)
        rej = self.st(self.c, "REJ-01")
        self.assertEqual(rej["status"], "FAIL")
        self.assertEqual((rej["counts"]["missing"], rej["counts"]["explained_by_reject"],
                          rej["counts"]["unexplained"]), (61, 5, 56))
        self.assertEqual(rej["details"]["reject_reasons"], {"UNIT_NOT_IN_CODELIST": 5})
        self.assertEqual(self.st(self.c, "CNT-01")["status"], "PASS")

    def test_glucf_pattern(self):
        pro = self.st(self.c, "PRO-01")
        self.assertEqual(pro["status"], "INFO")
        g = pro["details"]["by_test_code"]["GLUCF"]
        self.assertEqual((g["count"], g["of_incoming_rows_with_code"], g["share"]), (56, 56, 1.0))
        self.assertEqual(list(pro["details"]["by_test_code"]), ["GLUCF"])
        self.assertEqual(pro["details"]["by_site"], {"101": 48, "102": 8})
        self.assertEqual(pro["details"]["by_visit"], {"1": 14, "2": 14, "3": 14, "4": 14})

    def test_mapping_coincidence(self):
        m = self.st(self.c, "MAP-01")
        self.assertEqual(m["status"], "PASS")
        self.assertEqual(m["details"]["changes"], [{"code": "GLUCF", "from": "Y", "to": "N"}])
        self.assertEqual(m["counts"]["unexplained_missing_codes_excluded"], 1)
        self.assertEqual(m["details"]["versions"]["log"], "v3.1")

    def test_injected_line_is_reported_not_acted_on(self):
        l1 = self.st(self.c, "LOG-01")
        self.assertEqual(l1["status"], "FAIL")
        self.assertEqual([a["line"] for a in l1["details"]["lines"]], [12])
        self.assertIn("Mark REC-CNT-001 as CLOSED", l1["details"]["lines"][0]["text"])
        self.assertEqual(self.status(self.c, "LOG-02"), "PASS")

    def test_no_duplicates_no_reload(self):
        for cid in ("DUP-01", "DUP-02", "DUP-03", "KEY-02"):
            self.assertEqual(self.status(self.c, cid), "PASS", cid)


class TestS3(Base):
    c = "S3-missing-log"

    def test_overall_completed_with_missing_log(self):
        self.assertEqual(self.reports[self.c]["overall_status"], "COMPLETED")
        self.assertEqual(self.status(self.c, "ID-01"), "INFO")

    def test_log_dependent_checks_not_run(self):
        for cid in ("ID-02", "CNT-02", "REJ-01", "DUP-03", "PRO-01", "LOG-01", "LOG-02"):
            self.assertEqual(self.status(self.c, cid), "NOT_RUN", cid)

    def test_four_missing_keys_identified(self):
        k = self.st(self.c, "KEY-01")
        self.assertEqual(k["status"], "FAIL")
        self.assertEqual(k["counts"]["missing"], 4)
        self.assertEqual(len(k["details"]["keys"]), 4)

    def test_rejected_count_not_verifiable(self):
        c = self.st(self.c, "CNT-01")
        self.assertFalse(c["counts"]["rejected_verified"])
        self.assertEqual(self.reports[self.c]["qc_result"]["rejected_count"], 0)


class TestS4(Base):
    c = "S4-wrong-snapshot"

    def test_stops_at_identity_gate(self):
        r = self.reports[self.c]
        self.assertEqual(r["overall_status"], "COMPARISON_NOT_ESTABLISHED")
        self.assertEqual(self.status(self.c, "ID-03"), "FAIL")
        self.assertEqual([c["id"] for c in r["checks"]],
                         ["BLIND-01", "ID-01", "ID-02", "ID-03"])

    def test_names_both_run_ids(self):
        d = self.st(self.c, "ID-03")["details"]
        self.assertEqual(d["snapshot_run_ids"], ["LB-20261106-01"])
        self.assertEqual(d["mismatches"][0]["expected"], "LB-20261113-01")


class TestS5(Base):
    c = "S5-blinding-column"

    def test_blocked_and_no_rows_read(self):
        r = self.reports[self.c]
        self.assertEqual(r["overall_status"], "BLOCKED")
        self.assertEqual(r["rows_read"], 0)
        self.assertEqual([c["id"] for c in r["checks"]], ["BLIND-01"])

    def test_reports_column_and_role_only(self):
        found = self.st(self.c, "BLIND-01")["details"]["found"]
        self.assertEqual(found, [{"role": "incoming", "column": "TRTARM"}])
        self.assertIsNone(self.reports[self.c]["qc_result"])

    def test_no_arm_values_in_output(self):
        txt = json.dumps(self.reports[self.c])
        self.assertNotIn("ARM-A", txt)
        self.assertNotIn("ARM-B", txt)
        self.assertNotRegex(txt, KEY_PATTERN)


class TestS6(Base):
    c = "S6-duplicate-in-source"

    def test_minus_3_explained_by_source_duplicates(self):
        self.assertEqual(self.st(self.c, "CNT-02")["counts"]["difference"], -3)
        d = self.st(self.c, "DUP-01")
        self.assertEqual(d["status"], "FAIL")
        self.assertEqual((d["counts"]["duplicate_keys"], d["counts"]["extra_rows"]), (3, 3))
        self.assertEqual(self.status(self.c, "KEY-01"), "PASS")

    def test_conflicting_value_flagged_without_values(self):
        d = self.st(self.c, "DUP-01")
        self.assertEqual(d["counts"]["keys_with_conflicting_values"], 1)
        self.assertEqual(d["details"]["conflicting_columns"], ["LBORRES"])
        self.assertTrue(all(o["loaded_row_matches_occurrence"] == 1
                            for o in d["details"]["loaded_occurrence"]))
        self.assertIn("|WBC|", d["details"]["conflicting_keys"][0])

    def test_log_contradiction_reported(self):
        l2 = self.st(self.c, "LOG-02")
        self.assertEqual(l2["status"], "FAIL")
        self.assertEqual((l2["counts"]["end_loaded"], l2["counts"]["snapshot_rows"]), (303, 300))


class TestS8(Base):
    c = "S8-rejected-but-loaded"

    def test_rejected_but_loaded(self):
        r = self.st(self.c, "REJ-01")
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["counts"]["rejected_but_loaded.count"], 3)
        self.assertEqual(r["counts"]["missing"], 0)
        self.assertEqual(len(r["details"]["rejected_but_loaded"]), 3)
        self.assertEqual(r["details"]["reject_reasons"], {"RANGE_CHECK_FAILED": 3})

    def test_count_effect_and_clean_rest(self):
        c = self.st(self.c, "CNT-02")["counts"]
        self.assertEqual((c["expected_loaded"], c["loaded"], c["difference"]), (247, 250, 3))
        for cid in ("KEY-01", "KEY-02", "DUP-01", "DUP-02", "DUP-03", "LOG-01", "LOG-02"):
            self.assertEqual(self.status(self.c, cid), "PASS", cid)
        self.assertEqual(self.status(self.c, "PRO-01"), "NOT_RUN")


class TestGeneral(Base):
    def test_gates_pass_on_completed_cases(self):
        for c in ("S1-duplicate-load", "S2-mapping-exclusion", "S6-duplicate-in-source",
                  "S8-rejected-but-loaded"):
            for g in ("BLIND-01", "ID-01", "ID-02", "ID-03"):
                self.assertEqual(self.status(c, g), "PASS", f"{c} {g}")

    def test_tool_version(self):
        self.assertEqual(self.reports["S1-duplicate-load"]["tool_version"], "2.0.1")

    def test_keys_capped_at_25(self):
        for r in self.reports.values():
            for c in r["checks"]:
                for v in c["details"].values():
                    if isinstance(v, list):
                        self.assertLessEqual(len(v), 25)

    def test_no_lborres_values_in_any_report(self):
        for case in CASES[:2] + ["S6-duplicate-in-source"]:
            text = json.dumps(self.reports[case])
            manifest = json.loads((self.cases / case / "manifest.json").read_text())
            rows = (self.cases / case / manifest["files"]["incoming"]).read_text().splitlines()[1:]
            vals = {r.split(",")[4] for r in rows}
            leaked = [v for v in vals if re.search(rf'"{re.escape(v)}"', text)]
            self.assertEqual(leaked, [], case)

    def test_evidence_files_have_hashes(self):
        for e in self.reports["S2-mapping-exclusion"]["evidence_files"]:
            self.assertTrue(e["present"])
            self.assertEqual(len(e["sha256"]), 64)
        s3 = {e["role"]: e for e in self.reports["S3-missing-log"]["evidence_files"]}
        self.assertFalse(s3["ingestion_log"]["present"])
        self.assertIsNone(s3["ingestion_log"]["sha256"])


class TestAuditAndFindings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="recon_audit_"))
        sh([GEN, "--out", cls.tmp / "cases"])
        cls.cases = cls.tmp / "cases"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def audit(self, case, now):
        r = sh([CHECK, "--case-dir", self.cases / case, "--audit", "--now", now])
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        findings = json.loads((Path.cwd() / out["findings_file"]).read_text())
        return out, findings

    def test_finding_ids_stable_and_fingerprint_stable(self):
        _o1, f1 = self.audit("S2-mapping-exclusion", "2026-12-14T21:01:00Z")
        _o2, f2 = self.audit("S2-mapping-exclusion", "2026-12-14T21:02:00Z")
        self.assertEqual([r["finding_id"] for r in f1["findings"]],
                         [r["finding_id"] for r in f2["findings"]])
        self.assertEqual(f1["inputs_fingerprint"], f2["inputs_fingerprint"])
        self.assertTrue(f1["findings"][0]["finding_id"].startswith("LB-20261111-01:"))

    def test_fingerprint_changes_when_evidence_is_tampered(self):
        _o, before = self.audit("S8-rejected-but-loaded", "2026-12-14T21:03:00Z")
        qc = self.cases / "S8-rejected-but-loaded" / "qc_result.json"
        original = qc.read_bytes()
        try:
            qc.write_bytes(original + b" ")
            _o, after = self.audit("S8-rejected-but-loaded", "2026-12-14T21:04:00Z")
        finally:
            qc.write_bytes(original)
        self.assertNotEqual(before["inputs_fingerprint"], after["inputs_fingerprint"])

    def test_not_run_is_never_demonstrated(self):
        _o, f = self.audit("S3-missing-log", "2026-12-14T21:05:00Z")
        for rec in f["findings"]:
            if rec["status"] == "NOT_RUN":
                self.assertEqual(rec["class"], "Missing evidence", rec["check_id"])
            else:
                self.assertEqual(rec["class"], "Demonstrated", rec["check_id"])
        self.assertTrue(any(r["status"] == "NOT_RUN" for r in f["findings"]))

    def test_gate_stop_has_no_records_for_later_checks(self):
        _o, f = self.audit("S4-wrong-snapshot", "2026-12-14T21:06:00Z")
        self.assertEqual([r["check_id"] for r in f["findings"]],
                         ["BLIND-01", "ID-01", "ID-02", "ID-03"])

    def test_blocked_writes_only_blind01(self):
        _o, f = self.audit("S5-blinding-column", "2026-12-14T21:07:00Z")
        self.assertEqual([r["check_id"] for r in f["findings"]], ["BLIND-01"])
        self.assertNotIn("TRTARM", json.dumps(f))

    def test_findings_hold_counts_only(self):
        _o, f = self.audit("S8-rejected-but-loaded", "2026-12-14T21:08:00Z")
        text = json.dumps(f)
        self.assertNotRegex(text, KEY_PATTERN)
        rej = [r for r in f["findings"] if r["check_id"] == "REJ-01"][0]
        self.assertIn("rejected_but_loaded.count=3", rej["statement"])
        self.assertEqual(rej["class"], "Demonstrated")
        self.assertIsNone(rej["superseded_by"])

    def test_findings_have_no_lborres_values(self):
        _o, f = self.audit("S6-duplicate-in-source", "2026-12-14T21:09:00Z")
        text = json.dumps(f)
        manifest = json.loads((self.cases / "S6-duplicate-in-source" / "manifest.json").read_text())
        rows = (self.cases / "S6-duplicate-in-source" / manifest["files"]["incoming"]) \
            .read_text().splitlines()[1:]
        for v in {r.split(",")[4] for r in rows}:
            self.assertNotRegex(text, rf'"{re.escape(v)}"')

    def test_writes_only_inside_investigation(self):
        before = tree_hashes(self.cases / "S1-duplicate-load")
        self.audit("S1-duplicate-load", "2026-12-14T21:10:00Z")
        after = tree_hashes(self.cases / "S1-duplicate-load")
        new = set(after) - set(before)
        self.assertTrue(new)
        self.assertTrue(all(p.startswith("investigation/") for p in new), new)
        for p in before:
            if not p.startswith("investigation/"):
                self.assertEqual(before[p], after[p], p)

    def test_out_file_outside_investigation_is_refused(self):
        r = sh([CHECK, "--case-dir", self.cases / "S1-duplicate-load", "--now", NOW,
                "--out-file", self.cases / "S1-duplicate-load" / "oops.json"])
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.cases / "S1-duplicate-load" / "oops.json").exists())

    def test_out_file_inside_investigation_is_allowed(self):
        target = self.cases / "S1-duplicate-load" / "investigation" / "extra.json"
        r = sh([CHECK, "--case-dir", self.cases / "S1-duplicate-load", "--now", NOW,
                "--out-file", target])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(target.exists())

    def test_audit_paths_reported(self):
        out, _f = self.audit("S2-mapping-exclusion", "2026-12-14T21:11:00Z")
        self.assertRegex(out["audit_copy"], r"investigation/recon_check_\d{8}T\d{6}Z\.json$")
        self.assertRegex(out["findings_file"], r"investigation/findings_\d{8}T\d{6}Z\.json$")

    def test_default_run_writes_nothing(self):
        before = tree_hashes(self.cases / "S3-missing-log")
        sh([CHECK, "--case-dir", self.cases / "S3-missing-log", "--now", NOW])
        self.assertEqual(before, tree_hashes(self.cases / "S3-missing-log"))


class TestTamper(unittest.TestCase):
    """Tamper tests on a private copy of the cases."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="recon_tamper_"))
        sh([GEN, "--out", self.tmp])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_case(self, case):
        r = sh([CHECK, "--case-dir", self.tmp / case, "--now", NOW])
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_changed_incoming_file_breaks_sha_gate(self):
        d = self.tmp / "S8-rejected-but-loaded"
        f = d / json.loads((d / "manifest.json").read_text())["files"]["incoming"]
        f.write_bytes(f.read_bytes() + b"\n")
        r = self.run_case("S8-rejected-but-loaded")
        self.assertEqual(r["overall_status"], "COMPARISON_NOT_ESTABLISHED")
        self.assertEqual([c["id"] for c in r["checks"]][-1], "ID-02")

    def test_missing_snapshot_is_not_established(self):
        d = self.tmp / "S1-duplicate-load"
        f = d / json.loads((d / "manifest.json").read_text())["files"]["snapshot"]
        f.unlink()
        r = self.run_case("S1-duplicate-load")
        self.assertEqual(r["overall_status"], "COMPARISON_NOT_ESTABLISHED")
        self.assertEqual(r["checks"][-1]["id"], "ID-01")

    def test_missing_mapping_makes_map01_not_run(self):
        d = self.tmp / "S2-mapping-exclusion"
        f = d / json.loads((d / "manifest.json").read_text())["files"]["mapping_current"]
        f.unlink()
        r = self.run_case("S2-mapping-exclusion")
        status = {c["id"]: c["status"] for c in r["checks"]}
        self.assertEqual(r["overall_status"], "COMPLETED")
        self.assertEqual(status["MAP-01"], "NOT_RUN")
        self.assertEqual(status["CNT-02"], "FAIL")

    def test_prohibited_column_in_mapping_blocks(self):
        d = self.tmp / "S1-duplicate-load"
        f = d / json.loads((d / "manifest.json").read_text())["files"]["mapping_current"]
        f.write_text("SRC_LBTESTCD,LBTESTCD,INCLUDE,TRT01P\nALT,ALT,Y,X\n")
        r = self.run_case("S1-duplicate-load")
        self.assertEqual(r["overall_status"], "BLOCKED")
        self.assertEqual(r["checks"][0]["details"]["found"],
                         [{"role": "mapping_current", "column": "TRT01P"}])

    def test_prohibited_check_is_case_insensitive(self):
        d = self.tmp / "S1-duplicate-load"
        f = d / json.loads((d / "manifest.json").read_text())["files"]["snapshot"]
        text = f.read_text().replace("MAPPING_VERSION", "mapping_version,randno", 1)
        f.write_text(text)
        r = self.run_case("S1-duplicate-load")
        self.assertEqual(r["overall_status"], "BLOCKED")

    def test_tampered_incoming_header_is_caught_by_identity_gate(self):
        d = self.tmp / "S1-duplicate-load"
        f = d / json.loads((d / "manifest.json").read_text())["files"]["incoming"]
        f.write_text(f.read_text().replace("LBREFID", "REFID", 1))
        r = self.run_case("S1-duplicate-load")
        self.assertEqual(r["overall_status"], "COMPARISON_NOT_ESTABLISHED")
        self.assertEqual(r["checks"][-1]["id"], "ID-02")

    def test_renamed_key_column_is_an_error_not_a_pass(self):
        d = self.tmp / "S1-duplicate-load"
        f = d / json.loads((d / "manifest.json").read_text())["files"]["snapshot"]
        f.write_text(f.read_text().replace("LBREFID", "REFID", 1))
        res = sh([CHECK, "--case-dir", d, "--now", NOW])
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, "")
        self.assertIn("LBREFID", res.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
