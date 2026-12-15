-- Fails if the reported difference does not equal loaded - (incoming - rejected).
select case_id from {{ ref('fct_reconciliation') }}
where cnt02_status is not null and cnt02_status <> 'NOT_RUN'
  and cnt02_difference <> loaded_rows - (incoming_rows - reject_lines)
