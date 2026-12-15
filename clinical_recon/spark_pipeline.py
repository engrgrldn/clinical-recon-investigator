#!/usr/bin/env python3
"""PySpark implementation of the reconciliation pipeline (third implementation of the rule catalogue).

  load   -> gate (headers only, driver side), then Spark reads the CSV data files as strings
  model  -> identity gates, key diff and fct_reconciliation, written with the DataFrame API
  write  -> Parquet under --out-dir (local) or Delta tables in Unity Catalog (--catalog/--schema)

It follows the same rules as the DuckDB loader and the dbt models: blinding gate before any data row is
read, result values replaced by a SHA-256, log text treated as data. `clinical_recon.parity --backend spark`
compares its output with the Python rule engine.

Runs locally (`local[2]`) and on Databricks. On Databricks serverless there is no SparkContext, so none is used.

Usage:
    python -m clinical_recon.spark_pipeline --cases-dir cases --out-dir warehouse/spark
    python -m clinical_recon.spark_pipeline --cases-dir /Volumes/main/recon/files/cases --catalog main --schema recon
"""
import argparse
import json
import os
import sys
from functools import reduce
from pathlib import Path

from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F

from clinical_recon import settings
from clinical_recon.common import flag_prohibited, parse_log_rows, sha256_file

LOG_SCHEMA = ("case_id string, line_no int, ts string, line_type string, text string, run_id string, "
              "file_name string, file_sha256 string, spec string, mapping_version string, batch_id string, "
              "batch_rows int, line_status string, reject_key string, reject_reason string, "
              "end_loaded int, end_rejected int")
LEDGER_SCHEMA = "case_id string, role string, file_name string, sha256 string, load_status string"
CASE_SCHEMA = "case_id string, blind_status string"
MANIFEST_SCHEMA = "case_id string, study string, run_id string, spec_ref string, mapping_version string"
QC_SCHEMA = ("case_id string, qc_status string, qc_run_id string, qc_spec_ref string, qc_incoming_file string, "
             "qc_incoming int, qc_loaded int, qc_rejected int, qc_difference int")
INC_SCHEMA = "case_id string, record_key string, lbtestcd string, site string, visitnum string, result_hash string"
SNAP_SCHEMA = "case_id string, record_key string, load_run_id string, batch_id string, mapping_version string"
MAP_SCHEMA = "case_id string, role string, src_lbtestcd string, include string"

GATED_COLS = [
    "incoming_rows", "loaded_rows", "reject_lines",
    "cnt01_status", "cnt02_status", "cnt02_expected_loaded", "cnt02_difference",
    "dup01_status", "dup01_duplicate_keys", "dup01_extra_rows", "dup01_conflicting_keys",
    "dup02_status", "dup02_duplicate_keys", "dup02_extra_rows",
    "dup03_status", "dup03_batches_loaded_more_than_once", "dup03_retry_lines", "dup03_warn_lines",
    "key01_status", "key01_missing", "key02_status", "key02_unmatched",
    "rej01_status", "rej01_explained", "rej01_unexplained", "rej01_rejected_but_loaded",
    "rej01_rejected_not_in_incoming",
    "map01_status", "map01_versions_consistent", "map01_changes_vs_previous",
    "map01_codes_excluded", "map01_unexplained_missing_codes_excluded",
    "log01_status", "log01_anomalous_lines", "log02_status",
]


def get_spark(app="clinical-recon"):
    builder = SparkSession.builder.appName(app)
    if not os.environ.get("DATABRICKS_RUNTIME_VERSION"):
        builder = (builder.master("local[2]").config("spark.ui.enabled", "false")
                   .config("spark.ui.showConsoleProgress", "false")
                   .config("spark.sql.shuffle.partitions", "4"))
    return builder.getOrCreate()


# ------------------------------------------------------------------------------------------ load
def _read_csv(spark, path):
    return spark.read.option("header", True).option("inferSchema", False).csv(str(path))


def _result_hash():
    # Same definition as clinical_recon.common.result_hash: SHA-256 of "LBORRES|LBORRESU".
    return F.sha2(F.concat(F.coalesce(F.col("LBORRES"), F.lit("")), F.lit("|"),
                           F.coalesce(F.col("LBORRESU"), F.lit(""))), 256)


