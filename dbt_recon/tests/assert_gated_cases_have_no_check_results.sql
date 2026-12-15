-- Fails if a case that did not pass its gates reports any check status.
select case_id from {{ ref('fct_reconciliation') }}
where overall_status <> 'COMPLETED'
  and (cnt01_status is not null or key01_status is not null or dup01_status is not null)
