select case_id, role, file_name, sha256, bytes, present, load_status
from {{ source('raw', 'evidence_files') }}