def load(spark, cases_dir, spec):
    """Read every case. Returns a dict of DataFrames. Blocked cases contribute no data rows."""
    prohibited = {c.upper() for c in spec["prohibited_columns"]["names"]}
    gate, ledger, manifest, qc, logs = [], [], [], [], []
    inc_dfs, snap_dfs, map_dfs = [], [], []
    for mpath in sorted(Path(cases_dir).glob("*/manifest.json")):
        case_dir = mpath.parent
        man = json.loads(mpath.read_text(encoding="utf-8"))
        cid = man["case_id"]
        paths = {role: case_dir / name for role, name in man["files"].items()}
        blocked = bool(flag_prohibited(paths, prohibited))
        gate.append((cid, "FAIL" if blocked else "PASS"))
        for role, p in paths.items():
            present = p.is_file()
            status = "MISSING" if not present else ("BLOCKED_NOT_READ" if blocked and role in
                                                    ("incoming", "snapshot", "mapping_current",
                                                     "mapping_previous") else "LOADED")
            ledger.append((cid, role, p.name, sha256_file(p) if status == "LOADED" else None, status))
        if blocked:
            continue
        manifest.append((cid, man.get("study"), man.get("run_id"),
                         f"{man.get('spec_id')}/{man.get('spec_version')}", man.get("mapping_version")))
        if paths["qc_result"].is_file():
            q = json.loads(paths["qc_result"].read_text(encoding="utf-8"))
            qc.append((cid, q.get("status"), q.get("run_id"), f"{q.get('spec_id')}/{q.get('spec_version')}",
                       q.get("incoming_file"), q.get("incoming_count"), q.get("loaded_count"),
                       q.get("rejected_count"), q.get("difference")))
        if paths.get("ingestion_log") and paths["ingestion_log"].is_file():
            logs.extend(parse_log_rows(cid, paths["ingestion_log"]))
        if paths["incoming"].is_file():
            d = _read_csv(spark, paths["incoming"])
            inc_dfs.append(d.select(
                F.lit(cid).alias("case_id"),
                F.concat_ws("|", "USUBJID", "VISITNUM", "LBTESTCD", "LBREFID").alias("record_key"),
                F.col("LBTESTCD").alias("lbtestcd"),
                F.split(F.col("USUBJID"), "-").getItem(1).alias("site"),
                F.col("VISITNUM").alias("visitnum"), _result_hash().alias("result_hash")))
        if paths["snapshot"].is_file():
            d = _read_csv(spark, paths["snapshot"])
            snap_dfs.append(d.select(
                F.lit(cid).alias("case_id"),
                F.concat_ws("|", "USUBJID", "VISITNUM", "SRC_LBTESTCD", "LBREFID").alias("record_key"),
                F.col("LOAD_RUN_ID").alias("load_run_id"), F.col("BATCH_ID").alias("batch_id"),
                F.col("MAPPING_VERSION").alias("mapping_version")))
        for role in ("mapping_current", "mapping_previous"):
            if paths.get(role) and paths[role].is_file():
                d = _read_csv(spark, paths[role])
                map_dfs.append(d.select(F.lit(cid).alias("case_id"), F.lit(role).alias("role"),
                                        F.col("SRC_LBTESTCD").alias("src_lbtestcd"),
                                        F.col("INCLUDE").alias("include")))

    def union(dfs, schema):
        return reduce(lambda a, b: a.unionByName(b), dfs) if dfs else spark.createDataFrame([], schema)

    return {
        "gate": spark.createDataFrame(gate, CASE_SCHEMA),
        "ledger": spark.createDataFrame(ledger, LEDGER_SCHEMA),
        "manifest": spark.createDataFrame(manifest, MANIFEST_SCHEMA),
        "qc": spark.createDataFrame(qc, QC_SCHEMA),
        "log": spark.createDataFrame(logs, LOG_SCHEMA),
        "incoming": union(inc_dfs, INC_SCHEMA),
        "snapshot": union(snap_dfs, SNAP_SCHEMA),
        "mapping": union(map_dfs, MAP_SCHEMA),
    }


# ----------------------------------------------------------------------------------------- model
def _any(cond):
    return F.coalesce(F.max(cond.cast("int")) == 1, F.lit(False))


def _neq(a, b):
    """1 when the two columns differ, treating NULL as a value (SQL: IS DISTINCT FROM)."""
    return (~F.col(a).eqNullSafe(F.col(b))).cast("int")


