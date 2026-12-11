-- KPI reconciliation: monthly and weekly opened/resolved counts must sum to the fact table totals.
with fact as (
    select count(*) as opened, count(*) filter (where is_resolved) as resolved
    from {{ ref('fct_incidents') }}
),
periods as (
    select period_type, sum(incidents_opened) as opened, sum(incidents_resolved) as resolved
    from {{ ref('mart_kpi_period') }}
    group by period_type
)
select p.*, f.opened as fact_opened, f.resolved as fact_resolved
from periods p cross join fact f
where p.opened <> f.opened or p.resolved <> f.resolved
