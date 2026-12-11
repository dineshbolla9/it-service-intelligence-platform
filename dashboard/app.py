"""IT Service Intelligence dashboard (Streamlit).

Run:  streamlit run dashboard/app.py
Reads the DuckDB warehouse built by `itsi run` in read-only mode.
"""

from __future__ import annotations

import json

import duckdb
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from itsi import dashboard_data as q
from itsi.config import Settings

SETTINGS = Settings.from_env()

# Validated categorical order (blue, orange, aqua) and a single-hue blue ramp for magnitude.
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
BLUE_RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"

st.set_page_config(page_title="IT Service Intelligence", layout="wide")
st.markdown(
    """
    <style>
      .block-container {padding-top: 1.6rem;}
      [data-testid="stMetricValue"] {font-size: 1.6rem;}
      [data-testid="stMetricLabel"] p {color: #666666;}
    </style>
    """,
    unsafe_allow_html=True,
)


def get_connection() -> duckdb.DuckDBPyConnection:
    """Open a read-only connection for this script run.

    Not cached on purpose: DuckDB allows one writer process, so holding a
    connection open across runs would block `itsi run` from refreshing the
    warehouse. The connection is released when the run's namespace is discarded.
    """
    return duckdb.connect(str(SETTINGS.db_path), read_only=True)


def style(fig: go.Figure, height: int = 340, y_title: str = "", y_format: str | None = None) -> go.Figure:
    fig.update_layout(
        template="simple_white",
        height=height,
        margin={"l": 10, "r": 10, "t": 30, "b": 10},
        font={"color": TEXT, "size": 13},
        legend={"orientation": "h", "y": 1.08, "x": 0, "title": None},
        hovermode="x unified",
    )
    fig.update_xaxes(showgrid=False, linecolor=GRID, ticks="")
    fig.update_yaxes(showgrid=True, gridcolor=GRID, linecolor=GRID, ticks="", title=y_title, tickformat=y_format)
    return fig


def line(df: pd.DataFrame, x: str, series: list[tuple[str, str, str]], **kw) -> go.Figure:
    fig = go.Figure()
    for col, name, color in series:
        fig.add_trace(go.Scatter(x=df[x], y=df[col], name=name, mode="lines", line={"color": color, "width": 2}, connectgaps=False))
    if len(series) == 1:
        fig.update_layout(showlegend=False)
    return style(fig, **kw)


def hbar(df: pd.DataFrame, x: str, y: str, color: str = BLUE, text_fmt: str = "{:.0%}", **kw) -> go.Figure:
    fig = go.Figure(
        go.Bar(
            x=df[x],
            y=df[y].astype(str),
            orientation="h",
            marker={"color": color, "cornerradius": 4},
            text=[text_fmt.format(v) if pd.notna(v) else "" for v in df[x]],
            textposition="outside",
            cliponaxis=False,
        )
    )
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_layout(hovermode="closest")
    fig = style(fig, **kw)
    if "%" in text_fmt:
        fig.update_xaxes(tickformat=".0%")
    return fig


def table_toggle(df: pd.DataFrame, label: str = "Show data table") -> None:
    with st.expander(label):
        st.dataframe(df, use_container_width=True, hide_index=True)


def pct(x: float | None) -> str:
    return "–" if x is None or pd.isna(x) else f"{x:.1%}"


def hours(x: float | None) -> str:
    if x is None or pd.isna(x):
        return "–"
    return f"{x * 60:.0f} min" if x < 1 else f"{x:,.1f} h"


if not SETTINGS.db_path.exists():
    st.error(f"Warehouse not found at `{SETTINGS.db_path}`. Run `itsi run` first (see README).")
    st.stop()

con = get_connection()
opts = q.filter_options(con)

# ---------------------------------------------------------------- sidebar filters
with st.sidebar:
    st.header("Filters")
    lo, hi = opts["date_range"]
    date_range = st.date_input("Opened between", value=(lo, hi), min_value=lo, max_value=hi)
    priorities = st.multiselect("Priority", opts["priority_label"])
    categories = st.multiselect("Category", opts["category"])
    groups = st.multiselect("Assignment group", opts["assignment_group"])
    contact_types = st.multiselect("Contact type", opts["contact_type"])
    st.caption("Filters apply to every tab. Dates filter on the incident opened date.")

