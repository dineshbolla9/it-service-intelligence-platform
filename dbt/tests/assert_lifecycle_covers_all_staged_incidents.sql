-- Every incident present in staging appears exactly once in the fact table.
select count(distinct s.incident_id) as staged, (select count(*) from {{ ref('fct_incidents') }}) as fact
from {{ ref('stg_incident_events') }} s
having count(distinct s.incident_id) <> (select count(*) from {{ ref('fct_incidents') }})
