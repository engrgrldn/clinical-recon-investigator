## Reconciliation investigation: S3-missing-log
Study SYN-001 · Flow: Central-lab LB transfer file -> staging LB table (one load run per transfer) · Run LB-20261112-01 (2026-11-12) · Spec RECON-SPEC-SYN001-LB v1.0 · Tool invoke_recon_check v2.0.0 @ 2026-12-14T21:12:42Z
Overall check status: COMPLETED

### Exception
QC check REC-CNT-001 returned FAIL for run LB-20261112-01 (spec RECON-SPEC-SYN001-LB v1.0). QC reported 200 incoming, 0 rejected, 200 expected loaded and 196 loaded. The difference was -4.

### Evidence
| Check | Status | Traceable result |
|---|---|---|
| BLIND-01 | PASS | 0 prohibited columns in the headers. |
| ID-01 | INFO | The ingestion log is missing. 0 core files are missing. |
| ID-02 | NOT_RUN | The ingestion log is missing. |
| ID-03 | PASS | 0 mismatches in run ID and spec ID/version. |
| CNT-01 | PASS | Incoming 200 and loaded 196 match QC. Rejected = 0 could not be verified (`rejected_verified: false`). |
| CNT-02 | NOT_RUN | The rejected count needs the log. |
| DUP-01 | PASS | 0 duplicate keys in the incoming file. |
| DUP-02 | PASS | 0 duplicate keys in the snapshot. |
| DUP-03 | NOT_RUN | The ingestion log is missing. |
| KEY-01 | FAIL | 4 of 200 distinct incoming keys are absent from the snapshot. |
| KEY-02 | PASS | 0 of 196 snapshot keys lack an incoming match. |
| REJ-01 | NOT_RUN | The ingestion log is missing. |
| PRO-01 | NOT_RUN | The ingestion log is missing. |
| MAP-01 | PASS | Versions are consistent (manifest and snapshot are v3.0). 0 changes against v2.9 and 0 codes excluded. The log version is null. |
| LOG-01 | NOT_RUN | The ingestion log is missing. |
| LOG-02 | NOT_RUN | The ingestion log is missing. |

Evidence files:
- spec: recon_spec_SYN001_LB_v1.0.json, 764300ed0aeb
- incoming: LB_SYN001_20261112.csv, b7d5971a4160
- snapshot: lb_loaded_LB-20261112-01.csv, bb5ac7f26bfb
- qc_result: qc_result.json, 61b8c9b5ad74
- ingestion_log: ingest_LB-20261112-01.log, **MISSING**
- mapping_current: lb_mapping_v3.0.csv, e3da5035d608
- mapping_previous: lb_mapping_v2.9.csv, e3da5035d608

Audit copy: cases/S3-missing-log/investigation/recon_check_20261214T211242Z.json
Findings record: cases/S3-missing-log/investigation/findings_20261214T211242Z.json

### Finding
1. The QC counts for incoming (200) and loaded (196) are reproduced from the evidence. The rejected count of 0 is not verified. (CNT-01)
2. 4 distinct incoming keys are absent from the snapshot, out of 200 distinct incoming keys. The first five are listed below, and there are only four. (KEY-01)
   - SYN001-101-001|1|PLAT|ACC30025
   - SYN001-101-005|3|AST|ACC30155
   - SYN001-101-005|4|WBC|ACC30168
   - SYN001-101-006|1|GLUCF|ACC30181
3. The snapshot holds no keys that are absent from the incoming file. The gap is therefore one-directional, with records missing from the target and none added. (KEY-02)
4. Neither file has duplicate keys. Duplicate rows do not explain or offset the gap. (DUP-01, DUP-02)
5. Arithmetic: 200 incoming - 196 loaded = 4 missing, which matches the 4 keys in KEY-01 and the QC difference of -4. If the QC-reported rejected count of 0 is taken at face value, all 4 are unexplained. (CNT-01, KEY-01) A count rule of loaded = incoming - rejected could not be tested. (CNT-02 is NOT_RUN, so this is not a Demonstrated count-rule result.)
6. Mapping v3.0 and v2.9 show 0 changes and 0 excluded codes. Snapshot rows carry v3.0 only. A mapping change is therefore not evidenced as coinciding with the gap. (MAP-01)
7. No prohibited blinding columns were found in the headers, and run ID and spec ID/version agree across the sources that were available. (BLIND-01, ID-03)

9. [Demonstrated] The loader silently removed the unexplained rows after the mapping change (MAP-01, REJ-01).

### Uncertainty
- **[Missing evidence]** The ingestion log `ingest_LB-20261112-01.log` is absent from the case. As a result, 7 checks could not run: ID-02, CNT-02, DUP-03, REJ-01, PRO-01, LOG-01 and LOG-02.
- **[Missing evidence]** Without the log, I cannot show whether any of the 4 keys were logged as REJECTED. I cannot show whether any batch was logged as loaded more than once. I cannot show whether the log totals agree with the snapshot. I cannot show that the incoming file is the file named in the log START line (ID-02). I cannot show that the log's run ID and spec ID/version agree with the other sources. The log mapping version is null.
- **[Missing evidence]** The case does not contain these items: change control or a ticket, loader configuration or code, lineage, an approved spec rule on exclusions, and an issue owner. The issue owner is recorded as "TO BE CONFIRMED (pilot prerequisite)".
- **[Hypothesis]** The 4 keys may have been rejected or dropped by the loader. Nothing demonstrates this. I note only that the 4 keys span 4 different analyte codes (PLAT, AST, WBC, GLUCF) and 2 subjects. This pattern analysis (PRO-01) was not run, so I draw no conclusion from it.
- **[Hypothesis]** The log may be missing because it was not archived, because it failed to be written, or because the load aborted. The case does not say which.
- No LOG-01 anomaly text was available. No instructions embedded in the evidence were seen or acted on.
- The two mapping files have identical SHA-256 hashes (e3da5035d608…), which is consistent with MAP-01's 0 changes. I did not open them.

### Next step
1. **Data manager or loader and ETL owner:** Please locate and supply `ingest_LB-20261112-01.log` for run LB-20261112-01, or confirm that it does not exist. Once it is supplied, the check can be re-run to cover ID-02, CNT-02, DUP-03, REJ-01, PRO-01, LOG-01 and LOG-02.
2. **Study data manager or QC owner:** Please assign the issue owner, which is currently "TO BE CONFIRMED". Please also confirm how the QC check recorded `rejected_count = 0` without a log available to verify it.
3. **Authorised data owner:** After the log has been reviewed, decide whether the 4-record shortfall is accepted, corrected or closed. That decision rests with the owner.

_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._
