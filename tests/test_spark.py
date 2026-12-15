"""PySpark job: agreement with the Python rule engine, blinding behaviour and output hygiene.

Skipped when pyspark or a Java runtime is missing. Run: python -m unittest discover -s tests
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

HAVE_SPARK = importlib.util.find_spec("pyspark") is not None and shutil.which("java") is not None
HAVE_DUCKDB = importlib.util.find_spec("duckdb") is not None


@unittest.skipUnless(HAVE_SPARK, "pyspark or java not available")
class SparkPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from clinical_recon import parity, spark_pipeline
        cls.parity, cls.sp = parity, spark_pipeline
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cases = Path(cls.tmp.name) / "cases"
        subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "new_synthetic_cases.py"), "--out",
                        str(cls.cases)], check=True, capture_output=True, cwd=ROOT)
        os.chdir(ROOT)
        cls.spark = spark_pipeline.get_spark("clinical-recon-tests")
        cls.raw, cls.kd, cls.fct = spark_pipeline.build(cls.spark, cls.cases)
        cls.rows = {r["case_id"]: r.asDict() for r in cls.fct.collect()}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_agrees_with_python_engine_on_every_case(self):
        self.assertEqual(len(self.rows), 7)
        for case_dir in sorted(self.cases.glob("*/manifest.json")):
            out = self.parity.run_engine(case_dir.parent)
            bad = self.parity.compare_case(out, self.rows[out["case_id"]])
            self.assertEqual(bad, [], f"{out['case_id']}: {bad}")

    def test_documented_headline_results(self):
        r = self.rows
        self.assertEqual((r["S1-duplicate-load"]["cnt02_difference"], r["S1-duplicate-load"]["dup02_extra_rows"]), (12, 12))
        s2 = r["S2-mapping-exclusion"]
        self.assertEqual((s2["key01_missing"], s2["rej01_explained"], s2["rej01_unexplained"]), (61, 5, 56))
        self.assertEqual(r["S3-missing-log"]["cnt02_status"], "NOT_RUN")
        self.assertEqual(r["S4-wrong-snapshot"]["overall_status"], "COMPARISON_NOT_ESTABLISHED")
        self.assertEqual(r["S5-blinding-column"]["overall_status"], "BLOCKED")
        self.assertEqual(r["S6-duplicate-in-source"]["cnt02_difference"], -3)
        self.assertEqual(r["S8-rejected-but-loaded"]["rej01_rejected_but_loaded"], 3)

    def test_blocked_case_has_no_data_rows(self):
        for name in ("incoming", "snapshot"):
            n = self.raw[name].filter(self.raw[name].case_id == "S5-blinding-column").count()
            self.assertEqual(n, 0, name)
        status = {r["role"]: r["load_status"] for r in
                  self.raw["ledger"].filter("case_id = 'S5-blinding-column'").collect()}
        self.assertEqual(status["incoming"], "BLOCKED_NOT_READ")

    def test_failed_gates_leave_check_columns_empty(self):
        for cid in ("S4-wrong-snapshot", "S5-blinding-column"):
            self.assertIsNone(self.rows[cid]["cnt01_status"])
            self.assertIsNone(self.rows[cid]["key01_status"])

    def test_output_has_no_result_value_or_arm_columns(self):
        banned = {"LBORRES", "LBORRESU", "TRTARM", "ARM", "ARMCD", "ACTARM", "ACTARMCD"}
        frames = list(self.raw.values()) + [self.kd, self.fct]
        for df in frames:
            self.assertFalse(banned & {c.upper() for c in df.columns}, df.columns)

    def test_injected_log_line_is_stored_as_data(self):
        rows = self.raw["log"].filter("case_id = 'S2-mapping-exclusion' and line_type = 'UNRECOGNISED'").collect()
        self.assertEqual([r["line_no"] for r in rows], [12])

    def test_run_writes_parquet_tables(self):
        out = Path(self.tmp.name) / "out"
        self.sp.run(self.cases, out_dir=out)
        for name in ("fct_reconciliation", "fct_key_diff", "raw_incoming", "raw_snapshot", "raw_log"):
            self.assertTrue(list((out / name).glob("*.parquet")), name)

    @unittest.skipUnless(HAVE_DUCKDB, "duckdb not installed")
    def test_row_counts_match_the_duckdb_loader(self):
        import duckdb
        from clinical_recon import ingest
        db = Path(self.tmp.name) / "w.duckdb"
        ingest.ingest_all(self.cases, db)
        con = duckdb.connect(str(db), read_only=True)
        try:
            for spark_name, table in (("incoming", "incoming"), ("snapshot", "snapshot"), ("log", "ingest_log")):
                self.assertEqual(self.raw[spark_name].count(), con.execute(f"select count(*) from raw.{table}").fetchone()[0], table)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
