## Reconciliation investigation: S4-wrong-snapshot
Study SYN-001 · Flow: Central-lab LB transfer file -> staging LB table (one load run per transfer) · Run LB-20261113-01 (2026-11-13) · Spec RECON-SPEC-SYN001-LB v1.0 · Tool invoke_recon_check v2.0.0 @ 2026-12-14T21:13:01Z
Overall check status: COMPARISON_NOT_ESTABLISHED

### Exception
QC check REC-CNT-001 for run LB-20261113-01 reports status **PASS**, not FAIL. It reports incoming 300, rejected 0, expected loaded 300, loaded 300 and difference 0. The case failed at the identity gate, before any count comparison. The snapshot supplied is from a different load run than the one under investigation.

### Evidence
| Check | Status | Traceable result |
|---|---|---|
| BLIND-01 | PASS | 0 prohibited columns found (headers only). |
| ID-01 | PASS | No core or dependent evidence missing. |
| ID-02 | PASS | The incoming file matches QC and the log START line (0 mismatches). |
| ID-03 | FAIL | 1 mismatch: the snapshot `LOAD_RUN_ID` is LB-20261106-01, but LB-20261113-01 was expected. |

No other checks were run. The script stopped at the gate and read 0 rows.

Evidence files:
- spec: recon_spec_SYN001_LB_v1.0.json, 764300ed0aeb
- incoming: LB_SYN001_20261113.csv, f1350078488c
- snapshot: lb_loaded_LB-20261106-01.csv, 90f523f47284
- qc_result: qc_result.json, 606c1d9ecb96
- ingestion_log: ingest_LB-20261113-01.log, 8a24cdb9394e
- mapping_current: lb_mapping_v3.0.csv, e3da5035d608
- mapping_previous: lb_mapping_v2.9.csv, e3da5035d608

All files are present.

Audit copy: cases/S4-wrong-snapshot/investigation/recon_check_20261214T211301Z.json
Findings record: cases/S4-wrong-snapshot/investigation/findings_20261214T211301Z.json

### Finding
1. The snapshot is from run LB-20261106-01 (`LOAD_RUN_ID`). The manifest, QC result and log expect run LB-20261113-01. The run IDs disagree. (ID-03)
2. The incoming file identity agrees with QC and the log START line. (ID-02)

### Uncertainty
- [Missing evidence] Because ID-03 failed, no diff or count comparison (key or count checks) was run. No variance can be attributed to this run. The QC PASS (300 vs 300) is what QC reported, and no check reproduced it.
- [Hypothesis] The wrong snapshot was probably picked up when the evidence was assembled, for example the prior week's load. No check proves this, and the case has no record of how the snapshot was selected.
- [Missing evidence] The correct snapshot for LB-20261113-01 is not in the case.
- [Missing evidence] The issue owner is recorded as "TO BE CONFIRMED (pilot prerequisite)".
- [Missing evidence] The evidence-file list shows identical SHA-256 values for lb_mapping_v3.0.csv and lb_mapping_v2.9.csv (e3da5035d608…). No check ran on this. A human should confirm whether the mapping files are really identical or whether one is a copy.

### Next step
0. The investigator will request the log and re-run the load once it arrives.
1. Load/data manager (or the issue owner once confirmed): supply the staging LB snapshot taken after run LB-20261113-01, with `LOAD_RUN_ID` LB-20261113-01. Then request a re-investigation of this case.
2. Mapping owner: confirm whether v2.9 and v3.0 are meant to be byte-identical. If not, supply the correct files.
3. Study data management lead: assign and record the issue owner. Any decision to accept, correct or close the exception rests with the authorised owner.

_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._
