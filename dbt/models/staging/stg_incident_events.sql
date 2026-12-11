{{
    config(
        materialized='incremental',
        unique_key='event_id',
        on_schema_change='fail',
        enabled=(var('source_format', 'event_log') == 'event_log')
    )
}}

-- One row per validated audit-log event. Incremental: only rows loaded since
-- the previous dbt run are processed; `event_id` makes re-processing idempotent.

with source as (

    select * from {{ source('raw', 'incident_events') }}
    {% if is_incremental() %}
    where _loaded_at > (select coalesce(max(loaded_at), timestamp '1900-01-01') from {{ this }})
    {% endif %}

)

select
    md5(number || '|' || cast(sys_mod_count as varchar) || '|' || cast(sys_updated_at as varchar)) as event_id,
    number                                              as incident_id,
    incident_state,
    active                                              as is_active,
    reassignment_count,
    reopen_count,
    sys_mod_count,
    made_sla,
    contact_type,
    coalesce(category, 'Unknown')                       as category,
    coalesce(subcategory, 'Unknown')                    as subcategory,
    coalesce(assignment_group, 'Unassigned')            as assignment_group,
    assigned_to,
    location,
    knowledge                                           as used_knowledge_base,
    u_priority_confirmation                             as priority_confirmed,
    cast(split_part(priority, ' - ', 1) as integer)     as priority_code,
    split_part(priority, ' - ', 2)                      as priority_label,
    cast(split_part(impact, ' - ', 1) as integer)       as impact_code,
    cast(split_part(urgency, ' - ', 1) as integer)      as urgency_code,
    closed_code,
    problem_id,
    opened_at,
    sys_updated_at                                      as event_at,
    resolved_at,
    closed_at,
    _source_file                                        as source_file,
    _source_row                                         as source_row,
    _run_id                                             as load_run_id,
    _loaded_at                                          as loaded_at
from source
