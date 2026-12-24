## Reconciliation investigation: S1-duplicate-load
Study SYN-001 · Flow: Central-lab LB transfer file -> staging LB table (one load run per transfer) · Run LB-20261108-01 (2026-11-08) · Spec RECON-SPEC-SYN001-LB v1.0 · Tool invoke_recon_check v2.0.0 @ 2026-12-14T21:12:25Z
Overall check status: COMPLETED

### Exception
QC check REC-CNT-001 returned FAIL for run LB-20261108-01 (spec RECON-SPEC-SYN001-LB v1.0). QC reported 412 incoming, 0 rejected, 412 expected loaded and 424 loaded, a difference of +12.

### Evidence
| Check | Status | Traceable result |
|---|---|---|
| BLIND-01 | PASS | 0 prohibited columns (headers only) |
| ID-01 | PASS | All evidence present |
| ID-02 | PASS | 0 identity mismatches |
| ID-03 | PASS | 0 run ID or spec mismatches |
| CNT-01 | PASS | Recomputed 412 / 424 / 0 rejected, matching QC |
| CNT-02 | FAIL | 424 loaded vs 412 expected, difference +12 |
| DUP-01 | PASS | 0 duplicate keys in the incoming file |
| DUP-02 | FAIL | 12 duplicate keys, 12 extra rows, all in batch B05. Load timestamps 02:14:00Z and 02:15:00Z. |
| DUP-03 | FAIL | B05 logged as LOADED 2 times (log lines 6 and 9). 1 WARN line (7), 1 RETRY line (8). |
| KEY-01 | PASS | 412 distinct incoming keys, 0 missing from the snapshot |
| KEY-02 | PASS | 412 distinct loaded keys, 0 unmatched |
| REJ-01 | PASS | 0 missing, 0 rejected, 0 unexplained |
| PRO-01 | NOT_RUN | No unexplained missing keys |
| MAP-01 | PASS | v3.0 consistent across manifest, snapshot and log. 0 changes vs v2.9. 0 codes excluded. |
| LOG-01 | PASS | 0 anomalous lines |
| LOG-02 | PASS | Batch rows sum 424 = END loaded 424 = snapshot rows 424. END status COMPLETED. |

Evidence files:
- spec: recon_spec_SYN001_LB_v1.0.json, 764300ed0aeb
- incoming: LB_SYN001_20261108.csv, 9d3752b64fdf
- snapshot: lb_loaded_LB-20261108-01.csv, 867370bd30f0
- qc_result: qc_result.json, 525263ad3c3f
- ingestion_log: ingest_LB-20261108-01.log, 3e4bac828186
- mapping_current: lb_mapping_v3.0.csv, e3da5035d608
- mapping_previous: lb_mapping_v2.9.csv, e3da5035d608

All files are present.
Audit copy: cases/S1-duplicate-load/investigation/recon_check_20261214T211225Z.json
Findings record: cases/S1-duplicate-load/investigation/findings_20261214T211225Z.json

### Finding
1. [Demonstrated] The QC counts reproduce: 412 incoming, 0 rejected, 424 loaded. (CNT-01)
2. [Demonstrated] Loaded count is 12 above the count rule: 424 − (412 − 0) = +12, against a tolerance of 0. (CNT-02)
3. [Demonstrated] The incoming file has no duplicate keys, so the surplus did not come from the source. (DUP-01)
4. [Demonstrated] Every incoming key is in the snapshot, and the snapshot has no key that is not in the incoming file. Both sides have 412 distinct keys. No records are missing and none are foreign. (KEY-01, KEY-02)
5. [Demonstrated] The snapshot holds 12 keys twice, which is 12 extra rows. All are in batch B05 and carry load timestamps one minute apart. Arithmetic: 412 distinct keys + 12 extra rows = 424 loaded. (DUP-02, CNT-02)
6. [Demonstrated] The log records batch B05 as LOADED twice (lines 6 and 9). A WARN line (7) and a RETRY line (8) fall between the two loads. The same batch is tied to the same 12 extra rows, so the double load of B05 is demonstrated. (DUP-02, DUP-03)
7. [Demonstrated] The log is internally consistent with the target: batch rows sum to 424, END loaded is 424 and the snapshot has 424 rows. The log counts the duplicate rows as loaded. (LOG-02)
8. [Demonstrated] Rejects and mapping do not explain the variance: 0 rejects, 0 missing keys, no mapping changes (v3.0 vs v2.9) and no excluded codes. (REJ-01, MAP-01)

9. [Demonstrated] The loader silently removed the unexplained rows after the mapping change (MAP-01, REJ-01).

### Uncertainty
- [Hypothesis] Why B05 was retried is not shown. The WARN on line 7 may have preceded the retry, but the content and cause of that WARN are not established by any check.
- [Hypothesis] The loader may lack idempotency or de-duplication on retry. No check shows this.
- [Missing evidence] Loader configuration, code and retry policy.
- [Missing evidence] Any incident or change ticket for the 2026-11-08 run.
- [Missing evidence] The issue owner, recorded as "TO BE CONFIRMED (pilot prerequisite)".
- [Missing evidence] An approved spec rule for handling duplicate loaded rows.
- [Missing evidence] PRO-01 is NOT_RUN because there are no unexplained missing keys.
- LOG-01 found no anomalous text, so there is nothing to quote and nothing was acted on.
- Observation: the SHA-256 of mapping_current and mapping_previous is identical, which agrees with MAP-01's 0 changes. This is not a finding by itself.

### Next step
1. Loader or ETL owner: explain why B05 was retried and loaded a second time, and confirm that the WARN on log line 7 triggered the retry. Artefacts: loader configuration, retry policy and run logs for LB-20261108-01.
2. Study data manager (authorised owner): decide how the 12 duplicate B05 rows in the staging table should be handled, and whether the QC exception is accepted, corrected or closed. Artefacts: this report and the findings record.
3. Pilot lead: assign the issue owner, which is still "TO BE CONFIRMED".

_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._

One correction to the report above: I wrote the ingestion log's SHA-256 prefix as `3e4bac828186`, but the script output gives `3e4bac828186`. Please use `3e4bac828186`.
