"""Per-workspace file layout and secure removal.

{data_dir}/orgs/{org_id}/{workspace_id}/
    uploads/{upload_id}{ext}   original files, never modified (read-only on disk)
    warehouse.duckdb           current analytics warehouse (readers open it read-only)
    warehouse_next.duckdb      built by the worker, then atomically swapped in
    work/                      dbt compiled output and logs for this workspace
"""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path


class WorkspaceFiles:
    def __init__(self, data_dir: Path, org_id: uuid.UUID, workspace_id: uuid.UUID) -> None:
        self.root = data_dir / "orgs" / str(org_id) / str(workspace_id)

    @property
    def uploads(self) -> Path:
        return self.root / "uploads"

    @property
    def warehouse(self) -> Path:
        return self.root / "warehouse.duckdb"

    @property
    def next_warehouse(self) -> Path:
        return self.root / "warehouse_next.duckdb"

    @property
    def work(self) -> Path:
        return self.root / "work"

    def upload_path(self, stored_name: str) -> Path:
        path = (self.uploads / stored_name).resolve()
        if self.uploads.resolve() not in path.parents:
            raise ValueError("invalid stored file name")
        return path

    def ensure(self) -> None:
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)

    def swap_in_next(self) -> None:
        os.replace(self.next_warehouse, self.warehouse)  # atomic on POSIX; open readers keep the old file

    def purge(self) -> None:
        """Remove every file of the workspace. Backups are purged separately by their retention schedule."""
        if self.root.exists():
            for p in self.root.rglob("*"):
                if p.is_file():
                    p.chmod(0o600)
            shutil.rmtree(self.root)


def org_root(data_dir: Path, org_id: uuid.UUID) -> Path:
    return data_dir / "orgs" / str(org_id)
