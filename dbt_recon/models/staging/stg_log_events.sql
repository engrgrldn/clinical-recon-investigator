-- One row per non-blank log line. UNRECOGNISED lines are kept as data and never interpreted.
select case_id, line_no, ts, line_type, text, run_id, file_name, file_sha256, spec,
       mapping_version, batch_id, batch_rows, line_status, reject_key, reject_reason,
       end_loaded, end_rejected
from {{ source('raw', 'ingest_log') }}
