-- Gates run in order; a failed gate stops all later checks (same rules as scripts/invoke_recon_check.py).
-- BLIND-01 -> ID-01 (evidence present) -> ID-02 (file identity) -> ID-03 (run and spec identity).
with ev as (
    select
        case_id,
        coalesce(bool_or(role = 'incoming' and load_status = 'LOADED'), false) as has_incoming,
        coalesce(bool_or(role = 'snapshot' and load_status = 'LOADED'), false) as has_snapshot,
        coalesce(bool_or(role = 'qc_result' and load_status = 'LOADED'), false) as has_qc,
        coalesce(bool_or(role = 'ingestion_log' and load_status = 'LOADED'), false) as has_log,
        coalesce(bool_or(role = 'mapping_current' and load_status = 'LOADED'), false) as has_mapping_current,
        coalesce(bool_or(role = 'mapping_previous' and load_status = 'LOADED'), false) as has_mapping_previous,
        max(case when role = 'incoming' then file_name end) as incoming_file,
        max(case when role = 'incoming' then sha256 end) as incoming_sha256
    from {{ ref('stg_evidence_files') }}
    group by 1
),
start_line as (
    select * from {{ ref('stg_log_events') }}
    where line_type = 'START'
    qualify row_number() over (partition by case_id order by line_no desc) = 1
),
snap_run_mismatch as (
    select s.case_id, count(distinct s.load_run_id) as n
    from {{ ref('stg_snapshot') }} s
    join {{ ref('stg_run_context') }} c using (case_id)
    where s.load_run_id is distinct from c.run_id
    group by 1
),
joined as (
    select
        c.case_id, c.blind_status, c.prohibited_columns, c.run_id, c.spec_ref,
        ev.*  exclude (case_id),
        (not ev.has_incoming or not ev.has_snapshot or not ev.has_qc) as core_missing,
        -- ID-02 mismatches (only meaningful when a log exists)
        (case when c.qc_incoming_file is distinct from ev.incoming_file then 1 else 0 end
         + case when s.file_name is distinct from ev.incoming_file then 1 else 0 end
         + case when s.file_sha256 is distinct from ev.incoming_sha256 then 1 else 0 end) as id02_mismatches,
        -- ID-03 mismatches
        (case when c.qc_run_id is distinct from c.run_id then 1 else 0 end
         + case when ev.has_log and s.run_id is distinct from c.run_id then 1 else 0 end
         + coalesce(m.n, 0)
         + case when c.qc_spec_ref is distinct from '{{ var("spec_ref") }}' then 1 else 0 end
         + case when c.spec_ref is distinct from '{{ var("spec_ref") }}' then 1 else 0 end
         + case when ev.has_log and s.spec is distinct from '{{ var("spec_ref") }}' then 1 else 0 end
        ) as id03_mismatches
    from {{ ref('stg_run_context') }} c
    join ev using (case_id)
    left join start_line s using (case_id)
    left join snap_run_mismatch m using (case_id)
),
gated as (
    select *,
        case when blind_status = 'FAIL' then null
             when core_missing then 'FAIL'
             when not has_log or not has_mapping_current or not has_mapping_previous then 'INFO'
             else 'PASS' end as id01_status,
        case when blind_status = 'FAIL' or core_missing then null
             when not has_log then 'NOT_RUN'
             when id02_mismatches > 0 then 'FAIL' else 'PASS' end as id02_status
    from joined
)
select *,
    case when blind_status = 'FAIL' or core_missing or id02_status = 'FAIL' then null
         when id03_mismatches > 0 then 'FAIL' else 'PASS' end as id03_status,
    case when blind_status = 'FAIL' then 'BLOCKED'
         when core_missing or id02_status = 'FAIL' or id03_mismatches > 0
              then 'COMPARISON_NOT_ESTABLISHED'
         else 'COMPLETED' end as overall_status
from gated