start, end = date_range if isinstance(date_range, tuple | list) and len(date_range) == 2 else (lo, hi)
filters = q.Filters(start, end, tuple(priorities), tuple(categories), tuple(groups), tuple(contact_types))

k = q.kpis(con, filters)

st.title("IT Service Intelligence")
st.caption(
    f"UCI #498 ServiceNow incident event log (CC BY 4.0) · data as of {k['data_as_of']:%d %b %Y} · "
    "98% of incidents were opened Mar–May 2016; groups and categories are anonymised in the source."
)

if not k["total_incidents"]:
    st.warning("No incidents match the current filters.")
    st.stop()

cols = st.columns(6)
cols[0].metric("Incidents", f"{int(k['total_incidents']):,}")
cols[1].metric("Resolved", f"{int(k['resolved_incidents']):,}")
cols[2].metric("SLA compliance", pct(k["sla_compliance_rate"]))
cols[3].metric("Median resolve time", hours(k["mttr_hours_median"]))
cols[4].metric("Median 1st response", hours(k["first_response_hours_median"]))
cols[5].metric("Reassigned", pct(k["reassignment_rate"]))

tabs = st.tabs(["Executive overview", "SLA performance", "Resolution", "Backlog", "Priority & category", "Teams", "Pipeline & data quality"])

# ---------------------------------------------------------------- executive overview
with tabs[0]:
    weekly = q.trend(con, filters, "week")
    left, right = st.columns(2)
    with left:
        st.subheader("Incidents opened and resolved per week")
        st.plotly_chart(
            line(weekly, "period", [("opened", "Opened", BLUE), ("resolved", "Resolved", ORANGE)], y_title="Incidents"), use_container_width=True
        )
    with right:
        st.subheader("SLA compliance of incidents resolved per week")
        core = weekly.assign(sla_compliance=weekly["sla_compliance"].where(weekly["resolved"] >= 20))
        st.plotly_chart(line(core, "period", [("sla_compliance", "SLA compliance", BLUE)], y_format=".0%"), use_container_width=True)
        st.caption("Weeks with fewer than 20 resolutions are left as gaps to avoid misleading rates.")
    table_toggle(weekly)

    insights_path = SETTINGS.reports_dir / "insights.json"
    if insights_path.exists():
        st.subheader("Recommendations (all incidents, unfiltered)")
        payload = json.loads(insights_path.read_text())
        for i, f in enumerate(payload["findings"], 1):
            with st.expander(f"{i}. {f['title']}", expanded=i == 1):
                for e in f["evidence"]:
                    st.markdown(f"- {e}")
                st.markdown(f"**Recommendation.** {f['recommendation']}")

# ---------------------------------------------------------------- SLA
with tabs[1]:
    left, right = st.columns(2)
    with left:
        st.subheader("SLA compliance by priority")
        d = q.sla_by(con, filters, "priority_label")
        order = {"Critical": 0, "High": 1, "Moderate": 2, "Low": 3}
        d = d.sort_values("segment", key=lambda s: s.map(order))
        st.plotly_chart(hbar(d, "sla_compliance", "segment", height=260), use_container_width=True)
        table_toggle(d)
    with right:
        st.subheader("SLA compliance by number of reassignments")
        d = q.sla_by(con, filters, "reassignment_bucket").sort_values("segment")
        st.plotly_chart(hbar(d, "sla_compliance", "segment", height=260), use_container_width=True)
        table_toggle(d)
    st.subheader("SLA breaches by category (top 12)")
    d = q.sla_by(con, filters, "category").sort_values("sla_breaches", ascending=False).head(12)
    st.plotly_chart(hbar(d, "sla_breaches", "segment", color=ORANGE, text_fmt="{:,.0f}", height=380), use_container_width=True)
    table_toggle(d)

