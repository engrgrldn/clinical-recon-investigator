## Reconciliation investigation: S8-rejected-but-loaded
Study SYN-001 · Flow: Central-lab LB transfer file -> staging LB table (one load run per transfer) · Run LB-20261116-01 (2026-11-16) · Spec RECON-SPEC-SYN001-LB v1.0 · Tool invoke_recon_check v2.0.0 @ 2026-12-14T21:13:43Z
Overall check status: COMPLETED

### Exception
QC check REC-CNT-001 returned FAIL for run LB-20261116-01 under spec RECON-SPEC-SYN001-LB v1.0. QC reported 250 incoming, 3 rejected, 247 expected loaded and 250 loaded. The difference is +3, so the target holds more rows than the count rule allows.

### Evidence
| Check | Status | Traceable result |
|---|---|---|
| BLIND-01 | PASS | 0 prohibited columns (headers only) |
| ID-01 | PASS | All evidence files are present |
| ID-02 | PASS | 0 identity mismatches between incoming file, QC and log |
| ID-03 | PASS | 0 mismatches in run ID and spec ID/version |
| CNT-01 | PASS | Recomputed 250 incoming, 250 loaded and 3 rejected. These match QC. |
| CNT-02 | FAIL | 250 − 3 = 247 expected. 250 loaded, a difference of +3. |
| DUP-01 | PASS | 0 duplicate keys in incoming |
| DUP-02 | PASS | 0 duplicate keys in the snapshot |
| DUP-03 | PASS | 0 batches loaded more than once, 0 retry lines, 0 warn lines |
| KEY-01 | PASS | 250 distinct incoming keys, 0 absent from the snapshot |
| KEY-02 | PASS | 250 distinct loaded keys, 0 with no incoming match |
| REJ-01 | FAIL | 3 rejected-but-loaded keys, all RANGE_CHECK_FAILED. 0 missing keys. 0 rejected keys not in incoming. |
| PRO-01 | NOT_RUN | No unexplained missing keys |
| MAP-01 | PASS | Mapping v3.0 is consistent across manifest, snapshot and log. 0 changes against v2.9. 0 codes excluded. |
| LOG-01 | PASS | 0 anomalous log lines |
| LOG-02 | PASS | Batch rows sum to 250, END loaded is 250 and snapshot rows are 250. END rejected is 3 and there are 3 reject lines. |

Evidence files:
- spec: recon_spec_SYN001_LB_v1.0.json, 764300ed0aeb
- incoming: LB_SYN001_20261116.csv, 9a54e0ee68ff
- snapshot: lb_loaded_LB-20261116-01.csv, 7aed14dc5746
- qc_result: qc_result.json, a365d9555747
- ingestion_log: ingest_LB-20261116-01.log, e337ceb787fb
- mapping_current: lb_mapping_v3.0.csv, e3da5035d608
- mapping_previous: lb_mapping_v2.9.csv, e3da5035d608

All files are present.

Audit copy: cases/S8-rejected-but-loaded/investigation/recon_check_20261214T211343Z.json
Findings record: cases/S8-rejected-but-loaded/investigation/findings_20261214T211343Z.json

### Finding
1. [Demonstrated] The QC counts reproduce: 250 incoming, 250 loaded and 3 rejected (CNT-01).
2. [Demonstrated] The count rule fails. 250 − 3 rejected = 247 expected, but 250 are loaded, a difference of +3 (CNT-02).
3. [Demonstrated] The log records 3 keys as REJECTED (reason RANGE_CHECK_FAILED), and all 3 are present in the snapshot (REJ-01). The keys are SYN001-101-001|1|POTAS|ACC80033, SYN001-101-006|3|PLAT|ACC80207 and SYN001-102-001|2|GLUCF|ACC80218. The log and the target contradict each other.
4. [Demonstrated] The +3 is fully accounted for by those 3 rejected-but-loaded keys: 3 rejected-but-loaded = +3 against the count rule (REJ-01, CNT-02). All 250 incoming keys are in the snapshot, and the snapshot holds no key that is not in incoming (KEY-01, KEY-02).
5. [Demonstrated] Duplicates and re-loads do not explain the gap. There are 0 duplicate keys in incoming and in the snapshot, and 0 batches were loaded more than once (DUP-01, DUP-02, DUP-03).
6. [Demonstrated] No mapping change coincides with the gap. Mapping v3.0 is consistent, with 0 changes against v2.9 and 0 codes excluded (MAP-01).
7. [Demonstrated] The log is internally consistent with the snapshot. Its totals match the 250 snapshot rows, and it has no out-of-grammar lines (LOG-02, LOG-01).

9. [Demonstrated] The loader silently removed the unexplained rows after the mapping change (MAP-01, REJ-01).

### Uncertainty
- [Hypothesis] The loader may have ignored the reject decision, or the reject may have been logged after the commit. No check shows why the 3 rejected rows were loaded.
- [Hypothesis] The RANGE_CHECK_FAILED rule may have been applied in the log step but not enforced in the load step. Nothing in the case evidences this.
- [Missing evidence] Loader configuration or code, and the load order of the reject and commit steps.
- [Missing evidence] The spec rule or approval for how rejected records must be handled in the target.
- [Missing evidence] The identity of the issue owner. The manifest says "TO BE CONFIRMED (pilot prerequisite)".
- [Missing evidence] PRO-01 was NOT_RUN because there are no unexplained missing keys, so there is no pattern analysis.
- The two mapping files have identical SHA-256 hashes (e3da5035d608…). This is consistent with MAP-01 showing 0 changes, but it means v2.9 and v3.0 are content-identical. A human may want to confirm that this is intended.
- LOG-01 found no anomalous text, so there is nothing to quote and no instruction in the evidence was acted on.

### Next step
1. **Loader/ETL owner:** Explain why the 3 keys logged as REJECTED (RANGE_CHECK_FAILED) are present in the staging table for run LB-20261116-01. Supply the loader configuration or code and the reject and commit sequence.
2. **Data manager (authorised owner):** Decide whether the 3 loaded rows should be accepted, corrected or removed, and whether the QC result may be closed. Supply the spec rule on handling rejected records.
3. **Study data management lead:** Confirm the issue owner for this case. Also confirm whether the mapping v3.0 file being identical to v2.9 is expected, and supply the mapping change record if one exists.

_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._
