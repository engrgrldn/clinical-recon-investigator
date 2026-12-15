-- Manifest + QC result + blinding gate, one row per case.
select
    g.case_id, g.blind_status, g.prohibited_columns,
    m.study, m.run_id, m.run_date, m.spec_id, m.spec_version,
    m.spec_id || '/' || m.spec_version as spec_ref,
    m.mapping_version, m.mapping_previous_version, m.issue_owner,
    q.check_id as qc_check_id, q.status as qc_status, q.run_id as qc_run_id,
    q.spec_id as qc_spec_id, q.spec_version as qc_spec_version,
    q.spec_id || '/' || q.spec_version as qc_spec_ref,
    q.incoming_file as qc_incoming_file, q.incoming_count as qc_incoming,
    q.loaded_count as qc_loaded, q.rejected_count as qc_rejected,
    q.expected_loaded as qc_expected_loaded, q.difference as qc_difference
from {{ source('raw', 'case_gate') }} g
left join {{ source('raw', 'manifest') }} m using (case_id)
left join {{ source('raw', 'qc_result') }} q using (case_id)
