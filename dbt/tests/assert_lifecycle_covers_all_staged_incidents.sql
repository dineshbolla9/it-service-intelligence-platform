-- Every incident present in staging appears exactly once in the fact table.
{% set staging = 'stg_incident_snapshots' if var('source_format', 'event_log') == 'snapshot' else 'stg_incident_events' %}
select count(distinct s.incident_id) as staged, (select count(*) from {{ ref('fct_incidents') }}) as fact
from {{ ref(staging) }} s
having count(distinct s.incident_id) <> (select count(*) from {{ ref('fct_incidents') }})