def _neq_lit(a, value):
    """1 when the column differs from a literal value (NULL counts as different)."""
    return (~F.col(a).eqNullSafe(F.lit(value))).cast("int")


def build_gates(raw, spec_ref):
    gate, ledger = raw["gate"], raw["ledger"]
    ctx = gate.join(raw["manifest"], "case_id", "left").join(raw["qc"], "case_id", "left")
    loaded = F.col("load_status") == "LOADED"
    role = F.col("role")
    ev = ledger.groupBy("case_id").agg(
        _any((role == "incoming") & loaded).alias("has_incoming"),
        _any((role == "snapshot") & loaded).alias("has_snapshot"),
        _any((role == "qc_result") & loaded).alias("has_qc"),
        _any((role == "ingestion_log") & loaded).alias("has_log"),
        _any((role == "mapping_current") & loaded).alias("has_mapping_current"),
        _any((role == "mapping_previous") & loaded).alias("has_mapping_previous"),
        F.max(F.when(role == "incoming", F.col("file_name"))).alias("incoming_file"),
        F.max(F.when(role == "incoming", F.col("sha256"))).alias("incoming_sha256"))
    w = Window.partitionBy("case_id").orderBy(F.col("line_no").desc())
    start = (raw["log"].filter(F.col("line_type") == "START").withColumn("rn", F.row_number().over(w))
             .filter(F.col("rn") == 1)
             .select("case_id", F.col("file_name").alias("s_file"), F.col("file_sha256").alias("s_sha"),
                     F.col("run_id").alias("s_run"), F.col("spec").alias("s_spec")))
    snap_mismatch = (raw["snapshot"].select("case_id", "load_run_id").distinct()
                     .join(ctx.select("case_id", "run_id"), "case_id")
                     .filter(~F.col("load_run_id").eqNullSafe(F.col("run_id")))
                     .groupBy("case_id").agg(F.count("*").alias("snap_run_mismatch")))
    j = (ctx.join(ev, "case_id").join(start, "case_id", "left").join(snap_mismatch, "case_id", "left")
         .withColumn("core_missing", ~(F.col("has_incoming") & F.col("has_snapshot") & F.col("has_qc")))
         .withColumn("id02_mismatches", _neq("qc_incoming_file", "incoming_file")
                     + _neq("s_file", "incoming_file") + _neq("s_sha", "incoming_sha256"))
         .withColumn("id03_mismatches",
                     _neq("qc_run_id", "run_id")
                     + F.when(F.col("has_log"), _neq("s_run", "run_id")).otherwise(0)
                     + F.coalesce(F.col("snap_run_mismatch"), F.lit(0))
                     + _neq_lit("qc_spec_ref", spec_ref) + _neq_lit("spec_ref", spec_ref)
                     + F.when(F.col("has_log"), _neq_lit("s_spec", spec_ref)).otherwise(0)))
    blind = F.col("blind_status") == "FAIL"
    j = (j.withColumn("id01_status",
                      F.when(blind, F.lit(None)).when(F.col("core_missing"), "FAIL")
                      .when(~F.col("has_log") | ~F.col("has_mapping_current") | ~F.col("has_mapping_previous"),
                            "INFO").otherwise("PASS"))
         .withColumn("id02_status",
                     F.when(blind | F.col("core_missing"), F.lit(None)).when(~F.col("has_log"), "NOT_RUN")
                     .when(F.col("id02_mismatches") > 0, "FAIL").otherwise("PASS")))
    j = j.withColumn("id03_status",
                     F.when(blind | F.col("core_missing") | (F.col("id02_status") == "FAIL"), F.lit(None))
                     .when(F.col("id03_mismatches") > 0, "FAIL").otherwise("PASS"))
    return j.withColumn(
        "overall_status",
        F.when(blind, "BLOCKED")
        .when(F.col("core_missing") | (F.col("id02_status") == "FAIL") | (F.col("id03_mismatches") > 0),
              "COMPARISON_NOT_ESTABLISHED").otherwise("COMPLETED"))


