-- Fails if missing keys are not exactly split into rejected and unexplained.
select case_id from {{ ref('fct_reconciliation') }}
where rej01_status is not null and rej01_status <> 'NOT_RUN'
  and key01_missing <> rej01_explained + rej01_unexplained
