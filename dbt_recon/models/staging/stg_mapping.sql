select case_id, role, src_lbtestcd, lbtestcd, include from {{ source('raw', 'mapping') }}
