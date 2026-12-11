# Data dictionary

## Source: UCI #498 incident event log

Each row is the state of an incident after one update in a ServiceNow instance
(audit log). Missing values are encoded as `?`. Identifiers (callers, groups,
categories, people) are anonymised by the dataset authors. Timestamps use
`dd/mm/yyyy hh:mm`.

| Column | Type | Notes |
|---|---|---|
| number | text | Incident id, `INC` + 7 digits |
| incident_state | text | New, Active, Awaiting User Info/Vendor/Problem/Evidence, Resolved, Closed (5 rows contain `-100` and are quarantined) |
| active | bool | |
| reassignment_count, reopen_count, sys_mod_count | int | Counters at the time of the update |
| made_sla | bool | Whether the incident met its SLA |
| opened_at, sys_created_at, sys_updated_at, resolved_at, closed_at | timestamp | |
| contact_type | text | Phone (99%), Self service, Email, IVR, Direct opening |
| category, subcategory, u_symptom, location, cmdb_ci | text | Anonymised |
| impact, urgency, priority | text | `1 - High` … / `1 - Critical` … `4 - Low` |
| assignment_group, assigned_to | text | Anonymised team / person |
| knowledge | bool | Knowledge base article used |
| u_priority_confirmation | bool | Priority confirmed by the agent |
| problem_id, rfc, vendor, caused_by | text | Mostly empty (> 98%) |
| closed_code, resolved_by | text | |

## Warehouse

### `marts.fct_incidents` (one row per incident)

| Column | Description |
|---|---|
| incident_id | Source `number` |
| final_state, is_resolved, is_open | From the latest event |
| opened_at / opened_date | |
| first_response_at, first_response_hours | First non-`New` event (proxy) |
| resolved_at / resolved_date, resolved_at_imputed | `closed_at` used when `resolved_at` missing |
| resolution_hours, resolution_band | Duration and banding (< 4 h … > 30 days) |
| open_age_days | Age at `data_as_of` for open incidents |
| priority_code, priority_label, initial_priority_code, priority_changed | |
| impact_code, urgency_code, category, subcategory, assignment_group, assigned_to, contact_type | Final classification |
| sla_met | Final `made_sla` |
| reassignment_count, was_reassigned, reopen_count, was_reopened | |
| used_knowledge_base, linked_to_problem, was_ever_awaiting, event_count, closed_code | |
| data_as_of | Last event timestamp in the extract |

### Other marts

| Table | Grain | Content |
|---|---|---|
| `dim_date` | day | Calendar attributes for the incident period |
| `mart_backlog_daily` | day | Open backlog at end of day, high-priority backlog, ageing buckets |
| `mart_kpi_period` | (week \| month, period_start) | Opened, resolved, SLA, MTTR mean/median/P90, first response, reopen and reassignment rates, end-of-period backlog |
| `mart_team_performance` | assignment group | Volume, SLA, MTTR, first response, reassignments, reopen rate |
| `mart_priority_category` | priority × category | Volume, SLA, MTTR, reassignment rate |

### Operational tables

| Table | Content |
|---|---|
| `raw.incident_events` | Validated events + lineage columns |
| `raw.quarantine_events` | Rejected rows (original values as JSON), reasons, source row |
| `meta.load_log` | One row per file per run with counts and status |
