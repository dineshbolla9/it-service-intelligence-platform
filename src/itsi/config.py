"""Runtime configuration.

All settings come from environment variables (optionally loaded from a local
`.env` file) with safe defaults relative to the project root. No secrets are
required by this project.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(PROJECT_ROOT / ".env", override=False)


def _path(env_name: str, default: Path) -> Path:
    value = os.getenv(env_name)
    path = Path(value).expanduser() if value else default
    return path if path.is_absolute() else (PROJECT_ROOT / path)


@dataclass(frozen=True)
class Settings:
    """Resolved paths and options used by the pipeline and dashboard."""

    db_path: Path
    raw_dir: Path
    batch_dir: Path
    export_dir: Path
    reports_dir: Path
    dbt_dir: Path
    log_level: str
    log_format: str

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            db_path=_path("ITSI_DB_PATH", PROJECT_ROOT / "data" / "warehouse" / "itsi.duckdb"),
            raw_dir=_path("ITSI_RAW_DIR", PROJECT_ROOT / "data" / "raw"),
            batch_dir=_path("ITSI_BATCH_DIR", PROJECT_ROOT / "data" / "batches"),
            export_dir=_path("ITSI_EXPORT_DIR", PROJECT_ROOT / "data" / "exports"),
            reports_dir=_path("ITSI_REPORTS_DIR", PROJECT_ROOT / "reports"),
            dbt_dir=PROJECT_ROOT / "dbt",
            log_level=os.getenv("ITSI_LOG_LEVEL", "INFO").upper(),
            log_format=os.getenv("ITSI_LOG_FORMAT", "json").lower(),
        )
