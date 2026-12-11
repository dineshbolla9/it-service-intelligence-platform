-- Team and priority/category breakdowns must sum to the fact table total.
with f as (select count(*) as n from {{ ref('fct_incidents') }}),
t as (select sum(incidents) as n from {{ ref('mart_team_performance') }}),
pc as (select sum(incidents) as n from {{ ref('mart_priority_category') }})
select f.n as fact, t.n as teams, pc.n as priority_category
from f, t, pc
where f.n <> t.n or f.n <> pc.n
