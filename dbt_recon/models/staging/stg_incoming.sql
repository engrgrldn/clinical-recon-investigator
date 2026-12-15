select
    case_id, row_num, usubjid, visitnum, lbtestcd, lbrefid, result_hash,
    usubjid || '|' || visitnum || '|' || lbtestcd || '|' || lbrefid as record_key,
    split_part(usubjid, '-', 2) as site
from {{ source('raw', 'incoming') }}
