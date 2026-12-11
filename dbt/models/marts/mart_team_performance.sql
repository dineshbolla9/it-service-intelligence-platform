-- Performance by resolving assignment group (team).

select
    assignment_group,
    count(*)                                                                as incidents,
    count(*) filter (where is_resolved)                                     as incidents_resolved,
    count(*) filter (where is_open)                                         as incidents_open,
    round(avg(case when is_resolved then cast(sla_met as integer) end), 4)  as sla_compliance_rate,
    round(median(resolution_hours), 2)                                      as mttr_hours_median,
    round(avg(resolution_hours), 2)                                         as mttr_hours_mean,
    round(quantile_cont(resolution_hours, 0.9), 2)                          as mttr_hours_p90,
    round(median(first_response_hours), 2)                                  as first_response_hours_median,
    round(avg(reassignment_count), 3)                                       as avg_reassignments,
    round(avg(cast(was_reopened as integer)), 4)                            as reopen_rate,
    round(avg(cast(priority_code <= 2 as integer)), 4)                      as high_priority_share
from {{ ref('fct_incidents') }}
group by assignment_group
