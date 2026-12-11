# KPI definitions

All KPIs are computed in `dbt/models/marts/` and re-implemented independently in
`src/itsi/reference_kpis.py` (pandas) for reconciliation. Power BI measures in
`powerbi/measures.dax` follow the same definitions.

| KPI | Definition | Grain / notes |
|---|---|---|
| Total incidents | Distinct incidents (`number`) with at least one valid event | |
| Resolved incident | Latest state is `Resolved` or `Closed` | |
| Open backlog (end of day D) | Opened before D+1 and not resolved before D+1 | `mart_backlog_daily`; semi-additive – use the last day of a period |
| Aged backlog | Open backlog items older than 30 days (`aged_backlog_days` dbt var) | |
| Resolution time | `resolved_at − opened_at` in hours. When `resolved_at` is missing on a closed incident (1,556 cases), `closed_at` is used and `resolved_at_imputed = true` | |
| MTTR | Mean *and* median resolution time. **Median is the headline** because the distribution is heavily right-skewed (mean 177 h vs median 26 h) | Attributed to the period the incident was resolved in |
| First response time | Time from `opened_at` to the first audit event whose state is not `New` (the incident was picked up) | Proxy – the source has no explicit first-response timestamp |
| SLA compliance | Share of resolved incidents whose final `made_sla` flag is true | Attributed to the period resolved |
| SLA breaches | Resolved incidents with `made_sla = false` | |
| Reassignment rate | Share of incidents with `reassignment_count > 0` on the latest event | |
| Reopen rate | Share of incidents with `reopen_count > 0` | |
| Priority / category / team | Taken from the **latest** event (the final classification) | `initial_priority_code` and `priority_changed` keep the first value |

## Why "latest event" for attributes

The source is an audit log: each row is the state of the incident after one update.
Final attributes describe how the incident was ultimately classified and who resolved
it, which is what performance reporting needs. Lifecycle timestamps (first response,
first assignment) come from the full history.

## Reconciliation tolerance

Counts and rates must match exactly. Durations match to 0.01 h because dbt stores
`resolution_hours` rounded to two decimals.
