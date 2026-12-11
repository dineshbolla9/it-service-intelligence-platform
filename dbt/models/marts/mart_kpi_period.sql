-- Weekly and monthly service-desk KPIs (grain: period_type x period_start).
-- Volume measures use the event date of each flow (opened / resolved);
-- quality measures (SLA, MTTR) are attributed to the period the incident was resolved in.

{% set grains = ['week', 'month'] %}

with incidents as (
    select * from {{ ref('fct_incidents') }}
),

backlog as (
    select * from {{ ref('mart_backlog_daily') }}
),

{% for grain in grains %}
periods_{{ grain }} as (
    select distinct cast(date_trunc('{{ grain }}', date_day) as date) as period_start
    from {{ ref('dim_date') }}
),

opened_{{ grain }} as (
    select cast(date_trunc('{{ grain }}', opened_at) as date) as period_start,
           count(*) as incidents_opened,
           count(*) filter (where priority_code <= 2) as high_priority_opened
    from incidents group by 1
),

resolved_{{ grain }} as (
    select cast(date_trunc('{{ grain }}', resolved_at) as date) as period_start,
           count(*)                                                  as incidents_resolved,
           count(*) filter (where sla_met)                           as resolved_within_sla,
           avg(resolution_hours)                                     as mttr_hours_mean,
           median(resolution_hours)                                  as mttr_hours_median,
           quantile_cont(resolution_hours, 0.9)                      as mttr_hours_p90,
           median(first_response_hours)                              as first_response_hours_median,
           count(*) filter (where was_reopened)                      as reopened_incidents,
           count(*) filter (where was_reassigned)                    as reassigned_incidents
    from incidents where is_resolved group by 1
),

backlog_{{ grain }} as (
    select cast(date_trunc('{{ grain }}', date_day) as date) as period_start,
           arg_max(open_backlog, date_day)        as backlog_end_of_period,
           arg_max(aged_over_30_days, date_day)   as aged_backlog_end_of_period
    from backlog group by 1
),

kpi_{{ grain }} as (
    select
        '{{ grain }}'                                                   as period_type,
        p.period_start,
        coalesce(o.incidents_opened, 0)                                 as incidents_opened,
        coalesce(o.high_priority_opened, 0)                             as high_priority_opened,
        coalesce(r.incidents_resolved, 0)                               as incidents_resolved,
        coalesce(r.resolved_within_sla, 0)                              as resolved_within_sla,
        round(r.resolved_within_sla / nullif(r.incidents_resolved, 0), 4) as sla_compliance_rate,
        round(r.mttr_hours_mean, 2)                                     as mttr_hours_mean,
        round(r.mttr_hours_median, 2)                                   as mttr_hours_median,
        round(r.mttr_hours_p90, 2)                                      as mttr_hours_p90,
        round(r.first_response_hours_median, 2)                         as first_response_hours_median,
        round(r.reopened_incidents / nullif(r.incidents_resolved, 0), 4) as reopen_rate,
        round(r.reassigned_incidents / nullif(r.incidents_resolved, 0), 4) as reassignment_rate,
        b.backlog_end_of_period,
        b.aged_backlog_end_of_period
    from periods_{{ grain }} p
    left join opened_{{ grain }} o using (period_start)
    left join resolved_{{ grain }} r using (period_start)
    left join backlog_{{ grain }} b using (period_start)
){% if not loop.last %},{% endif %}

{% endfor %}

{% for grain in grains %}
select * from kpi_{{ grain }}
{% if not loop.last %}union all{% endif %}
{% endfor %}
order by period_type, period_start