def build_key_diff(raw, gates):
    ok = gates.filter(F.col("overall_status") == "COMPLETED").select("case_id")
    inc = (raw["incoming"].join(ok, "case_id").groupBy("case_id", "record_key").agg(
        F.first("lbtestcd").alias("lbtestcd"), F.first("site").alias("site"),
        F.first("visitnum").alias("visitnum"), F.count("*").alias("incoming_occurrences"),
        F.countDistinct("result_hash").alias("incoming_distinct_results")))
    snap = (raw["snapshot"].join(ok, "case_id").groupBy("case_id", "record_key")
            .agg(F.count("*").alias("snapshot_occurrences")))
    rej = (raw["log"].filter(F.col("line_type") == "REJECT")
           .select("case_id", F.col("reject_key").alias("record_key")).distinct()
           .withColumn("in_reject_log", F.lit(True)))
    kd = inc.join(snap, ["case_id", "record_key"], "full_outer").join(rej, ["case_id", "record_key"], "left")
    return (kd.withColumn("in_incoming", F.col("incoming_occurrences").isNotNull())
            .withColumn("in_snapshot", F.col("snapshot_occurrences").isNotNull())
            .withColumn("in_reject_log", F.coalesce(F.col("in_reject_log"), F.lit(False)))
            .fillna(0, subset=["incoming_occurrences", "incoming_distinct_results", "snapshot_occurrences"]))


