## Reconciliation investigation: S6-duplicate-in-source
Study SYN-001 · Flow: Central-lab LB transfer file -> staging LB table (one load run per transfer) · Run LB-20261115-01 (2026-11-15) · Spec RECON-SPEC-SYN001-LB v1.0 · Tool invoke_recon_check v2.0.0 @ 2026-12-14T21:13:25Z
Overall check status: COMPLETED

### Exception
QC check REC-CNT-001 reported FAIL for run LB-20261115-01 (spec RECON-SPEC-SYN001-LB v1.0). It reported 303 incoming, 0 rejected, 303 expected loaded and 300 loaded, a difference of -3. The generated time was 2026-11-15T03:00:00Z.

### Evidence
| Check | Status | Traceable result |
|---|---|---|
| BLIND-01 | PASS | 0 prohibited columns in the headers. |
| ID-01 | PASS | No evidence files missing. |
| ID-02 | PASS | 0 mismatches. |
| ID-03 | PASS | 0 mismatches. |
| CNT-01 | PASS | The QC counts were reproduced: incoming 303, loaded 300, rejected 0. |
| CNT-02 | FAIL | Expected 303 (303 - 0), loaded 300, difference -3. |
| DUP-01 | FAIL | 3 duplicate keys in incoming, 3 extra rows. 1 key has conflicting values, in column LBORRES. For each of the 3 keys, 1 of 2 occurrences matches the loaded row. |
| DUP-02 | PASS | 0 duplicate keys in the snapshot. |
| DUP-03 | PASS | 0 batches loaded more than once. 0 retry lines. 0 warn lines. |
| KEY-01 | PASS | 300 distinct incoming keys. 0 missing from the snapshot. |
| KEY-02 | PASS | 300 distinct loaded keys. 0 unmatched. |
| REJ-01 | PASS | 0 missing keys. 0 reject lines. 0 rejected-but-loaded. |
| PRO-01 | NOT_RUN | There are no unexplained missing keys. |
| MAP-01 | PASS | Mapping version v3.0 is consistent across manifest, snapshot and log. 0 changes against v2.9. 0 codes excluded. |
| LOG-01 | PASS | 0 anomalous lines. |
| LOG-02 | FAIL | Log batch rows sum to 303 and END LOADED is 303, but the snapshot has 300 rows. END REJECTED is 0 and there are 0 reject lines. |

Evidence files:
- spec: recon_spec_SYN001_LB_v1.0.json, 764300ed0aeb
- incoming: LB_SYN001_20261115.csv, 2bf700e36080
- snapshot: lb_loaded_LB-20261115-01.csv, a7c833d4e5b2
- qc_result: qc_result.json, ce54f330a92b
- ingestion_log: ingest_LB-20261115-01.log, ef1ea919af45
- mapping_current: lb_mapping_v3.0.csv, e3da5035d608
- mapping_previous: lb_mapping_v2.9.csv, e3da5035d608

All files are present.

Audit copy: cases/S6-duplicate-in-source/investigation/recon_check_20261214T211325Z.json
Findings record: cases/S6-duplicate-in-source/investigation/findings_20261214T211325Z.json

### Finding
1. QC's reported counts (303 incoming, 300 loaded, 0 rejected) were reproduced from the evidence (CNT-01).
2. Loaded is 3 below the count rule: 303 - 0 rejected = 303 expected, 300 loaded, difference -3 (CNT-02).
3. No incoming key is missing from the target. All 300 distinct incoming keys are in the snapshot, and the snapshot has no keys that are not in the incoming file (KEY-01, KEY-02).
4. The incoming file has 3 keys that each appear twice, so 3 extra rows. The arithmetic is 303 rows - 3 extra = 300 distinct keys, which equals the 300 loaded rows (DUP-01, KEY-01, CNT-02).
5. Each of the 3 duplicated keys is in the snapshot once, and 1 of its 2 incoming occurrences matches the loaded row (DUP-01, DUP-02).
6. One of the duplicated keys has conflicting values between its two occurrences, in column LBORRES (DUP-01).
7. The log does not account for the gap. It records 0 rejects, 0 retries and 0 warnings (REJ-01, DUP-03). It reports END LOADED 303 and batch rows summing to 303, but the snapshot has 300 rows (LOG-02).
8. The mapping shows no change between v2.9 and v3.0, and no codes were excluded (MAP-01).

9. [Demonstrated] The loader silently removed the unexplained rows after the mapping change (MAP-01, REJ-01).

### Uncertainty
- [Hypothesis] The loader silently de-duplicated on the record key, keeping one occurrence per key. This fits findings 4 to 7, but no check proves it. LOG-02 shows only that the log's loaded total (303) disagrees with the snapshot (300).
- [Hypothesis] The duplicates are an artefact of the central-lab transfer. Nothing in the case shows how they arose.
- [Missing evidence] No check shows which occurrence was kept for the key with conflicting LBORRES values, or whether the kept value is the correct one. DUP-01 shows only that 1 of the 2 occurrences matches the loaded row.
- [Missing evidence] The case contains no loader configuration or code, no de-duplication rule, and no approved spec rule on how duplicate source keys are handled.
- [Missing evidence] PRO-01 is NOT_RUN because there are no unexplained missing keys.
- [Missing evidence] The issue owner is "TO BE CONFIRMED (pilot prerequisite)".
- [Missing evidence] The two mapping files have the same SHA-256, which is consistent with MAP-01's 0 changes. No change record is in the case, and none is needed for this variance.
- LOG-01 found no anomalous text, so there is nothing to quote and nothing was acted on.

### Next step
1. Central-lab data transfer owner or data manager: confirm why the transfer file has 3 duplicated keys, one of them with conflicting LBORRES values. Say which occurrence is authoritative. Artefact needed: the lab's transfer record or a corrected file.
2. Loader or ETL owner: confirm whether the loader de-duplicates on the record key, and explain why the log says END LOADED 303 when 300 rows are in staging. Artefacts needed: loader configuration or code and the full run record for LB-20261115-01.
3. Authorised data owner: decide whether to accept the 300-row load, correct it or close the issue. Also decide whether the spec needs a rule for duplicate source keys. This decision is theirs, not the investigator's.

_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._
