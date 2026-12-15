-- Include-flag changes between the previous and current mapping version, for cases that have both.
with cur as (select * from {{ ref('stg_mapping') }} where role = 'mapping_current'),
prev as (select * from {{ ref('stg_mapping') }} where role = 'mapping_previous')
select
    coalesce(c.case_id, p.case_id) as case_id,
    coalesce(c.src_lbtestcd, p.src_lbtestcd) as src_lbtestcd,
    p.include as previous_include,
    c.include as current_include
from cur c
full outer join prev p on c.case_id = p.case_id and c.src_lbtestcd = p.src_lbtestcd
where c.include is distinct from p.include
  and coalesce(c.case_id, p.case_id) in (select case_id from prev)
  and coalesce(c.case_id, p.case_id) in (select case_id from cur)
