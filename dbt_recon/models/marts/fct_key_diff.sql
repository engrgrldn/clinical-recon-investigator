-- Key-level diff for cases whose gates passed. Keys and flags only, never result values.
select
    case_id, record_key, lbtestcd, site, visitnum,
    in_incoming, in_snapshot, in_reject_log,
    incoming_occurrences, snapshot_occurrences,
    case
        when in_incoming and in_snapshot then 'matched'
        when in_incoming and in_reject_log then 'missing_explained_by_reject'
        when in_incoming then 'missing_unexplained'
        else 'extra_in_target'
    end as diff_class
from {{ ref('int_key_diff') }}
