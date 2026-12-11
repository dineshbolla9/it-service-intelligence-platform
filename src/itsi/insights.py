"""Evidence-based recommendations computed from the warehouse.

Every number in the generated report is queried from `marts.*` at run time;
nothing is hard-coded. Findings are associations in historical data, not
causal effects, and the report says so.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

import duckdb

from itsi.config import Settings
from itsi.pipeline import headline_kpis

log = logging.getLogger(__name__)


@dataclass
class Finding:
    title: str
    evidence: list[str]
    recommendation: str
    metrics: dict = field(default_factory=dict)


def _segment(con: duckdb.DuckDBPyConnection, flag_sql: str) -> dict:
    row = (
        con.execute(
            f"""
        select
            count(*) filter (where {flag_sql})                                         as n_in,
            count(*) filter (where not ({flag_sql}))                                   as n_out,
            avg(cast(sla_met as integer)) filter (where {flag_sql})                    as sla_in,
            avg(cast(sla_met as integer)) filter (where not ({flag_sql}))              as sla_out,
            median(resolution_hours) filter (where {flag_sql})                         as mttr_in,
            median(resolution_hours) filter (where not ({flag_sql}))                   as mttr_out,
            count(*) filter (where {flag_sql} and not sla_met)                         as breaches_in,
            count(*) filter (where not sla_met)                                        as breaches_total
        from marts.fct_incidents where is_resolved
        """
        )
        .fetchdf()
        .iloc[0]
    )
    return {k: (float(v) if v is not None else None) for k, v in row.to_dict().items()}


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def compute_findings(con: duckdb.DuckDBPyConnection) -> tuple[dict, list[Finding], list[str]]:
    kpis = headline_kpis(con)
    findings: list[Finding] = []

    # 1. Routing accuracy: reassignment
    s = _segment(con, "was_reassigned")
    by_count = con.execute(
        """select least(reassignment_count, 5) as reassignments, count(*) as n,
                  avg(cast(sla_met as integer)) as sla
           from marts.fct_incidents where is_resolved group by 1 order by 1"""
    ).fetchdf()
    gradient = ", ".join(f"{int(r.reassignments)}{'+' if r.reassignments == 5 else ''}: {_pct(r.sla)}" for r in by_count.itertuples())
    upper_bound = s["n_in"] * max(s["sla_out"] - s["sla_in"], 0)
    findings.append(
        Finding(
            title="Improve first-time routing to reduce reassignments",
            evidence=[
                f"{_pct(s['n_in'] / (s['n_in'] + s['n_out']))} of resolved incidents ({int(s['n_in']):,}) were reassigned at least once.",
                f"SLA compliance is {_pct(s['sla_in'])} for reassigned incidents vs {_pct(s['sla_out'])} for incidents resolved by the first group; "
                f"median resolution time {s['mttr_in']:.1f} h vs {s['mttr_out']:.1f} h.",
                f"SLA compliance falls with every additional reassignment (reassignments: compliance) - {gradient}.",
                f"Reassigned incidents account for {_pct(s['breaches_in'] / s['breaches_total'])} of all SLA breaches.",
            ],
            recommendation=(
                "Review the routing rules and categorisation at logging time for the categories with the highest reassignment "
                "rates, and consider decision-support triage (see the companion ticket-classification project). "
                f"If reassigned incidents met SLA at the same rate as the rest, up to about {upper_bound:,.0f} more incidents "
                "would have met SLA - an upper bound, because reassigned incidents are also more complex."
            ),
            metrics=s,
        )
    )

    # 2. Waiting on users / vendors
    s = _segment(con, "was_ever_awaiting")
    findings.append(
        Finding(
            title="Manage 'Awaiting' states: reminders, pause rules and closure policy",
            evidence=[
                f"{int(s['n_in']):,} incidents ({_pct(s['n_in'] / (s['n_in'] + s['n_out']))}) entered an 'Awaiting' state "
                "(user info, vendor, problem or evidence).",
                f"Their SLA compliance is {_pct(s['sla_in'])} vs {_pct(s['sla_out'])}, and median resolution time is "
                f"{s['mttr_in']:.1f} h vs {s['mttr_out']:.1f} h.",
                f"They account for {_pct(s['breaches_in'] / s['breaches_total'])} of all SLA breaches.",
            ],
            recommendation=(
                "Confirm whether the SLA clock pauses while an incident awaits the user; if it does not, SLA reporting "
                "penalises the desk for customer delay. Introduce automated reminders and a documented auto-resolve rule "
                "for incidents awaiting user information beyond an agreed period."
            ),
            metrics=s,
        )
    )

    # 3. High-priority SLA performance
    pr = con.execute(
        """select priority_label, priority_code, count(*) as n, avg(cast(sla_met as integer)) as sla,
                  median(resolution_hours) as mttr
           from marts.fct_incidents where is_resolved group by 1, 2 order by 2"""
    ).fetchdf()
    hi = pr[pr.priority_code <= 2]
    rest = pr[pr.priority_code > 2]
    hi_n, hi_sla = hi.n.sum(), (hi.n * hi.sla).sum() / hi.n.sum()
    rest_sla = (rest.n * rest.sla).sum() / rest.n.sum()
    per_priority = "; ".join(f"{r.priority_label}: {int(r.n):,} incidents, {_pct(r.sla)} SLA, median {r.mttr:.1f} h" for r in pr.itertuples())
    findings.append(
        Finding(
            title="Review the Critical/High priority SLA targets and escalation path",
            evidence=[
                f"Critical and High incidents ({int(hi_n):,}) met SLA {_pct(hi_sla)} of the time vs {_pct(rest_sla)} for Moderate/Low.",
                f"By priority - {per_priority}.",
                "Near-zero compliance at the top priorities suggests targets that are unachievable with the current "
                "process, or an SLA definition that is not being measured as intended.",
            ],
            recommendation=(
                "Validate how 'made_sla' is calculated for P1/P2 with the ITSM tool owner, then either recalibrate the "
                "targets or introduce a dedicated major-incident escalation path with on-call ownership. Track P1/P2 "
                "compliance as a separate executive KPI rather than letting the Moderate volume hide it."
            ),
            metrics={"high_priority_incidents": int(hi_n), "high_priority_sla": float(hi_sla), "other_sla": float(rest_sla)},
        )
    )

    # Data caveats derived from the data itself
    cov = (
        con.execute(
            """select count(*) filter (where opened_at >= '2016-03-01' and opened_at < '2016-06-01') * 1.0 / count(*) as core_share,
                  count(*) filter (where resolved_at_imputed) as imputed,
                  min(opened_at) as first_opened, max(opened_at) as last_opened
           from marts.fct_incidents"""
        )
        .fetchdf()
        .iloc[0]
    )
    caveats = [
        f"{_pct(cov.core_share)} of incidents were opened between March and May 2016; months outside that window contain "
        "only a few incidents and long-running tails, so monthly trends outside it are not representative.",
        "Every incident in the extract is closed, so the open backlog at the end of the extract is zero by construction; "
        "backlog analysis is therefore historical (end-of-day backlog over time).",
        f"{int(cov.imputed):,} closed incidents had no resolved_at timestamp; closed_at was used instead.",
        "Categories, groups and people are anonymised in the source (e.g. 'Category 42'), so recommendations are framed at process level.",
        "Findings are associations in historical data, not causal estimates.",
    ]
    return kpis, findings, caveats


def render_markdown(kpis: dict, findings: list[Finding], caveats: list[str]) -> str:
    lines = [
        "# Service desk recommendations",
        "",
        "_Generated by `itsi insights` from the dbt marts. All figures are computed from the UCI #498 incident "
        "event log; regenerate after each pipeline run._",
        "",
        "## Headline KPIs",
        "",
        "| KPI | Value |",
        "|---|---|",
        f"| Total incidents | {int(kpis['total_incidents']):,} |",
        f"| Resolved incidents | {int(kpis['resolved_incidents']):,} |",
        f"| Open backlog at end of extract | {int(kpis['open_incidents']):,} |",
        f"| SLA compliance | {_pct(kpis['sla_compliance_rate'])} |",
        f"| Median time to resolution | {kpis['mttr_hours_median']:.1f} h |",
        f"| Mean time to resolution | {kpis['mttr_hours_mean']:.1f} h |",
        f"| Median time to first response | {kpis['first_response_hours_median']:.2f} h |",
        f"| Reassignment rate | {_pct(kpis['reassignment_rate'])} |",
        f"| Reopen rate | {_pct(kpis['reopen_rate'])} |",
        f"| Data as of | {kpis['data_as_of']} |",
        "",
        "## Recommendations",
        "",
    ]
    for i, f in enumerate(findings, 1):
        lines += [f"### {i}. {f.title}", "", "**Evidence**", ""]
        lines += [f"- {e}" for e in f.evidence]
        lines += ["", f"**Recommendation.** {f.recommendation}", ""]
    lines += ["## Caveats", ""] + [f"- {c}" for c in caveats] + [""]
    return "\n".join(lines)


def write_insights(settings: Settings) -> Path:
    with duckdb.connect(str(settings.db_path), read_only=True) as con:
        kpis, findings, caveats = compute_findings(con)
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    md_path = settings.reports_dir / "insights.md"
    md_path.write_text(render_markdown(kpis, findings, caveats), encoding="utf-8")
    payload = {"kpis": kpis, "findings": [asdict(f) for f in findings], "caveats": caveats}
    (settings.reports_dir / "insights.json").write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    log.info("insights written", extra={"path": str(md_path)})
    return md_path
