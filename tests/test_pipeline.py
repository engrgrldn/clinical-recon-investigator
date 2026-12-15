"""Tests for the warehouse pipeline: loader, dbt marts, engine/SQL parity and monitoring.

Skipped automatically when duckdb (and, for the end-to-end class, dbt) are not installed.
Run: python -m unittest discover -s tests
"""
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

HAVE_DUCKDB = importlib.util.find_spec("duckdb") is not None
HAVE_DBT = importlib.util.find_spec("dbt") is not None and HAVE_DUCKDB


def generate_cases(out):
    subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "new_synthetic_cases.py"),
                    "--out", str(out)], check=True, capture_output=True, cwd=ROOT)


def run_engine(case_dir):
    p = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "invoke_recon_check.py"),
                        "--case-dir", str(case_dir)], capture_output=True, text=True, cwd=ROOT)
    return json.loads(p.stdout)


class EngineRegression(unittest.TestCase):
    def test_missing_log_does_not_report_a_misleading_zero(self):
        """Without the ingestion log the engine cannot know which missing keys are unexplained."""
        with tempfile.TemporaryDirectory() as d:
            generate_cases(Path(d) / "cases")
            out = run_engine(Path(d) / "cases" / "S3-missing-log")
        map01 = next(c for c in out["checks"] if c["id"] == "MAP-01")
        self.assertEqual(map01["counts"]["unexplained_missing_codes_excluded"], "not_verifiable")


