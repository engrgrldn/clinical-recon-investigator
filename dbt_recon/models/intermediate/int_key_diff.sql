-- One row per distinct record key per case, only for cases whose gates passed.
-- Keys are structural identifiers; result values are never available in the warehouse.
with ok as (
    select case_id from {{ ref('int_case_gates') }} where overall_status = 'COMPLETED'
),
inc as (
    select case_id, record_key,
           any_value(lbtestcd) as lbtestcd, any_value(site) as site, any_value(visitnum) as visitnum,
           count(*) as incoming_occurrences, count(distinct result_hash) as incoming_distinct_results
    from {{ ref('stg_incoming') }} where case_id in (select case_id from ok) group by 1, 2
),
snap as (
    select case_id, record_key, count(*) as snapshot_occurrences,
           count(distinct batch_id) as snapshot_batches
    from {{ ref('stg_snapshot') }} where case_id in (select case_id from ok) group by 1, 2
),
rej as (
    select distinct case_id, reject_key as record_key
    from {{ ref('stg_log_events') }} where line_type = 'REJECT'
)
select
    coalesce(i.case_id, s.case_id) as case_id,
    coalesce(i.record_key, s.record_key) as record_key,
    i.record_key is not null as in_incoming,
    s.record_key is not null as in_snapshot,
    r.record_key is not null as in_reject_log,
    i.lbtestcd, i.site, i.visitnum,
    coalesce(i.incoming_occurrences, 0) as incoming_occurrences,
    coalesce(i.incoming_distinct_results, 0) as incoming_distinct_results,
    coalesce(s.snapshot_occurrences, 0) as snapshot_occurrences
from inc i
full outer join snap s on i.case_id = s.case_id and i.record_key = s.record_key
left join rej r on r.case_id = coalesce(i.case_id, s.case_id)
               and r.record_key = coalesce(i.record_key, s.record_key)
