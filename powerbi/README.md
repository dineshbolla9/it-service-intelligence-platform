# Power BI implementation

> **Status – honest note.** These assets were written for Power BI Desktop
> (Windows), which cannot run natively on the macOS machine this project was
> developed on. The DAX and Power Query below have **not been executed in Power
> BI**; no `.pbix`/`.pbip` file is included because one could not be built and
> tested here. The same model and KPI definitions are implemented, tested and
> running in the Streamlit dashboard (`dashboard/app.py`), and the expected
> values to check against are listed at the end of this page.

## 1. Produce the data

```bash
itsi run                      # or: itsi export --format parquet  (after a pipeline run)
```

This writes six Parquet files to `data/exports/` (use `--format csv` if you prefer CSV).

## 2. Load with Power Query

1. In Power BI Desktop: **Home → Transform data → Manage Parameters → New**:
   `ExportFolder` (Text) = full path of `data\exports\` *with* a trailing backslash.
2. For each file in `power_query/` (except `ExportFolder.m`): **New Source → Blank Query →
   Advanced Editor**, paste the script, and name the query after the file
   (`fct_incidents`, `dim_date`, …).
3. Check column types (dates as *Date*, timestamps as *Date/Time*, flags as *True/False*).

## 3. Model (star schema)

| From (many) | To (one) | Active | Purpose |
|---|---|---|---|
| `fct_incidents[opened_date]` | `dim_date[date_day]` | Yes | Volumes by opened date |
| `fct_incidents[resolved_date]` | `dim_date[date_day]` | **No** | Resolution/SLA by resolved date via `USERELATIONSHIP` |
| `mart_backlog_daily[date_day]` | `dim_date[date_day]` | Yes | Daily backlog snapshot |

* Mark `dim_date` as a date table (`date_day`).
* `mart_kpi_period`, `mart_team_performance`, `mart_priority_category` are
  pre-aggregated and can be used directly in tables; for slicing prefer measures on `fct_incidents`.
* Hide technical columns (`data_as_of`, `resolved_at_imputed`, `event_count`).

## 4. Measures

Create the measures in [`measures.dax`](measures.dax) in a `_Measures` table.
Backlog measures are semi-additive (last day in context), so they read correctly at month level.

## 5. Report pages (recommended layout)

| Page | Visuals |
|---|---|
| Executive overview | KPI cards: Total Incidents, SLA Compliance %, MTTR Median (h), First Response Median (h), Reassignment Rate; line: Total Incidents and Resolved Incidents (Resolved Date) by week |
| SLA performance | Bar: SLA Compliance % by priority; bar: SLA Compliance % by reassignment count; bar: SLA Breaches by category (Top N = 12) |
| Resolution | Column: incidents by `resolution_band`; line: MTTR Median (h) by week |
| Backlog | Line: Open Backlog and Aged Backlog >30d by `dim_date[date_day]` |
| Priority & category | Matrix: priority × category with conditional formatting on Total Incidents |
| Teams | Table from measures by `assignment_group` with SLA Compliance % data bars |

Slicers (sync across pages): date range on `dim_date[date_day]`, priority, category,
assignment group, contact type.

## 6. Expected values for validation

With no filters, the report should reproduce (from `reports/insights.md`, full dataset):

| Measure | Expected |
|---|---|
| Total Incidents | 24,918 |
| Resolved Incidents | 24,918 |
| SLA Compliance % | 63.4 % |
| MTTR Median (h) | 25.75 |
| MTTR Mean (h) | 177.3 |
| First Response Median (h) | 0.35 |
| Reassignment Rate | 45.6 % |
| Reopen Rate | 1.1 % |
| High Priority SLA Compliance % | 1.0 % |

Note: `MEDIAN` in DAX and `median` in DuckDB both interpolate between the two middle
values for an even count, so medians should match exactly.
