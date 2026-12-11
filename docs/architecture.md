# Architecture

```mermaid
flowchart LR
    subgraph Sources
        A[UCI #498 CSV<br/>141,712 events]
        B[Batch files<br/>CSV / Parquet / JSONL]
    end
    subgraph Ingestion["Python ingestion (src/itsi)"]
        C[Fingerprint file<br/>SHA-256]
        D[Type coercion +<br/>Pandera contract]
        E[De-duplicate on<br/>event key]
    end
    subgraph DuckDB["DuckDB warehouse"]
        F[(raw.incident_events)]
        G[(raw.quarantine_events)]
        H[(meta.load_log)]
        subgraph dbt
            I[staging<br/>stg_incident_events<br/>incremental]
            J[intermediate<br/>int_incident_lifecycle]
            K[marts<br/>fct_incidents, dim_date,<br/>mart_kpi_period, mart_backlog_daily,<br/>mart_team_performance, mart_priority_category]
        end
    end
    subgraph Consumers
        L[Streamlit dashboard]
        M[Parquet/CSV exports<br/>→ Power BI]
        N[insights.md<br/>recommendations]
    end
    A --> C
    B --> C
    C --> D
    D -- valid --> E --> F
    D -- invalid --> G
    C --> H
    F --> I --> J --> K
    K --> L
    K --> M
    K --> N
```

## Layers

| Layer | Responsibility | Key design choice |
|---|---|---|
| Ingestion | Read CSV/Parquet/JSON, validate, load | One transaction per file: a failure leaves no partial data. Re-runs are idempotent (file hash + event key). |
| Raw | Exact validated copy of source plus lineage columns | Primary key `(number, sys_mod_count, sys_updated_at)` enforced by DuckDB. |
| Staging (dbt) | Rename, type, derive codes | Incremental on `_loaded_at`, unique on `event_id`, so only new events are processed. |
| Intermediate (dbt) | One row per incident: final attributes + lifecycle timestamps from history | Window functions over the event log. |
| Marts (dbt) | Star schema fact + date dimension + pre-aggregated KPI marts | Same definitions feed Streamlit and Power BI. |
| Serving | Streamlit (read-only DuckDB connection), Parquet export, Markdown report | Dashboard queries are parameterised and unit-tested. |

## Technology choices

| Need | Choice | Why | Alternatives considered |
|---|---|---|---|
| Warehouse | **DuckDB** | Embedded columnar SQL engine: no server to run, fast analytical queries on a laptop, reads/writes Parquet natively. Fits a 25k-incident dataset and a reproducible portfolio project. | PostgreSQL – production-grade but needs a server and adds setup for no analytical benefit at this scale. The dbt models are standard SQL and would port with small changes. |
| Transformations | **dbt-core 1.11 + dbt-duckdb** | Version-controlled SQL, tests, documentation and lineage graph (`dbt docs`). | Plain SQL scripts – no testing/lineage. dbt 1.12/2.x pulls a compiled parser at install time; 1.11 is the latest pure-Python line. |
| Validation | **Pandera** + custom coercion | Declarative, lazy validation that reports every failing row and rule. | Great Expectations – heavier configuration for a single source contract. |
| Dashboard | **Streamlit + Plotly** | Runs locally and in Docker, testable with `AppTest`. | Power BI (assets provided, but cannot run on macOS), Metabase/Superset (extra server). |
| Orchestration | CLI (`itsi run`) + Make | The pipeline is a short linear chain; a scheduler (Airflow) would add infrastructure without benefit here. The CLI steps map 1:1 to tasks if scheduling is needed later. | Airflow, Dagster |

## Incremental processing and lineage

* `itsi split` writes monthly batch files; loading them one by one (with `itsi transform`
  between loads) produces a fact table identical to one full load – this is asserted by
  `tests/test_ingest.py::test_incremental_batches_match_full_load`.
* Each raw row carries `_source_file`, `_source_sha256`, `_source_row`, `_run_id`,
  `_loaded_at`; staging keeps `source_file`, `source_row` and `load_run_id`.
* `meta.load_log` stores every run (rows read / loaded / quarantined / duplicate, status).
* `dbt docs generate && dbt docs serve --project-dir dbt --profiles-dir dbt` shows
  model-level lineage.
