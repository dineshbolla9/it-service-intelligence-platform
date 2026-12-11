-- The ServiceNow event log always carries an SLA flag, so every incident must have one.
-- In snapshot mode SLA can legitimately be unknown (no SLA column and no target for a priority).
select incident_id
from {{ ref('fct_incidents') }}
where sla_met is null
  and {{ 'true' if var('source_format', 'event_log') == 'event_log' else 'false' }}
