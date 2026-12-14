## Reconciliation investigation: S8-rejected-but-loaded
Study SYN-001 · Flow: Central-lab LB transfer -> staging LB table · Run LB-20261116-01 (2026-11-16) · Spec RECON-SPEC-SYN001-LB v1.0 · Tool Invoke-ReconCheck v1.1.0 @ 2026-11-25T07:40:04Z
Overall check status: COMPLETED

### Exception
QC check REC-CNT-001 reported FAIL for run LB-20261116-01 under spec RECON-SPEC-SYN001-LB/1.0. QC reported 250 incoming, 3 rejected, 247 expected loaded and 250 loaded, a difference of +3 (more rows loaded than expected). QC generated this at 2026-11-16T03:00:00Z.

### Evidence
| Check | Status | Traceable result |
|---|---|---|
| BLIND-01 | PASS | No prohibited columns in the incoming, snapshot or mapping headers. |
| ID-01 | PASS | All required evidence is present. |
| ID-02 | PASS | The incoming file name and SHA-256 match QC and the log START line. |
| ID-03 | PASS | Run ID LB-20261116-01 and spec RECON-SPEC-SYN001-LB/1.0 agree across the manifest, QC, log and snapshot. |
| CNT-01 | PASS | QC counts reproduce: incoming 250, loaded 250, rejected 3 (from the log). |
| CNT-02 | FAIL | Expected 250 - 3 = 247. Loaded 250. Difference 3. |
| DUP-01 | PASS | 0 duplicate keys in the incoming file. |
| DUP-02 | PASS | 0 duplicate keys in the snapshot. |
| DUP-03 | PASS | No batch was LOADED more than once. No RETRY or WARN lines. |
| KEY-01 | PASS | 0 of 250 distinct incoming keys are missing from the snapshot. |
| KEY-02 | PASS | 0 snapshot keys have no incoming match (250 distinct loaded keys). |
| REJ-01 | FAIL | 0 missing keys. 3 REJECT lines (reason RANGE_CHECK_FAILED x3). All 3 rejected keys are still in the snapshot (rejected_but_loaded). 0 rejected keys are absent from the incoming file. |
| PRO-01 | NOT_RUN | No unexplained missing keys. |
| MAP-01 | PASS | Mapping is v3.0 in the log, the snapshot and the current file. 0 changes against v2.9. 0 codes are excluded. |
| LOG-01 | PASS | 0 lines outside the log grammar. |
| LOG-02 | PASS | Batch rows loaded 250, END LOADED 250, snapshot rows 250. END REJECTED 3, REJECT lines 3. END status COMPLETED. |

Evidence files:
- spec: recon_spec_SYN001_LB_v1.0.json, 764300ed0aeb
- incoming: LB_SYN001_20261116.csv, 7bbbeb6895a8
- snapshot: lb_loaded_LB-20261116-01.csv, 91e3bdeb3b5a
- qc_result: qc_result.json, 0e2bbaa55134
- ingestion_log: ingest_LB-20261116-01.log, 30971d875c8e
- mapping_current: lb_mapping_v3.0.csv, 970730fce4d0
- mapping_previous: lb_mapping_v2.9.csv, 535442177067

No evidence files are missing.

Audit copy: .\cases\S8-rejected-but-loaded\investigation\recon_check_20261125T074004Z.json
Findings record: .\cases\S8-rejected-but-loaded\investigation\findings_20261125T074004Z.json

### Finding
1. [Demonstrated] The QC counts are reproducible: incoming 250, loaded 250, rejected 3 (CNT-01). The identity gates passed, so the comparison is valid (ID-02, ID-03).
2. [Demonstrated] The load is 3 rows above the count rule. Expected is 250 - 3 = 247, loaded is 250, and the difference is +3 (CNT-02).
3. [Demonstrated] The variance is the 3 rows that the log marks as rejected but that are present in the snapshot. Arithmetic: 250 incoming - 0 missing = 250 loaded. The 3 rejects were not removed, so 250 - 3 = 247 expected against 250 actual leaves a difference of 3 (KEY-01, REJ-01, CNT-02). The three keys are:
   - SYN001-101-001|3|AST|ACC80003
   - SYN001-101-002|3|GLUCF|ACC80007
   - SYN001-101-003|1|AST|ACC80009
4. [Demonstrated] The variance is not a missing-record problem, a duplicate or a double load. 0 incoming keys are missing (KEY-01). 0 loaded keys are extra (KEY-02). There are no duplicates in the source or target (DUP-01, DUP-02). No batch was loaded twice and there are no RETRY lines (DUP-03).
5. [Demonstrated] There is no mapping change between v2.9 and v3.0, and the version is consistent across the log and snapshot (MAP-01). The log is internally consistent: END REJECTED 3 equals the 3 REJECT lines, and END LOADED 250 equals the snapshot rows (LOG-02). The log says 3 records were rejected (RANGE_CHECK_FAILED) while the target still holds them.

### Uncertainty
- [Hypothesis] The loader may log a REJECT but still write the row, for example if the reject step runs after the insert or the reject action only flags the row. No check proves this.
- [Hypothesis] The rejected rows may have been loaded by a different path, such as a manual or override load. No check proves this.
- [Missing evidence] Loader configuration or code, and lineage showing how REJECT lines relate to inserts.
- [Missing evidence] The spec rule on whether RANGE_CHECK_FAILED rows must be excluded from the staging table.
- [Missing evidence] Any ticket or approval for loading the rejected rows.
- [Missing evidence] The identity of the issue owner. The manifest says "TO BE CONFIRMED (pilot prerequisite)".
- PRO-01 is NOT_RUN because there are no unexplained missing keys. This is not a gap in the evidence.
- LOG-01 found no anomalous text, so there is nothing to quote or act on.

### Next step
1. Loader or ingestion owner: explain why the 3 keys logged as REJECT (RANGE_CHECK_FAILED) are in the loaded snapshot. Artefacts: loader configuration or code, and the run LB-20261116-01 execution record.
2. Data manager or spec owner: confirm whether rejected rows must be absent from staging LB. Artefact: the approved spec rule on reject handling. The decision to accept, correct or close the exception rests with the authorised owner.
3. Pilot lead: name the issue owner for this case.

_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._
