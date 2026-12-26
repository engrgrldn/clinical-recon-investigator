## Reconciliation investigation: CDISC-001
Study CDISCPILOT01 · Flow: cdisc-sdtm-adam (SDTM LB to ADaM ADLBC and ADLBH) · Run CDISCPILOT01@667511d (commit pin; no load run date) · Spec CDISC-001 v1.0 · Tool `clinical_recon.cdisc` v1.0.0 @ 2026-12-26T11:43:47Z
Overall check status: COMPLETED

### Exception
The question is whether the published SDTM lab records and ADaM lab datasets reconcile. There is no QC result (`qc_result` is null), so there is no reported QC failure to reproduce. The one check that failed is KEY-01: 36 CHEMISTRY and 48 HEMATOLOGY SDTM records have no ADaM record. This is a difference between two published datasets, and these checks do not establish its cause.

### Evidence
| Check | Status | Traceable result |
|---|---|---|
| ID-02 | PASS | 6 files; 0 mismatched or missing |
| BLIND-01 | INFO | 4 treatment columns dropped on reading |
| CNT-01 | INFO | SDTM LB 59,580 rows, 254 subjects. ADLBC 74,264 rows, ADLBH 49,932 rows, 254 subjects each |
| DUP-01 | PASS | 0 duplicate SDTM keys |
| DUP-02 | PASS | 0 duplicate ADaM keys in ADLBC and in ADLBH |
| TRC-01 | PASS | ADLBC 74,264 of 74,264 and ADLBH 49,932 of 49,932 traced; 0 orphans; 0 in another category |
| TRC-02 | PASS | 0 differences in result, range flag, visit number or test code, in both datasets |
| TRC-03 | INFO | ADLBC: 37,132 parameter and 37,132 underscore-parameter rows; 32,704 source records, 4,428 used twice. ADLBH: 24,966 and 24,966; 21,871 source records, 3,095 used twice |
| KEY-01 | **FAIL** | No ADaM record: 36 of 32,740 CHEMISTRY, 48 of 21,919 HEMATOLOGY |
| PRO-01 | INFO | CHEMISTRY: 2 subjects, 18 tests, 2 records each. HEMATOLOGY: 4 subjects, 12 tests, 4 records each. 0 missing results |
| POP-01 | INFO | DM 306, LB 254, ADaM 254 subjects; 0 mismatches between LB and ADaM; 52 DM subjects without LB |
| SCP-01 | INFO | 4,921 records outside scope: URINALYSIS 4,370, OTHER 543, blank 8 |

Evidence files (all present):
- sdtm_lb: `lb.xpt`, `47394de7c648`
- sdtm_dm: `dm.xpt`, `7327baea97fd`
- adam_adlbc: `adlbc.xpt`, `b9f6b5106965`
- adam_adlbh: `adlbh.xpt`, `de568850f558`
- adam_define: `define.xml`, `7e6d580e0839`
- cdisc_terms: `README.md`, `11addb7d2bed`

Audit copy: `cases_real/CDISC-001/investigation/cdisc_check_20261226T114349Z.json`
Findings record: none. The script output had no `findings_file` field.

### Finding
1. [Demonstrated] All six evidence files match their pinned SHA-256 values (ID-02).
2. [Demonstrated] Neither the SDTM key nor the ADaM key has duplicates (DUP-01, DUP-02).
3. [Demonstrated] Every ADaM record traces to an SDTM record in the expected category, and the compared fields agree on all traced records (TRC-01, TRC-02).
4. [Demonstrated] 84 SDTM records in covered categories have no ADaM record: 36 CHEMISTRY and 48 HEMATOLOGY (KEY-01).
5. [Demonstrated] The 36 CHEMISTRY records are at AMBUL ECG REMOVAL (18) and RETRIEVAL (18), which adds to 36 (PRO-01).
6. [Demonstrated] The 48 HEMATOLOGY records are at AMBUL ECG REMOVAL (24), BASELINE (12) and RETRIEVAL (12), which adds to 48 (PRO-01).
7. [Demonstrated] CHEMISTRY reconciles as 32,740 − 36 = 32,704 source records used (KEY-01, TRC-03).
8. [Demonstrated] HEMATOLOGY reconciles as 21,919 − 48 = 21,871 source records used (KEY-01, TRC-03).
9. [Demonstrated] ADLBC rows add up as (32,704 + 4,428 reused) = 37,132 parameter rows, plus 37,132 underscore rows, giving 74,264 (TRC-03, CNT-01).
10. [Demonstrated] ADLBH rows add up as (21,871 + 3,095 reused) = 24,966 parameter rows, plus 24,966 underscore rows, giving 49,932 (TRC-03, CNT-01).
11. [Demonstrated] The 59,580 SDTM rows split into 54,659 in covered categories and 4,921 outside this comparison (CNT-01, SCP-01).

### Uncertainty
- **[Hypothesis]** The records at AMBUL ECG REMOVAL and RETRIEVAL may be absent because those are not analysis visits, or because a derivation rule excludes them. The ADaM `define.xml` and the analysis plan would settle this.
- **[Hypothesis]** The 12 BASELINE HEMATOLOGY records may be absent for a different reason, such as a record-selection rule or a programming choice. A visit-based exclusion would not obviously explain them.
- **[Hypothesis]** The reused source records may come from derived analysis rows, such as End of Treatment repeating a scheduled visit. TRC-03 shows the structure only.
- **[Missing evidence]** The case has no ADaM derivation programs, analysis plan or owner confirmation. The checks do not report what `define.xml` says about these exclusions.
- **[Missing evidence]** This comparison does not cover ADLBHY, the URINALYSIS, OTHER or blank-category records, or unit conversion rules.
- **[Missing evidence]** The run produced no structured findings record.
- These are pilot checks and are not validated under GxP.

### Next step
1. **ADaM programmer or study statistician:** which documented rule excludes the 36 CHEMISTRY and 48 HEMATOLOGY records? Supply the relevant `define.xml` derivation text, analysis plan section or program.
2. **Same role:** why are 12 HEMATOLOGY records at BASELINE absent from ADLBH? Supply the baseline record-selection rule and the record-level trace for those keys.
3. **Tool owner:** should the CDISC check write a findings record with `--audit`? Confirm against the rule catalogue, which describes one.

_No records, mappings, QC statuses or issues were changed by this investigation. Pilot rules are not yet GxP-validated._