def build_reconciliation(raw, gates, kd):
    log = raw["log"]
    lt = F.col("line_type")

    def cnt(cond):
        return F.sum(cond.cast("int"))

    inc_rows = raw["incoming"].groupBy("case_id").agg(F.count("*").alias("incoming_rows"))
    snap_rows = raw["snapshot"].groupBy("case_id").agg(F.count("*").alias("loaded_rows"))
    la = log.groupBy("case_id").agg(
        cnt(lt == "REJECT").alias("reject_lines"), cnt(lt == "UNRECOGNISED").alias("anomalous_lines"),
        cnt(lt == "RETRY").alias("retry_lines"), cnt(lt == "WARN").alias("warn_lines"),
        F.sum(F.when((lt == "BATCH") & (F.col("line_status") == "LOADED"), F.col("batch_rows")).otherwise(0))
        .alias("batch_rows_sum"),
        F.max("end_loaded").alias("end_loaded"), F.max("end_rejected").alias("end_rejected"),
        F.max(F.when(lt == "END", F.col("line_status"))).alias("end_status"))
    dup3 = (log.filter((lt == "BATCH") & (F.col("line_status") == "LOADED")).groupBy("case_id", "batch_id")
            .count().filter(F.col("count") > 1).groupBy("case_id").agg(F.count("*").alias("dup3_n")))
    inc_occ, snap_occ = F.col("incoming_occurrences"), F.col("snapshot_occurrences")
    in_inc, in_snap, in_rej = F.col("in_incoming"), F.col("in_snapshot"), F.col("in_reject_log")
    k = kd.groupBy("case_id").agg(
        cnt(inc_occ > 1).alias("dup1_keys"),
        F.sum(F.when(inc_occ > 1, inc_occ - 1).otherwise(0)).alias("dup1_extra"),
        cnt((inc_occ > 1) & (F.col("incoming_distinct_results") > 1)).alias("dup1_conflicting"),
        cnt(snap_occ > 1).alias("dup2_keys"),
        F.sum(F.when(snap_occ > 1, snap_occ - 1).otherwise(0)).alias("dup2_extra"),
        cnt(in_inc & ~in_snap).alias("missing"), cnt(in_snap & ~in_inc).alias("unmatched"),
        cnt(in_inc & ~in_snap & in_rej).alias("explained"),
        cnt(in_inc & ~in_snap & ~in_rej).alias("unexplained"))
    rc = (log.filter(lt == "REJECT")
          .join(kd.select("case_id", F.col("record_key").alias("reject_key"), "in_incoming", "in_snapshot"),
                ["case_id", "reject_key"], "left")
          .groupBy("case_id").agg(
              cnt(F.coalesce(F.col("in_snapshot"), F.lit(False))).alias("rejected_but_loaded"),
              cnt(~F.coalesce(F.col("in_incoming"), F.lit(False))).alias("rejected_not_in_incoming")))
    mp = raw["mapping"]
    cur = mp.filter(F.col("role") == "mapping_current").select("case_id", "src_lbtestcd", "include")
    prev = (mp.filter(F.col("role") == "mapping_previous")
            .select("case_id", "src_lbtestcd", F.col("include").alias("p_include")))
    mc = (cur.join(prev, ["case_id", "src_lbtestcd"], "full_outer").groupBy("case_id")
          .agg(cnt(~F.col("include").eqNullSafe(F.col("p_include"))).alias("map_changes")))
    me = cur.groupBy("case_id").agg(cnt(F.col("include") == "N").alias("excluded"))
    uc = (kd.filter(in_inc & ~in_snap & ~in_rej)
          .join(cur.select("case_id", F.col("src_lbtestcd").alias("lbtestcd"), "include"), ["case_id", "lbtestcd"], "left")
          .groupBy("case_id").agg(F.countDistinct(F.when(F.col("include") == "N", F.col("lbtestcd"))).alias("unexpl_excl")))
    vers = (gates.select("case_id", F.col("mapping_version").alias("v"))
            .unionByName(raw["snapshot"].select("case_id", F.col("mapping_version").alias("v")))
            .unionByName(log.filter(lt == "START").select("case_id", F.col("mapping_version").alias("v")))
            .groupBy("case_id").agg(F.countDistinct("v").alias("n_versions")))

    m = (gates.join(inc_rows, "case_id", "left").join(snap_rows, "case_id", "left").join(la, "case_id", "left")
         .join(dup3, "case_id", "left").join(k, "case_id", "left").join(rc, "case_id", "left")
         .join(mc, "case_id", "left").join(me, "case_id", "left").join(uc, "case_id", "left")
         .join(vers, "case_id", "left"))
    z = lambda c: F.coalesce(F.col(c), F.lit(0))  # noqa: E731
    has_log, has_cur, has_prev = F.col("has_log"), F.col("has_mapping_current"), F.col("has_mapping_previous")
    incoming_rows, loaded_rows, rejects = z("incoming_rows"), z("loaded_rows"), z("reject_lines")
    m = (m
         .withColumn("incoming_rows", incoming_rows).withColumn("loaded_rows", loaded_rows)
         .withColumn("reject_lines", F.when(has_log, rejects))
         .withColumn("cnt01_status", F.when((F.col("qc_incoming") == F.col("incoming_rows"))
                                            & (F.col("qc_loaded") == F.col("loaded_rows"))
                                            & (~has_log | (F.col("qc_rejected") == rejects)), "PASS").otherwise("FAIL"))
         .withColumn("cnt02_status", F.when(~has_log, "NOT_RUN")
                     .when(loaded_rows - (incoming_rows - rejects) == 0, "PASS").otherwise("FAIL"))
         .withColumn("cnt02_expected_loaded", F.when(has_log, incoming_rows - rejects))
         .withColumn("cnt02_difference", F.when(has_log, loaded_rows - (incoming_rows - rejects)))
         .withColumn("dup01_status", F.when(F.col("dup1_keys") > 0, "FAIL").otherwise("PASS"))
         .withColumn("dup01_duplicate_keys", F.col("dup1_keys")).withColumn("dup01_extra_rows", F.col("dup1_extra"))
         .withColumn("dup01_conflicting_keys", F.col("dup1_conflicting"))
         .withColumn("dup02_status", F.when(F.col("dup2_keys") > 0, "FAIL").otherwise("PASS"))
         .withColumn("dup02_duplicate_keys", F.col("dup2_keys")).withColumn("dup02_extra_rows", F.col("dup2_extra"))
         .withColumn("dup03_status", F.when(~has_log, "NOT_RUN").when(z("dup3_n") > 0, "FAIL").otherwise("PASS"))
         .withColumn("dup03_batches_loaded_more_than_once", F.when(has_log, z("dup3_n")))
         .withColumn("dup03_retry_lines", F.when(has_log, z("retry_lines")))
         .withColumn("dup03_warn_lines", F.when(has_log, z("warn_lines")))
         .withColumn("key01_status", F.when(F.col("missing") > 0, "FAIL").otherwise("PASS"))
         .withColumn("key01_missing", F.col("missing"))
         .withColumn("key02_status", F.when(F.col("unmatched") > 0, "FAIL").otherwise("PASS"))
         .withColumn("key02_unmatched", F.col("unmatched"))
         .withColumn("rej01_status", F.when(~has_log, "NOT_RUN")
                     .when((F.col("unexplained") > 0) | (z("rejected_but_loaded") > 0)
                           | (z("rejected_not_in_incoming") > 0), "FAIL").otherwise("PASS"))
         .withColumn("rej01_explained", F.when(has_log, F.col("explained")))
         .withColumn("rej01_unexplained", F.when(has_log, F.col("unexplained")))
         .withColumn("rej01_rejected_but_loaded", F.when(has_log, z("rejected_but_loaded")))
         .withColumn("rej01_rejected_not_in_incoming", F.when(has_log, z("rejected_not_in_incoming")))
         .withColumn("map01_status", F.when(~has_cur, "NOT_RUN").when(F.col("n_versions") == 1, "PASS").otherwise("FAIL"))
         .withColumn("map01_versions_consistent", F.when(has_cur, F.col("n_versions") == 1))
         .withColumn("map01_changes_vs_previous", F.when(has_cur, F.when(has_prev, z("map_changes")).otherwise(0)))
         .withColumn("map01_codes_excluded", F.when(has_cur, z("excluded")))
         .withColumn("map01_unexplained_missing_codes_excluded", F.when(has_cur & has_log, z("unexpl_excl")))
         .withColumn("log01_status", F.when(~has_log, "NOT_RUN").when(F.col("anomalous_lines") > 0, "FAIL").otherwise("PASS"))
         .withColumn("log01_anomalous_lines", F.when(has_log, F.col("anomalous_lines")))
         .withColumn("log02_status", F.when(~has_log, "NOT_RUN").when(
             F.coalesce((F.col("batch_rows_sum") == F.col("end_loaded")) & (F.col("end_loaded") == loaded_rows)
                        & (F.col("end_rejected") == F.col("reject_lines")) & (F.col("end_status") == "COMPLETED"),
                        F.lit(False)), "PASS").otherwise("FAIL")))
    for c in GATED_COLS:
        m = m.withColumn(c, F.when(F.col("overall_status") == "COMPLETED", F.col(c)))
    return m.select("case_id", "study", "run_id", "spec_ref", F.col("blind_status"), "id01_status", "id02_status",
                    "id03_status", "overall_status", "qc_status", "qc_incoming", "qc_loaded", "qc_rejected",
                    "qc_difference", *GATED_COLS)


