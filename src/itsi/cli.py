"""Command-line entry point: `itsi <command>`."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from itsi.config import Settings
from itsi.logging_setup import configure_logging

log = logging.getLogger("itsi")


def _cmd_download(s: Settings, a: argparse.Namespace) -> None:
    from itsi.download import download_dataset

    download_dataset(s.raw_dir, force=a.force)


def _cmd_split(s: Settings, a: argparse.Namespace) -> None:
    from itsi.download import CSV_NAME
    from itsi.ingest import split_into_batches

    split_into_batches(s.raw_dir / CSV_NAME, s.batch_dir)


def _cmd_ingest(s: Settings, a: argparse.Namespace) -> None:
    from itsi.download import CSV_NAME
    from itsi.ingest import ingest_paths

    paths = [Path(p) for p in a.paths] or [s.raw_dir / CSV_NAME]
    results = ingest_paths(s.db_path, paths, force=a.force)
    for r in results:
        print(
            f"{r.status:8} {r.source_file}: read={r.rows_read} loaded={r.rows_loaded} quarantined={r.rows_quarantined} duplicate={r.rows_duplicate}"
        )


def _cmd_transform(s: Settings, a: argparse.Namespace) -> None:
    from itsi.pipeline import run_dbt

    run_dbt(s, "build", ["--full-refresh"] if a.full_refresh else None)


def _cmd_export(s: Settings, a: argparse.Namespace) -> None:
    from itsi.pipeline import export_headline_kpis, export_marts

    if a.kpi_summary is not None:
        print(export_headline_kpis(s, a.kpi_summary))
        return

    for path in export_marts(s, a.format):
        print(path)


def _cmd_insights(s: Settings, a: argparse.Namespace) -> None:
    from itsi.insights import write_insights

    print(write_insights(s))


def _cmd_run(s: Settings, a: argparse.Namespace) -> None:
    """Full pipeline: download -> ingest -> dbt build -> export -> insights."""
    a.force = False
    a.paths = []
    a.full_refresh = False
    a.format = "parquet"
    a.kpi_summary = None
    for step in (_cmd_download, _cmd_ingest, _cmd_transform, _cmd_export, _cmd_insights):
        step(s, a)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="itsi", description="IT Service Intelligence Platform pipeline")
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("download", help="download and verify the UCI incident event log")
    d.add_argument("--force", action="store_true")
    d.set_defaults(func=_cmd_download)

    sub.add_parser("split", help="split the extract into monthly batch files").set_defaults(func=_cmd_split)

    i = sub.add_parser("ingest", help="validate and load CSV/Parquet/JSON files or folders")
    i.add_argument("paths", nargs="*", help="files or folders (default: the downloaded extract)")
    i.add_argument("--force", action="store_true", help="reload files even if already loaded")
    i.set_defaults(func=_cmd_ingest)

    t = sub.add_parser("transform", help="run dbt build (models + tests)")
    t.add_argument("--full-refresh", action="store_true")
    t.set_defaults(func=_cmd_transform)

    e = sub.add_parser("export", help="export marts for Power BI")
    mode = e.add_mutually_exclusive_group()
    mode.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    mode.add_argument("--kpi-summary", type=Path, metavar="PATH", help="write headline KPIs to a new CSV file")
    e.set_defaults(func=_cmd_export)

    sub.add_parser("insights", help="compute evidence-based recommendations").set_defaults(func=_cmd_insights)
    sub.add_parser("run", help="run the full pipeline end to end").set_defaults(func=_cmd_run)
    return p


def main(argv: list[str] | None = None) -> int:
    settings = Settings.from_env()
    configure_logging(settings.log_level, settings.log_format)
    args = build_parser().parse_args(argv)
    try:
        args.func(settings, args)
    except Exception as exc:  # top-level boundary: log and return a non-zero exit code
        log.error("command %s failed: %s", args.command, exc, extra={"command": args.command})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
