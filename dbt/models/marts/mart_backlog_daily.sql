-- Open backlog at the end of each day, with ageing buckets.
-- An incident is open at end of day D if it was opened before D+1 and not resolved before D+1.

with days as (
    select date_day from {{ ref('dim_date') }}
),

incidents as (
    select incident_id, opened_at, resolved_at, priority_code
    from {{ ref('fct_incidents') }}
)

select
    d.date_day,
    count(i.incident_id)                                                                as open_backlog,
    count(i.incident_id) filter (where i.priority_code <= 2)                            as open_backlog_high_priority,
    count(i.incident_id) filter (where date_diff('day', i.opened_at, d.date_day + 1) <= 7)  as aged_0_7_days,
    count(i.incident_id) filter (where date_diff('day', i.opened_at, d.date_day + 1) between 8 and {{ var('aged_backlog_days') }}) as aged_8_30_days,
    count(i.incident_id) filter (where date_diff('day', i.opened_at, d.date_day + 1) > {{ var('aged_backlog_days') }}) as aged_over_30_days
from days d
left join incidents i
    on i.opened_at < d.date_day + interval 1 day
   and (i.resolved_at is null or i.resolved_at >= d.date_day + interval 1 day)
group by d.date_day
order by d.date_day
