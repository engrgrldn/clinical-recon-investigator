select
    case_id, row_num, usubjid, visitnum, src_lbtestcd, lbrefid, result_hash,
    load_run_id, batch_id, load_ts, mapping_version,
    usubjid || '|' || visitnum || '|' || src_lbtestcd || '|' || lbrefid as record_key
from {{ source('raw', 'snapshot') }}
