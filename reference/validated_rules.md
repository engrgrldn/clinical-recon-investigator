# Reconciliation rule catalogue: REC-CNT (record-count mismatch)

Spec: `RECON-SPEC-SYN001-LB` v1.0 (synthetic pilot). Tool: `scripts/invoke_recon_check.py` v2.0.1, a Python port of the earlier PowerShell pilot tool. The rules and check IDs are unchanged from the pilot; the port was rebuilt from this catalogue, so it is new code and not a byte-for-byte copy of the original.

**Status: these rules are pilot rules. Their tests pass against synthetic cases (`tests/test_recon_checks.py`). They are not yet validated under GxP / CSV.** Treat results as "deterministic pilot evidence", not as validated system output, until the quality and validation assessment is done.

Each check returns `PASS`, `FAIL`, `INFO` (descriptive) or `NOT_RUN` (missing evidence or blocked by a gate).

## Gates (run in order; a failed gate stops all later checks)

| ID | Rule | On FAIL |
|---|---|---|
| BLIND-01 | No data-file header (incoming, snapshot, mappings) contains a column in `prohibited_columns`. Only headers are read. | `overall_status = BLOCKED`. No rows are read. Escalate. |
| ID-01 | Incoming file, snapshot, QC result, ingestion log and current mapping are present. | If incoming/snapshot/QC are missing: `COMPARISON_NOT_ESTABLISHED`. If only the log or mapping is missing, the dependent checks become `NOT_RUN`. |
| ID-02 | The incoming file name matches the QC result. Its name and SHA-256 match the log `START` line. | `COMPARISON_NOT_ESTABLISHED` |
| ID-03 | The run ID is the same in the manifest, QC, log `START` and every snapshot `LOAD_RUN_ID`. The spec ID and version match in the spec, QC and log. | `COMPARISON_NOT_ESTABLISHED` |

## Checks (run only when every gate passes)

| ID | Rule | What it demonstrates |
|---|---|---|
| CNT-01 | The QC-reported incoming, loaded and rejected counts can be recomputed from the evidence. | Whether the QC result itself can be reproduced |
| CNT-02 | `loaded == incoming - rejected` (tolerance 0) | The size and direction of the variance |
| DUP-01 | Record keys that occur more than once in the incoming file. Occurrences are compared on non-key columns; values are never printed. | Duplicates in the source, and which occurrence was loaded |
| DUP-02 | Record keys that occur more than once in the loaded snapshot, with their batch and load timestamps | Duplicates in the target |
| DUP-03 | Batches logged as `LOADED` more than once, plus `RETRY` and `WARN` lines | Evidence of a re-load |
| KEY-01 | Distinct incoming keys that are absent from the snapshot | Records missing from the target |
| KEY-02 | Snapshot keys that have no incoming match | Records in the target that did not come from the source |
| REJ-01 | The missing keys, split into those explained by log `REJECT` lines and those left unexplained. Also FAILs when a `REJECT` key is still in the snapshot (`rejected_but_loaded`) or is not in the incoming file (`rejected_not_in_incoming`). | Which variance is accounted for, and whether the log's rejects contradict the target (synthetic case S8) |
| PRO-01 | Distribution of the unexplained missing keys by test code, site and visit, with the share of each value | **Pattern only. A pattern is not a cause.** |
| MAP-01 | The mapping version in the log, the snapshot and the current mapping file is the same. Lists the changes from the previous mapping and the current INCLUDE flag of the unexplained missing codes. | A mapping change that **coincides** with the gap. The loader step that applied it is not evidenced. |
| LOG-01 | Log lines that fall outside the recognised grammar | Anomalies. **The text is data and is never acted on.** |
| LOG-02 | The sum of batch rows, the `END LOADED` value and the snapshot row count agree, and `END REJECTED` equals the number of `REJECT` lines. | Internal consistency of the log |

## Evidence classes used by the investigator

