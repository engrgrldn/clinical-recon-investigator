# Reconciliation rule catalogue: REC-CNT (record-count mismatch)

Spec: `RECON-SPEC-SYN001-LB` v1.0 (synthetic pilot). Tool: `scripts/Invoke-ReconCheck.ps1` v1.1.0. In 1.0.1 the script added the `qc_result` summary to its output. In 1.0.2 it added the `-Audit` switch and the `audit_copy` field. In 1.1.0 `-Audit` also writes the structured findings record (`findings_file`, see below). The rules themselves have not changed since 1.0.0.

**Status: these rules are pilot rules. Their tests pass against synthetic cases (`scripts/Test-ReconChecks.ps1`). They are not yet validated under GxP / CSV.** Treat results as "deterministic pilot evidence", not as validated system output, until the quality and validation assessment is done.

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

With `-Audit`, the script writes `investigation\findings_<UTC>.json` next to the audit copy and reports its path in `findings_file`. The script generates it from the check results; the model never writes it.

| Field | Content |
|---|---|
| `inputs_fingerprint` (top level) | SHA-256 of the sorted SHA-256s of the evidence files present, plus `<spec_id>/<spec_version>` and the tool version. It changes when any evidence file changes. |
| `finding_id` | `<run_id>:<check_id>`. Deterministic and stable across re-runs of the same evidence. |
| `case_id`, `check_id`, `status` | As in the check output. One record per check that ran or was `NOT_RUN`. Checks stopped by a gate get no record (BLOCKED: only BLIND-01). |
| `class` | PASS / FAIL / INFO -> `Demonstrated`; NOT_RUN -> `Missing evidence`. Hypotheses are never recorded. |
| `statement` | Check title, status, numeric/boolean counts and the fixed check note. Never record keys or result values. |
| `evidence` | `{role, file, sha256}` for the present files that the check uses. |
| `spec_id`, `spec_version`, `tool_version`, `executed_utc`, `audit_copy`, `superseded_by` | Provenance. `superseded_by` is null. |
