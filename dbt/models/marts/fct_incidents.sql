-- Incident fact table (one row per incident) with derived service-desk measures.

with lifecycle as (
    select * from {{ ref('int_incident_lifecycle') }}
),

as_of as (
    -- The extract is a historical snapshot, so "now" is the last recorded event.
    select max(last_event_at) as data_as_of from lifecycle
),

enriched as (
    select
        l.*,
        a.data_as_of,
        l.final_state in ('Resolved', 'Closed')                                   as is_resolved,
        -- resolved_at is missing on a small share of closed incidents; fall back to closed_at.
        case when l.final_state in ('Resolved', 'Closed')
             then coalesce(l.resolved_at, l.closed_at) end                          as resolved_at_effective,
        l.resolved_at is null and l.final_state in ('Resolved', 'Closed')          as resolved_at_imputed
    from lifecycle l
    cross join as_of a
)

select
    incident_id,
    final_state,
    is_resolved,
    not is_resolved                                                               as is_open,
    opened_at,
    cast(opened_at as date)                                                       as opened_date,
    first_response_at,
    resolved_at_effective                                                         as resolved_at,
    cast(resolved_at_effective as date)                                           as resolved_date,
    resolved_at_imputed,
    closed_at,
    data_as_of,
    round(date_diff('minute', opened_at, first_response_at) / 60.0, 2)            as first_response_hours,
    round(date_diff('minute', opened_at, resolved_at_effective) / 60.0, 2)        as resolution_hours,
    case when not is_resolved
         then date_diff('day', opened_at, data_as_of) end                         as open_age_days,
    case
        when resolved_at_effective is null then 'Open'
        when date_diff('minute', opened_at, resolved_at_effective) < 4 * 60 then '1. < 4 hours'
        when date_diff('minute', opened_at, resolved_at_effective) < 24 * 60 then '2. 4-24 hours'
        when date_diff('minute', opened_at, resolved_at_effective) < 3 * 24 * 60 then '3. 1-3 days'
        when date_diff('minute', opened_at, resolved_at_effective) < 7 * 24 * 60 then '4. 3-7 days'
        when date_diff('minute', opened_at, resolved_at_effective) < 30 * 24 * 60 then '5. 7-30 days'
        else '6. > 30 days'
    end                                                                           as resolution_band,
    priority_code,
    priority_label,
    initial_priority_code,
    priority_code <> initial_priority_code                                        as priority_changed,
    impact_code,
    urgency_code,
    category,
    subcategory,
    assignment_group,
    assigned_to,
    contact_type,
    made_sla                                                                      as sla_met,
    reassignment_count,
    reassignment_count > 0                                                        as was_reassigned,
    reopen_count,
    reopen_count > 0                                                              as was_reopened,
    used_knowledge_base,
    linked_to_problem,
    was_ever_awaiting,
    event_count,
    closed_code
from enriched
