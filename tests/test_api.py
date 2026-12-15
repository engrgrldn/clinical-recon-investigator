"""Read-only API: behaviour, validation, auth, error handling and the no-values guarantee.

Needs duckdb, dbt-duckdb, fastapi and httpx; skipped otherwise.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

HAVE = all(importlib.util.find_spec(m) is not None for m in ("duckdb", "dbt", "fastapi", "httpx"))


@unittest.skipUnless(HAVE, "duckdb, dbt, fastapi or httpx not installed")
class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from clinical_recon import run_pipeline
        cls.tmp = tempfile.TemporaryDirectory()
        cases, cls.db = Path(cls.tmp.name) / "cases", Path(cls.tmp.name) / "w.duckdb"
        subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "new_synthetic_cases.py"), "--out", str(cases)],
                       check=True, capture_output=True, cwd=ROOT)
        os.chdir(ROOT)
        rc = run_pipeline.main(["--cases-dir", str(cases), "--db", str(cls.db)])
        assert rc == 0, "fixture pipeline failed"
        cls.env = mock.patch.dict(os.environ, {"RECON_DB": str(cls.db)})
        cls.env.start()
        os.environ.pop("RECON_API_KEY", None)
        from clinical_recon.api import create_app
        cls.client = TestClient(create_app())

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.tmp.cleanup()

    def test_health_and_ready(self):
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        self.assertEqual(self.client.get("/ready").status_code, 200)

    def test_list_cases_and_filter(self):
        rows = self.client.get("/cases").json()
        self.assertEqual(len(rows), 7)
        status = {r["case_id"]: r["overall_status"] for r in rows}
        self.assertEqual(status["S5-blinding-column"], "BLOCKED")
        self.assertEqual(status["S4-wrong-snapshot"], "COMPARISON_NOT_ESTABLISHED")
        blocked = self.client.get("/cases", params={"status": "BLOCKED"}).json()
        self.assertEqual([r["case_id"] for r in blocked], ["S5-blinding-column"])
        self.assertEqual(self.client.get("/cases", params={"status": "bogus"}).status_code, 422)

    def test_case_detail_s2(self):
        d = self.client.get("/cases/S2-mapping-exclusion").json()
        self.assertEqual(d["overall_status"], "COMPLETED")
        self.assertEqual(d["checks"]["KEY-01"]["metrics"]["missing"], 61)
        self.assertEqual(d["checks"]["REJ-01"]["metrics"]["unexplained"], 56)
        self.assertEqual(d["checks"]["CNT-02"]["status"], "FAIL")
        self.assertEqual(d["gates"]["BLIND-01"], "PASS")
        self.assertEqual(d["qc_reported"]["incoming"], 500)

    def test_blocked_case_exposes_no_checks(self):
        d = self.client.get("/cases/S5-blinding-column").json()
        self.assertEqual(d["overall_status"], "BLOCKED")
        self.assertEqual(d["checks"], {})
        self.assertEqual(d["gates"]["BLIND-01"], "FAIL")

    def test_unknown_and_malformed_case_ids(self):
        self.assertEqual(self.client.get("/cases/NOPE").status_code, 404)
        self.assertEqual(self.client.get("/cases/NOPE").json(), {"error": "case not found"})
        for bad in ("a%27%20or%201%3D1", "x" * 200, ".hidden", "-lead"):
            self.assertEqual(self.client.get(f"/cases/{bad}").status_code, 422, bad)
        # Path traversal never reaches a handler: it is rejected by routing (404) or validation (422).
        for bad in ("..%2F..%2Fetc", "%2e%2e/%2e%2e/etc/passwd"):
            r = self.client.get(f"/cases/{bad}")
            self.assertIn(r.status_code, (404, 422), bad)
            self.assertNotIn("root:", r.text)

    def test_key_diff_default_excludes_matched_and_pages(self):
        r = self.client.get("/cases/S2-mapping-exclusion/key-diff", params={"limit": 10}).json()
        self.assertEqual(r["total"], 61)
        self.assertEqual(len(r["rows"]), 10)
        self.assertNotIn("matched", {x["diff_class"] for x in r["rows"]})
        unexplained = self.client.get("/cases/S2-mapping-exclusion/key-diff",
                                      params={"diff_class": "missing_unexplained", "limit": 100}).json()
        self.assertEqual(unexplained["total"], 56)
        self.assertEqual({x["lbtestcd"] for x in unexplained["rows"]}, {"GLUCF"})
        page2 = self.client.get("/cases/S2-mapping-exclusion/key-diff", params={"limit": 10, "offset": 10}).json()
        self.assertNotEqual(r["rows"][0]["record_key"], page2["rows"][0]["record_key"])

    def test_key_diff_validation(self):
        base = "/cases/S2-mapping-exclusion/key-diff"
        self.assertEqual(self.client.get(base, params={"limit": 101}).status_code, 422)
        self.assertEqual(self.client.get(base, params={"limit": 0}).status_code, 422)
        self.assertEqual(self.client.get(base, params={"offset": -1}).status_code, 422)
        self.assertEqual(self.client.get(base, params={"diff_class": "x"}).status_code, 422)
        self.assertEqual(self.client.get("/cases/NOPE/key-diff").status_code, 404)

    def test_ops_endpoints(self):
        runs = self.client.get("/runs").json()
        self.assertTrue({"ingest", "dbt_build", "parity", "monitor"} <= {r["step"] for r in runs})
        self.assertIsInstance(self.client.get("/alerts").json(), list)

    def test_no_result_values_or_blinded_columns_anywhere(self):
        blob = "".join(self.client.get(u).text for u in (
            "/cases", "/cases/S1-duplicate-load", "/cases/S5-blinding-column", "/cases/S2-mapping-exclusion",
            "/cases/S6-duplicate-in-source/key-diff", "/alerts", "/runs"))
        for needle in ("mmol/L", "LBORRES", "TRTARM", "ARM-A", "ARM-B"):
            self.assertNotIn(needle, blob)

    def test_api_is_read_only(self):
        spec = self.client.get("/openapi.json").json()
        methods = {m for path in spec["paths"].values() for m in path}
        self.assertEqual(methods, {"get"})
        self.assertEqual(self.client.post("/cases").status_code, 405)
        self.assertEqual(self.client.delete("/cases/S1-duplicate-load").status_code, 405)

    def test_api_key_required_when_configured(self):
        with mock.patch.dict(os.environ, {"RECON_API_KEY": "s3cret"}):
            self.assertEqual(self.client.get("/health").status_code, 200)
            self.assertEqual(self.client.get("/cases").status_code, 401)
            self.assertEqual(self.client.get("/cases", headers={"X-API-Key": "wrong"}).status_code, 401)
            self.assertEqual(self.client.get("/cases", headers={"X-API-Key": "s3cret"}).status_code, 200)
            self.assertEqual(self.client.get("/cases").headers["www-authenticate"], "ApiKey")

    def test_missing_warehouse_is_503_not_500(self):
        with mock.patch.dict(os.environ, {"RECON_DB": str(Path(self.tmp.name) / "absent.duckdb")}):
            r = self.client.get("/cases")
            self.assertEqual(r.status_code, 503)
            self.assertIn("retry-after", r.headers)
            self.assertEqual(self.client.get("/health").status_code, 200)

    def test_unbuilt_warehouse_is_503_and_ops_lists_are_empty(self):
        import duckdb
        empty = Path(self.tmp.name) / "empty.duckdb"
        duckdb.connect(str(empty)).close()
        with mock.patch.dict(os.environ, {"RECON_DB": str(empty)}):
            self.assertEqual(self.client.get("/cases").status_code, 503)
            self.assertEqual(self.client.get("/alerts").json(), [])
            self.assertEqual(self.client.get("/runs").json(), [])


if __name__ == "__main__":
    unittest.main()