# ---------------------------------------------------------------- resolution
with tabs[2]:
    left, right = st.columns(2)
    with left:
        st.subheader("Incidents by time to resolution")
        d = q.resolution_distribution(con, filters)
        d["band"] = d["resolution_band"].str.replace(r"^\d\. ", "", regex=True)
        fig = go.Figure(
            go.Bar(
                x=d["band"],
                y=d["incidents"],
                marker={"color": BLUE, "cornerradius": 4},
                text=[f"{v:,}" for v in d["incidents"]],
                textposition="outside",
                cliponaxis=False,
            )
        )
        fig.update_layout(hovermode="closest")
        st.plotly_chart(style(fig, y_title="Incidents"), use_container_width=True)
        table_toggle(d[["band", "incidents"]])
    with right:
        st.subheader("Median hours to resolve, by week resolved")
        weekly = q.trend(con, filters, "week")
        core = weekly.assign(mttr_median=weekly["mttr_median"].where(weekly["resolved"] >= 20))
        st.plotly_chart(line(core, "period", [("mttr_median", "Median hours", BLUE)], y_title="Hours"), use_container_width=True)
        st.caption(
            "Weeks with fewer than 20 resolutions are left as gaps. Median is used because resolution times are heavily right-skewed "
            f"(mean {hours(k['mttr_hours_mean'])} vs median {hours(k['mttr_hours_median'])})."
        )

# ---------------------------------------------------------------- backlog
with tabs[3]:
    st.subheader("Open backlog at end of day")
    d = q.backlog_daily(con, filters)
    st.plotly_chart(
        line(
            d,
            "date_day",
            [("open_backlog", "Open backlog", BLUE), ("aged_over_30_days", "Open > 30 days", ORANGE)],
            y_title="Open incidents",
            height=380,
        ),
        use_container_width=True,
    )
    st.caption(
        "Every incident in this extract was eventually closed, so the backlog reaches zero at the end of the "
        "data; the chart shows how much work was open on each historical day."
    )
    table_toggle(d)

# ---------------------------------------------------------------- priority & category
with tabs[4]:
    st.subheader("Incidents by priority and category (top 12 categories)")
    d = q.priority_category_matrix(con, filters)
    if d.empty:
        st.info("No data for the current filters.")
    else:
        pivot = d.pivot_table(index="priority_label", columns="category", values="incidents", aggfunc="sum")
        pivot = pivot.reindex([p for p in ["Critical", "High", "Moderate", "Low"] if p in pivot.index])
        pivot = pivot[pivot.sum().sort_values(ascending=False).index]
        fig = go.Figure(
            go.Heatmap(
                z=pivot.values,
                x=pivot.columns,
                y=pivot.index,
                colorscale=BLUE_RAMP,
                xgap=2,
                ygap=2,
                text=[["" if pd.isna(v) else f"{int(v):,}" for v in row] for row in pivot.values],
                texttemplate="%{text}",
                hovertemplate="%{y} · %{x}<br>%{z:,} incidents<extra></extra>",
                colorbar={"title": "Incidents"},
            )
        )
        fig.update_layout(hovermode="closest")
        fig = style(fig, height=320)
        fig.update_yaxes(autorange="reversed", showgrid=False)
        st.plotly_chart(fig, use_container_width=True)
        st.caption("Linear colour scale; empty cells have no incidents. Moderate priority dominates volume in this dataset.")
        table_toggle(d)

# ---------------------------------------------------------------- teams
with tabs[5]:
    st.subheader("Team performance (groups with at least 50 incidents)")
    d = q.team_table(con, filters)
    st.dataframe(
        d,
        use_container_width=True,
        hide_index=True,
        column_config={
            "sla_compliance": st.column_config.ProgressColumn("SLA compliance", format="percent", min_value=0, max_value=1),
            "mttr_median_hours": st.column_config.NumberColumn("Median hours to resolve", format="%.1f"),
            "first_response_median_hours": st.column_config.NumberColumn("Median first response (h)", format="%.2f"),
            "avg_reassignments": st.column_config.NumberColumn("Avg reassignments", format="%.2f"),
            "reopen_rate": st.column_config.NumberColumn("Reopen rate", format="percent"),
        },
    )

# ---------------------------------------------------------------- pipeline
with tabs[6]:
    loads, quarantine = q.pipeline_health(con)
    st.subheader("Load history (meta.load_log)")
    st.dataframe(loads, use_container_width=True, hide_index=True)
    st.subheader("Quarantined rows (raw.quarantine_events)")
    st.dataframe(quarantine, use_container_width=True, hide_index=True)
    st.caption(
        "Rows that fail the source contract are never loaded into the warehouse; they are kept with the reason and source row number for follow-up."
    )
