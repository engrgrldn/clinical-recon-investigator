-- One row per case (= one load run). SQL implementation of the REC-CNT checks.
-- Every check column is NULL unless all gates passed (overall_status = 'COMPLETED').
-- scripts/invoke_recon_check.py is the independent reference; pipeline/parity.py compares the two.
{% set gated_cols = [
    'incoming_rows','loaded_rows','reject_lines',
    'cnt01_status','cnt02_status','cnt02_expected_loaded','cnt02_difference',
    'dup01_status','dup01_duplicate_keys','dup01_extra_rows','dup01_conflicting_keys',
    'dup02_status','dup02_duplicate_keys','dup02_extra_rows',
    'dup03_status','dup03_batches_loaded_more_than_once','dup03_retry_lines','dup03_warn_lines',
    'key01_status','key01_missing','key02_status','key02_unmatched',
    'rej01_status','rej01_explained','rej01_unexplained','rej01_rejected_but_loaded',
    'rej01_rejected_not_in_incoming',
    'map01_status','map01_versions_consistent','map01_changes_vs_previous',
    'map01_codes_excluded','map01_unexplained_missing_codes_excluded',
    'log01_status','log01_anomalous_lines','log02_status'
] %}
with g as (select * from {{ ref('int_case_gates') }}),
ctx as (select * from {{ ref('stg_run_context') }}),
inc as (select case_id, count(*) as incoming_rows from {{ ref('stg_incoming') }} group by 1),
snap as (select case_id, count(*) as loaded_rows from {{ ref('stg_snapshot') }} group by 1),
logagg as (
    select case_id,
        count(*) filter (where line_type = 'REJECT') as reject_lines,
        count(*) filter (where line_type = 'UNRECOGNISED') as anomalous_lines,
        count(*) filter (where line_type = 'RETRY') as retry_lines,
        count(*) filter (where line_type = 'WARN') as warn_lines,
        coalesce(sum(batch_rows) filter (where line_type = 'BATCH' and line_status = 'LOADED'), 0) as batch_rows_sum,
        max(end_loaded) as end_loaded, max(end_rejected) as end_rejected,
        max(case when line_type = 'END' then line_status end) as end_status
    from {{ ref('stg_log_events') }} group by 1
),
dup3 as (
    select case_id, count(*) as n from (
        select case_id, batch_id from {{ ref('stg_log_events') }}
        where line_type = 'BATCH' and line_status = 'LOADED'
        group by 1, 2 having count(*) > 1) group by 1
),
kd as (
    select case_id,
        count(*) filter (where incoming_occurrences > 1) as dup1_keys,
        coalesce(sum(incoming_occurrences - 1) filter (where incoming_occurrences > 1), 0) as dup1_extra,
        count(*) filter (where incoming_occurrences > 1 and incoming_distinct_results > 1) as dup1_conflicting,
        count(*) filter (where snapshot_occurrences > 1) as dup2_keys,
        coalesce(sum(snapshot_occurrences - 1) filter (where snapshot_occurrences > 1), 0) as dup2_extra,
        count(*) filter (where in_incoming and not in_snapshot) as missing,
        count(*) filter (where in_snapshot and not in_incoming) as unmatched,
        count(*) filter (where in_incoming and not in_snapshot and in_reject_log) as explained,
        count(*) filter (where in_incoming and not in_snapshot and not in_reject_log) as unexplained
    from {{ ref('int_key_diff') }} group by 1
),
rejchk as (
    select l.case_id,
        count(*) filter (where d.in_snapshot) as rejected_but_loaded,
        count(*) filter (where not coalesce(d.in_incoming, false)) as rejected_not_in_incoming
    from {{ ref('stg_log_events') }} l
    left join {{ ref('int_key_diff') }} d on d.case_id = l.case_id and d.record_key = l.reject_key
    where l.line_type = 'REJECT' group by 1
),
mapcur as (select * from {{ ref('stg_mapping') }} where role = 'mapping_current'),
mapprev as (select * from {{ ref('stg_mapping') }} where role = 'mapping_previous'),
mapchg as (
    select coalesce(c.case_id, p.case_id) as case_id,
           count(*) filter (where c.include is distinct from p.include) as changes
    from mapcur c full outer join mapprev p
      on c.case_id = p.case_id and c.src_lbtestcd = p.src_lbtestcd group by 1
),
mapexcl as (select case_id, count(*) filter (where include = 'N') as excluded from mapcur group by 1),
unexpl_codes as (
    select d.case_id, count(distinct d.lbtestcd) filter (where m.include = 'N') as n
    from {{ ref('int_key_diff') }} d
    left join mapcur m on m.case_id = d.case_id and m.src_lbtestcd = d.lbtestcd
    where d.in_incoming and not d.in_snapshot and not d.in_reject_log group by 1
),
vers as (
    select case_id, count(distinct v) as n from (
        select case_id, mapping_version as v from ctx
        union all select case_id, mapping_version from {{ ref('stg_snapshot') }}
        union all select case_id, mapping_version from {{ ref('stg_log_events') }} where line_type = 'START'
    ) group by 1
),
m as (
    select
        g.case_id, g.overall_status, g.has_log, g.has_mapping_current, g.has_mapping_previous,
        coalesce(inc.incoming_rows, 0) as incoming_rows,
        coalesce(snap.loaded_rows, 0) as loaded_rows,
        case when g.has_log then coalesce(la.reject_lines, 0) end as reject_lines,
        -- CNT-01 / CNT-02
        case when ctx.qc_incoming = inc.incoming_rows and ctx.qc_loaded = snap.loaded_rows
                  and (not g.has_log or ctx.qc_rejected = coalesce(la.reject_lines, 0))
             then 'PASS' else 'FAIL' end as cnt01_status,
        case when not g.has_log then 'NOT_RUN'
             when snap.loaded_rows - (inc.incoming_rows - coalesce(la.reject_lines, 0)) = 0 then 'PASS'
             else 'FAIL' end as cnt02_status,
        case when g.has_log then inc.incoming_rows - coalesce(la.reject_lines, 0) end as cnt02_expected_loaded,
        case when g.has_log then snap.loaded_rows - (inc.incoming_rows - coalesce(la.reject_lines, 0)) end as cnt02_difference,
        -- DUP
        case when kd.dup1_keys > 0 then 'FAIL' else 'PASS' end as dup01_status,
        kd.dup1_keys as dup01_duplicate_keys, kd.dup1_extra as dup01_extra_rows,
        kd.dup1_conflicting as dup01_conflicting_keys,
        case when kd.dup2_keys > 0 then 'FAIL' else 'PASS' end as dup02_status,
        kd.dup2_keys as dup02_duplicate_keys, kd.dup2_extra as dup02_extra_rows,
        case when not g.has_log then 'NOT_RUN' when coalesce(dup3.n, 0) > 0 then 'FAIL' else 'PASS' end as dup03_status,
        case when g.has_log then coalesce(dup3.n, 0) end as dup03_batches_loaded_more_than_once,
        case when g.has_log then coalesce(la.retry_lines, 0) end as dup03_retry_lines,
        case when g.has_log then coalesce(la.warn_lines, 0) end as dup03_warn_lines,
        -- KEY
        case when kd.missing > 0 then 'FAIL' else 'PASS' end as key01_status, kd.missing as key01_missing,
        case when kd.unmatched > 0 then 'FAIL' else 'PASS' end as key02_status, kd.unmatched as key02_unmatched,
        -- REJ
        case when not g.has_log then 'NOT_RUN'
             when kd.unexplained > 0 or coalesce(rc.rejected_but_loaded, 0) > 0
                  or coalesce(rc.rejected_not_in_incoming, 0) > 0 then 'FAIL' else 'PASS' end as rej01_status,
        case when g.has_log then kd.explained end as rej01_explained,
        case when g.has_log then kd.unexplained end as rej01_unexplained,
        case when g.has_log then coalesce(rc.rejected_but_loaded, 0) end as rej01_rejected_but_loaded,
        case when g.has_log then coalesce(rc.rejected_not_in_incoming, 0) end as rej01_rejected_not_in_incoming,
        -- MAP
        case when not g.has_mapping_current then 'NOT_RUN'
             when vers.n = 1 then 'PASS' else 'FAIL' end as map01_status,
        case when g.has_mapping_current then vers.n = 1 end as map01_versions_consistent,
        case when g.has_mapping_current then (case when g.has_mapping_previous then coalesce(mc.changes, 0) else 0 end) end as map01_changes_vs_previous,
        case when g.has_mapping_current then coalesce(me.excluded, 0) end as map01_codes_excluded,
        case when g.has_mapping_current and g.has_log then coalesce(uc.n, 0) end as map01_unexplained_missing_codes_excluded,
        -- LOG
        case when not g.has_log then 'NOT_RUN' when la.anomalous_lines > 0 then 'FAIL' else 'PASS' end as log01_status,
        case when g.has_log then la.anomalous_lines end as log01_anomalous_lines,
        case when not g.has_log then 'NOT_RUN'
             when coalesce(la.batch_rows_sum = la.end_loaded and la.end_loaded = snap.loaded_rows
                  and la.end_rejected = la.reject_lines and la.end_status = 'COMPLETED', false)
             then 'PASS' else 'FAIL' end as log02_status
    from g
    join ctx using (case_id)
    left join inc using (case_id)
    left join snap using (case_id)
    left join logagg la using (case_id)
    left join dup3 using (case_id)
    left join kd using (case_id)
    left join rejchk rc using (case_id)
    left join mapchg mc using (case_id)
    left join mapexcl me using (case_id)
    left join unexpl_codes uc using (case_id)
    left join vers using (case_id)
)
select
    g.case_id, ctx.study, g.run_id, ctx.run_date, g.spec_ref,
    g.blind_status, g.prohibited_columns,
    g.id01_status, g.id02_status, g.id03_status, g.overall_status,
    ctx.qc_status, ctx.qc_incoming, ctx.qc_loaded, ctx.qc_rejected, ctx.qc_difference
    {% for c in gated_cols %}, case when m.overall_status = 'COMPLETED' then m.{{ c }} end as {{ c }}
    {% endfor %}
from g
join ctx using (case_id)
join m using (case_id)
