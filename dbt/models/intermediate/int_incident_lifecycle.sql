-- Collapse the event log to one row per incident.
-- Final attributes come from the latest event; lifecycle timestamps are derived
-- from the full event history.

with events as (

    select
        *,
        row_number() over (partition by incident_id order by event_at desc, sys_mod_count desc) as rn_latest,
        row_number() over (partition by incident_id order by event_at asc, sys_mod_count asc)   as rn_first
    from {{ ref('stg_incident_events') }}

),

latest as (
    select * from events where rn_latest = 1
),

first_event as (
    select incident_id, priority_code as initial_priority_code
    from events where rn_first = 1
),

history as (
    select
        incident_id,
        count(*)                                                        as event_count,
        min(event_at)                                                   as first_event_at,
        max(event_at)                                                   as last_event_at,
        -- First response proxy: first update that moved the incident out of "New".
        min(case when incident_state <> 'New' then event_at end)       as first_response_at,
        min(case when assigned_to is not null then event_at end)        as first_assigned_at,
        max(case when incident_state like 'Awaiting%' then 1 else 0 end) as was_ever_awaiting
    from events
    group by incident_id
)

select
    l.incident_id,
    l.incident_state                as final_state,
    l.opened_at,
    h.first_response_at,
    h.first_assigned_at,
    l.resolved_at,
    l.closed_at,
    h.first_event_at,
    h.last_event_at,
    h.event_count,
    l.priority_code,
    l.priority_label,
    f.initial_priority_code,
    l.impact_code,
    l.urgency_code,
    l.category,
    l.subcategory,
    l.assignment_group,
    l.assigned_to,
    l.contact_type,
    l.made_sla,
    l.reassignment_count,
    l.reopen_count,
    l.used_knowledge_base,
    l.closed_code,
    l.problem_id is not null        as linked_to_problem,
    h.was_ever_awaiting = 1         as was_ever_awaiting
from latest l
join history h using (incident_id)
join first_event f using (incident_id)