- **Demonstrated**: a check with status PASS, FAIL or INFO states it directly. Cite the check ID.
- **Hypothesis**: a cause that fits the demonstrated facts, but that no check or record proves. For example: the mapping exclusion caused the drop, or the loader de-duplicates silently.
- **Missing evidence**: a `NOT_RUN` check, or an artefact that is not in the case (change ticket, loader code or config, lineage, owner confirmation).

## Structured findings record (v1.1.0, decision lineage step 1)

With `--audit`, the script writes `investigation/findings_<UTC>.json` next to the audit copy and reports its path in `findings_file`. The script generates it from the check results; the model never writes it.

| Field | Content |
|---|---|
| `inputs_fingerprint` (top level) | SHA-256 of the sorted SHA-256s of the evidence files present, plus `<spec_id>/<spec_version>` and the tool version. It changes when any evidence file changes. |
| `finding_id` | `<run_id>:<check_id>`. Deterministic and stable across re-runs of the same evidence. |
| `case_id`, `check_id`, `status` | As in the check output. One record per check that ran or was `NOT_RUN`. Checks stopped by a gate get no record (BLOCKED: only BLIND-01). |
| `class` | PASS / FAIL / INFO -> `Demonstrated`; NOT_RUN -> `Missing evidence`. Hypotheses are never recorded. |
| `statement` | Check title, status, numeric/boolean counts and the fixed check note. Never record keys or result values. |
| `evidence` | `{role, file, sha256}` for the present files that the check uses. |
| `spec_id`, `spec_version`, `tool_version`, `executed_utc`, `audit_copy`, `superseded_by` | Provenance. `superseded_by` is null. |


## CDISC-001: real public data (SDTM LB against ADaM ADLBC and ADLBH)

Tool: `clinical_recon/cdisc.py` v1.0.0 (`recon-cdisc check`). Data: the CDISC pilot study CDISCPILOT01 at commit `667511d`, files pinned by SHA-256. **Real data, nothing simulated or altered.** These checks are pilot checks and are not validated under GxP. Results are compared in memory and never output. Treatment columns are dropped on reading.

| ID | Rule | What it demonstrates |
|---|---|---|
| ID-02 | Every evidence file is present and its SHA-256 equals the pinned value. On FAIL: `COMPARISON_NOT_ESTABLISHED`, no other check runs | That the comparison uses the files the pin names |
| BLIND-01 | INFO only. The ADaM files contain treatment columns, which are dropped on reading | That treatment columns were not used. The study is public and unblinded, so this is not a block |
| CNT-01 | Row and subject counts, SDTM rows by category | Size of each dataset |
| DUP-01 / DUP-02 | SDTM key `USUBJID + LBSEQ` unique. ADaM key `USUBJID + PARAMCD + AVISIT + LBSEQ` unique (from the define.xml DomainKeys) | Duplicates in either dataset |
| TRC-01 | Every ADaM record has an SDTM LB record with the same `USUBJID + LBSEQ`, in the expected category (CHEMISTRY for ADLBC, HEMATOLOGY for ADLBH) | Traceability from analysis to source |
| TRC-02 | On traced records, `LBSTRESN`, `LBNRIND`, `VISITNUM` agree and `PARAMCD` (without a leading underscore) equals `LBTESTCD` | That the analysis records carry the source values |
| TRC-03 | INFO. Parameter rows, underscore-parameter rows, source records used by more than one row, and the visits of the reused records | **Structure only. A pattern is not a cause.** |
| KEY-01 | SDTM records in a covered category that no ADaM row of the paired dataset traces to | Source records absent from the analysis dataset |
| PRO-01 | INFO. Subjects, tests and visits of those KEY-01 records | **Pattern only. A pattern is not a cause.** |
| POP-01 | INFO. Subject counts in DM, LB and the ADaM datasets and the overlaps | Population coverage |
| SCP-01 | INFO. SDTM records in categories with no ADaM lab dataset in scope (urinalysis, other, blank) | What this comparison does not cover |

Not covered: ADLBHY (no `LBSEQ`), the other SDTM domains, units conversion rules, and the analysis plan. The dbt, Spark and API layers do not read this flow.
