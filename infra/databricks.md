# Databricks (Free Edition) deployment guide

**Status: written, not run.** No Databricks workspace was available while this was built. The PySpark job
itself is tested locally (`tests/test_spark.py`, parity against the Python engine, Parquet output). The bundle
(`databricks.yml`), the Delta write path (`--catalog` and `--schema`) and reading from a Unity Catalog volume have
not been run anywhere. Treat the first deploy as the test.

## What gets deployed

| Resource | Purpose |
|---|---|
| Schema `<catalog>.<schema>` | Holds the Delta tables and the volume |
| Volume `cases` | The synthetic transfer files, logs and mappings. The generator task writes them, the Spark task reads them |
| Job `clinical-recon-spark` | Task 1 `recon-generate`, then task 2 `recon-spark --catalog ... --schema ...`, on serverless compute |
| Delta tables | `raw_gate`, `raw_ledger`, `raw_incoming`, `raw_snapshot`, `raw_log`, `fct_key_diff`, `fct_reconciliation` |

The job installs the project wheel. Result values are never written: only `sha256("LBORRES|LBORRESU")`.

## Steps

1. Sign up for Databricks Free Edition and open the workspace.
2. Install the Databricks CLI (v0.2xx or later) and run `databricks auth login --host https://<your-workspace>`.
3. In the workspace, open Catalog and note your catalog name (usually `workspace`). If it differs, pass `--var catalog=<name>`.
4. From the repository root:
   ```
   pip install build
   rm -rf dist && python -m build --wheel          # exactly one wheel must be in dist/
   databricks bundle validate
   databricks bundle deploy
   databricks bundle run clinical_recon_spark
   ```
5. Check the result in a SQL editor or notebook:
   ```sql
   SELECT case_id, overall_status, cnt02_difference, key01_missing
   FROM workspace.<your_dev_schema>.fct_reconciliation ORDER BY case_id;
   ```
   Expected: 7 rows. S1 +12, S2 key01_missing 61, S3 log missing, S4 COMPARISON_NOT_ESTABLISHED, S5 BLOCKED, S6 -3, S8 +3.
6. Remove everything afterwards with `databricks bundle destroy`.

## Things that may need fixing on first run

- `development` mode prefixes resource names with your user name, so the schema is not literally `clinical_recon`. The bundle passes the real name to the job.
- Free Edition limits what jobs and compute you can use. If the job type or the `environments` block is refused, run the same code from a notebook: `%pip install <wheel>` then `from clinical_recon import spark_pipeline; spark_pipeline.run("/Volumes/.../cases", catalog=..., schema=...)`.
- The job reads files with ordinary Python file calls for the gate, ledger, QC and log parsing (on the driver), and with Spark for the data rows. Both rely on the volume being mounted at `/Volumes/...`.
- A stale wheel left in `dist/` is picked up by the `./dist/*.whl` glob. Keep one.
- Free Edition compute is shared and quota-limited. The job is small (about 4,000 rows).

## Not covered

No scheduling, no alerting, no Delta change-data feed and no dbt-on-Databricks run. Moving the dbt models to the Databricks adapter is the next step if you want the SQL implementation there too.
