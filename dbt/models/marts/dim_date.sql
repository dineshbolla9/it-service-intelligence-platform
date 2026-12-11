-- Calendar dimension covering the full incident period.

with bounds as (
    select
        cast(min(opened_at) as date) as start_date,
        cast(max(data_as_of) as date) as end_date
    from {{ ref('fct_incidents') }}
)

select
    cast(d.date_day as date)                        as date_day,
    year(d.date_day)                                as year,
    month(d.date_day)                               as month,
    strftime(d.date_day, '%Y-%m')                   as year_month,
    strftime(d.date_day, '%b %Y')                   as month_label,
    cast(date_trunc('month', d.date_day) as date)   as month_start,
    cast(date_trunc('week', d.date_day) as date)    as week_start,
    isodow(d.date_day)                              as iso_day_of_week,
    dayname(d.date_day)                             as day_name,
    isodow(d.date_day) in (6, 7)                    as is_weekend
from bounds b,
     generate_series(b.start_date, b.end_date, interval 1 day) as d(date_day)
