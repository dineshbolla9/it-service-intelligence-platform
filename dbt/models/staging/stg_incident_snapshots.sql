{{ config(materialized='view', enabled=(var('source_format', 'event_log') == 'snapshot')) }}

-- Latest mapped row per incident across all customer uploads.
-- Later uploads win; within one upload, the most recently updated row wins.

with ranked as (
    select
        *,
        row_number() over (
            partition by incident_id
            order by _loaded_at desc, updated_at desc nulls last, _source_row desc
        ) as rn
    from {{ source('raw', 'incident_snapshots') }}
)

select
    incident_id,
    state                                         as incident_state,
    opened_at,
    resolved_at,
    closed_at,
    first_response_at,
    updated_at,
    priority_code,
    priority_label,
    coalesce(category, 'Unknown')                 as category,
    coalesce(subcategory, 'Unknown')              as subcategory,
    coalesce(assignment_group, 'Unassigned')      as assignment_group,
    assigned_to,
    contact_type,
    closed_code,
    reassignment_count,
    reopen_count,
    sla_met                                       as source_sla_met,
    _source_file                                  as source_file,
    _source_row                                   as source_row,
    _run_id                                       as load_run_id,
    _loaded_at                                    as loaded_at
from ranked
where rn = 1
