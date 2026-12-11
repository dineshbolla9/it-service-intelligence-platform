-- No incident may be resolved before it was opened (also enforced at ingestion).
select incident_id, opened_at, resolved_at
from {{ ref('fct_incidents') }}
where resolved_at < opened_at
