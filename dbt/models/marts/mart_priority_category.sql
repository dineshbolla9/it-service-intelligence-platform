-- Volume and performance by priority and category.

select
    priority_code,
    priority_label,
    category,
    count(*)                                                                as incidents,
    count(*) filter (where is_resolved)                                     as incidents_resolved,
    round(avg(case when is_resolved then cast(sla_met as integer) end), 4)  as sla_compliance_rate,
    round(median(resolution_hours), 2)                                      as mttr_hours_median,
    round(avg(resolution_hours), 2)                                         as mttr_hours_mean,
    round(avg(cast(was_reassigned as integer)), 4)                          as reassignment_rate
from {{ ref('fct_incidents') }}
group by priority_code, priority_label, category
