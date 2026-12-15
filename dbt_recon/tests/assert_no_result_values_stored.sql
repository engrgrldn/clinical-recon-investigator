-- Fails (returns rows) if any raw table has a column that could hold a lab result value
-- or a blinding attribute. The warehouse must never hold either.
select table_name, column_name
from information_schema.columns
where table_schema = 'raw'
  and upper(column_name) in ('LBORRES', 'LBORRESU', 'ARM', 'ARMCD', 'ACTARM', 'ACTARMCD',
                             'TRT01P', 'TRT01A', 'TRTARM', 'TRTP', 'TRTA', 'TRTSEQ', 'RANDNO',
                             'RANDID', 'KIT_ID', 'KITNO', 'DOSE_GROUP', 'COHORT_TRT')
