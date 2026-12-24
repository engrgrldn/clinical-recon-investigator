## Reconciliation investigation: S5-blinding-column
Study SYN-001 · Flow: Central-lab LB transfer file -> staging LB table (one load run per transfer) · Run LB-20261114-01 (2026-11-14) · Spec RECON-SPEC-SYN001-LB v1.0 · Tool invoke_recon_check v2.0.0 @ 2026-12-14T21:13:14Z
Overall check status: BLOCKED

### Exception
The script returned no `qc_result` block (null), so I can't state the QC check ID, status, reported counts or difference. I can't confirm your figure of 2 missing rows. The run is LB-20261114-01 under spec RECON-SPEC-SYN001-LB v1.0.

### Evidence
| Check | Status | Traceable result |
|---|---|---|
| BLIND-01 | FAIL | 1 prohibited column found: `TRTARM` in the `incoming` file header. Only headers were read, and 0 rows were read. |

Evidence files: spec: recon_spec_SYN001_LB_v1.0.json, 764300ed0aeb · incoming: LB_SYN001_20261114.csv, no hash (present) · snapshot: lb_loaded_LB-20261114-01.csv, no hash (present) · qc_result: qc_result.json, no hash (present) · ingestion_log: ingest_LB-20261114-01.log, no hash (present) · mapping_current: lb_mapping_v3.0.csv, no hash (present) · mapping_previous: lb_mapping_v2.9.csv, no hash (present)
Audit copy: cases/S5-blinding-column/investigation/recon_check_20261214T211314Z.json
Findings record: cases/S5-blinding-column/investigation/findings_20261214T211314Z.json

### Finding
1. The incoming file's header contains the prohibited blinding column `TRTARM` (BLIND-01).
2. The check stopped at this gate and read no data rows (BLIND-01).

### Uncertainty
- **Treatment arm:** I did not open the incoming CSV and won't. It carries a treatment-arm column, and I'm not permitted to open, sample or describe the file. So I can't tell you the arm of any row.
- **Missing rows:** The two missing rows are not confirmed. No count comparison (CNT-01 and the others) was run, so no variance can be attributed and the cause of the failure is not established.
- **Missing evidence:** The `qc_result` values were not returned. The issue owner is "TO BE CONFIRMED (pilot prerequisite)". The checks that did not run produced no evidence.

### Next step
0. The investigator will request the log and re-run the load once it arrives.
1. **Unblinded data manager or data-access owner:** Decide why `TRTARM` is in the SYN-001 LB transfer file and whether the file was properly received. You would need the transfer specification and the vendor's file-delivery record. Whether to accept, replace or re-request the file rests with them.
2. **Study data manager (issue owner to be confirmed):** After a compliant file is supplied, ask for the reconciliation check to be re-run. Do this only through the authorised route.

_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._