def build(spark, cases_dir, spec_path=None):
    spec = json.loads(Path(spec_path or settings.spec_path()).read_text(encoding="utf-8"))
    raw = load(spark, cases_dir, spec)
    gates = build_gates(raw, f"{spec['spec_id']}/{spec['version']}")
    kd = build_key_diff(raw, gates)
    fct = build_reconciliation(raw, gates, kd)
    return raw, kd, fct


def reconciliation_rows(cases_dir, spec_path=None):
    """Run the model and return fct_reconciliation as {case_id: row dict}. Used by parity."""
    spark = get_spark()
    _, _, fct = build(spark, cases_dir, spec_path)
    return {r["case_id"]: r.asDict() for r in fct.collect()}


# ----------------------------------------------------------------------------------------- write
def write_table(df, name, out_dir=None, catalog=None, schema=None):
    if catalog and schema:
        df.write.mode("overwrite").format("delta").saveAsTable(f"{catalog}.{schema}.{name}")
    else:
        df.write.mode("overwrite").parquet(str(Path(out_dir) / name))


def run(cases_dir, out_dir="warehouse/spark", catalog=None, schema=None, spec_path=None):
    spark = get_spark()
    raw, kd, fct = build(spark, cases_dir, spec_path)
    for name in ("gate", "ledger", "incoming", "snapshot", "log"):
        write_table(raw[name], f"raw_{name}", out_dir, catalog, schema)
    write_table(kd, "fct_key_diff", out_dir, catalog, schema)
    write_table(fct, "fct_reconciliation", out_dir, catalog, schema)
    return fct


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases-dir", default="cases")
    ap.add_argument("--out-dir", default="warehouse/spark", help="Parquet output folder (local runs)")
    ap.add_argument("--catalog", help="Unity Catalog name: write Delta tables instead of Parquet")
    ap.add_argument("--schema", help="Unity Catalog schema")
    ap.add_argument("--spec", default=None)
    a = ap.parse_args(argv)
    fct = run(a.cases_dir, a.out_dir, a.catalog, a.schema, a.spec)
    for r in fct.select("case_id", "overall_status", "cnt02_difference", "key01_missing").collect():
        print(f"{r['case_id']:28s} {r['overall_status']:28s} diff={r['cnt02_difference']} missing={r['key01_missing']}")
    where = f"{a.catalog}.{a.schema}" if a.catalog else a.out_dir
    print(f"fct_reconciliation written to {where}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
