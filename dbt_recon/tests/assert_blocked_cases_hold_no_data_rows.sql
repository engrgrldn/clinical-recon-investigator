-- Fails if a BLOCKED case has any incoming or snapshot rows in the warehouse.
select g.case_id, 'incoming' as tbl from {{ ref('int_case_gates') }} g
join {{ ref('stg_incoming') }} i using (case_id) where g.overall_status = 'BLOCKED'
union all
select g.case_id, 'snapshot' from {{ ref('int_case_gates') }} g
join {{ ref('stg_snapshot') }} s using (case_id) where g.overall_status = 'BLOCKED'
