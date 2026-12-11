"""Product settings (prefix ITSI_), on top of the shared core settings (prefix APP_)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from itsi.config import PROJECT_ROOT


@dataclass(frozen=True)
class ServiceSettings:
    data_dir: Path
    max_upload_mb: int = 50
    run_worker: bool = True
    worker_poll_seconds: float = 2.0
    sample_dataset_path: Path | None = None  # optional: the public UCI extract for a sample workspace

    @classmethod
    def from_env(cls) -> ServiceSettings:
        data_dir = Path(os.getenv("ITSI_DATA_DIR", str(PROJECT_ROOT / "data" / "tenants"))).expanduser()
        sample = os.getenv("ITSI_SAMPLE_DATASET_PATH")
        default_sample = PROJECT_ROOT / "data" / "raw" / "incident_event_log.csv"
        return cls(
            data_dir=data_dir if data_dir.is_absolute() else PROJECT_ROOT / data_dir,
            max_upload_mb=int(os.getenv("ITSI_MAX_UPLOAD_MB", "50")),
            run_worker=os.getenv("ITSI_RUN_WORKER", "true").lower() in {"1", "true", "yes"},
            worker_poll_seconds=float(os.getenv("ITSI_WORKER_POLL_SECONDS", "2")),
            sample_dataset_path=Path(sample) if sample else (default_sample if default_sample.exists() else None),
        )
