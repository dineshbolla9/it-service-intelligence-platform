-- Rates are proportions and durations/backlog are non-negative.
select * from {{ ref('mart_kpi_period') }}
where sla_compliance_rate not between 0 and 1
   or reopen_rate not between 0 and 1
   or mttr_hours_median < 0
   or backlog_end_of_period < 0