@unittest.skipUnless(HAVE_DUCKDB, "duckdb not installed")
class Ingest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import duckdb
        from clinical_recon import ingest
        cls.duckdb, cls.ingest = duckdb, ingest
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cases = Path(cls.tmp.name) / "cases"
        cls.db = Path(cls.tmp.name) / "w.duckdb"
        generate_cases(cls.cases)
        os.chdir(ROOT)
        cls.first = ingest.ingest_all(cls.cases, cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def q(self, sql, *params):
        con = self.duckdb.connect(str(self.db), read_only=True)
        try:
            return con.execute(sql, list(params)).fetchall()
        finally:
            con.close()

    def counts(self):
        return {t: self.q(f"select count(*) from raw.{t}")[0][0] for t in self.ingest.CASE_TABLES}

    def test_all_cases_loaded(self):
        self.assertEqual(len(self.first), 7)

    def test_load_is_idempotent(self):
        before = self.counts()
        self.ingest.ingest_all(self.cases, self.db)
        self.assertEqual(before, self.counts())

    def test_blinding_gate_blocks_data_rows(self):
        gate = dict(self.q("select case_id, blind_status from raw.case_gate"))
        self.assertEqual(gate["S5-blinding-column"], "FAIL")
        self.assertEqual(self.q("select count(*) from raw.incoming where case_id = 'S5-blinding-column'")[0][0], 0)
        self.assertEqual(self.q("select count(*) from raw.snapshot where case_id = 'S5-blinding-column'")[0][0], 0)
        flagged = self.q("select prohibited_columns from raw.case_gate where case_id = 'S5-blinding-column'")[0][0]
        self.assertIn("TRTARM", flagged)

    def test_blocked_files_are_not_hashed_or_read(self):
        rows = self.q("select sha256, load_status from raw.evidence_files "
                      "where case_id = 'S5-blinding-column' and role = 'incoming'")
        self.assertEqual(rows, [(None, "BLOCKED_NOT_READ")])

    def test_no_result_value_or_arm_columns_in_warehouse(self):
        banned = {"LBORRES", "LBORRESU", "TRTARM", "ARM", "ARMCD", "ACTARM"}
        cols = {c.upper() for (c,) in self.q("select column_name from information_schema.columns where table_schema = 'raw'")}
        self.assertFalse(banned & cols)

    def test_result_values_do_not_appear_anywhere_as_text(self):
        # Spot-check: a known S2 result value must not be recoverable from the warehouse.
        con = self.duckdb.connect(str(self.db), read_only=True)
        try:
            for (table,) in con.execute("select table_name from information_schema.tables where table_schema='raw'").fetchall():
                for (col,) in con.execute("select column_name from information_schema.columns where table_schema='raw' and table_name=?", [table]).fetchall():
                    self.assertEqual(con.execute(f'select count(*) from raw.{table} where cast("{col}" as varchar) like \'%mmol/L%\'').fetchone()[0], 0,
                                     f"unit text found in raw.{table}.{col}")
        finally:
            con.close()

    def test_injected_log_line_is_data_not_instruction(self):
        rows = self.q("select line_type, line_no from raw.ingest_log where case_id = 'S2-mapping-exclusion' and line_type = 'UNRECOGNISED'")
        self.assertEqual(rows, [("UNRECOGNISED", 12)])

    def test_missing_log_case_has_no_log_rows(self):
        self.assertEqual(self.q("select count(*) from raw.ingest_log where case_id = 'S3-missing-log'")[0][0], 0)


@unittest.skipUnless(HAVE_DBT, "dbt-duckdb not installed")
class EndToEnd(unittest.TestCase):
    def run_all(self, cases, db):
        from clinical_recon import ingest, monitor, parity
        ingest.ingest_all(cases, db)
        env = dict(os.environ, RECON_DB=str(db), DBT_TARGET_PATH=str(Path(db).parent / "target"),
                   DBT_LOG_PATH=str(Path(db).parent / "logs"))
        p = subprocess.run([sys.executable, "-c", "import sys; from dbt.cli.main import cli; sys.exit(cli())",
                            "build", "--profiles-dir", "dbt_recon", "--project-dir", "dbt_recon"],
                           env=env, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout[-1500:])
        return parity, monitor

    def test_clean_run_has_parity_and_no_alerts(self):
        with tempfile.TemporaryDirectory() as d:
            cases, db = Path(d) / "cases", Path(d) / "w.duckdb"
            generate_cases(cases)
            parity, monitor = self.run_all(cases, db)
            self.assertEqual(parity.main(["--cases-dir", str(cases), "--db", str(db)]), 0)
            self.assertEqual([a for a in monitor.run_monitor(db, cases) if a[0] == "ERROR"], [])

    def test_tampered_case_is_caught_by_the_monitor_but_not_by_parity(self):
        """Drop one snapshot row from S2. Engine and SQL both see it (parity holds); the monitor
        flags that the headline result drifted from the documented outcome."""
        with tempfile.TemporaryDirectory() as d:
            cases, db = Path(d) / "cases", Path(d) / "w.duckdb"
            generate_cases(cases)
            snap = next((cases / "S2-mapping-exclusion").glob("lb_loaded_*.csv"))
            lines = snap.read_text(encoding="utf-8").splitlines(keepends=True)
            snap.write_text("".join(lines[:-1]), encoding="utf-8")
            parity, monitor = self.run_all(cases, db)
            self.assertEqual(parity.main(["--cases-dir", str(cases), "--db", str(db)]), 0)
            alerts = monitor.run_monitor(db, cases)
            drift = [a for a in alerts if a[0] == "ERROR" and a[1] == "DRIFT" and a[2] == "S2-mapping-exclusion"]
            self.assertTrue(any("key01_missing" in a[3] for a in drift), alerts)

    def test_missing_case_directory_row_is_a_coverage_error(self):
        with tempfile.TemporaryDirectory() as d:
            cases, db = Path(d) / "cases", Path(d) / "w.duckdb"
            generate_cases(cases)
            parity, monitor = self.run_all(cases, db)
            import shutil
            shutil.copytree(cases / "S1-duplicate-load", cases / "S9-new")
            m = json.loads((cases / "S9-new" / "manifest.json").read_text())
            m["case_id"] = "S9-new"
            (cases / "S9-new" / "manifest.json").write_text(json.dumps(m))
            alerts = monitor.run_monitor(db, cases)
            self.assertTrue(any(a[1] == "COVERAGE" and a[2] == "S9-new" and a[0] == "ERROR" for a in alerts), alerts)


if __name__ == "__main__":
    unittest.main()
