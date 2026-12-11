"""Download the UCI incident event log and verify its checksum."""

from __future__ import annotations

import hashlib
import logging
import shutil
import urllib.request
import zipfile
from pathlib import Path

log = logging.getLogger(__name__)

DATASET_URL = "https://archive.ics.uci.edu/static/public/498/incident+management+process+enriched+event+log.zip"
CSV_NAME = "incident_event_log.csv"
# SHA-256 of incident_event_log.csv as published by UCI (verified 2026-12-11).
CSV_SHA256 = "fd184bbfd62329cfe093e99da2ea7071905f2ead91900b448eb2635870821bef"


def sha256_of(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def download_dataset(raw_dir: Path, force: bool = False) -> Path:
    """Fetch and unpack the dataset into `raw_dir`; return the CSV path."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    csv_path = raw_dir / CSV_NAME
    if csv_path.exists() and not force:
        if sha256_of(csv_path) == CSV_SHA256:
            log.info("dataset already present and verified", extra={"path": str(csv_path)})
            return csv_path
        log.warning("existing file failed checksum; re-downloading", extra={"path": str(csv_path)})

    zip_path = raw_dir / "uci498.zip"
    log.info("downloading dataset", extra={"url": DATASET_URL})
    with urllib.request.urlopen(DATASET_URL, timeout=120) as resp, zip_path.open("wb") as out:
        shutil.copyfileobj(resp, out)

    with zipfile.ZipFile(zip_path) as zf:
        if CSV_NAME not in zf.namelist():
            raise RuntimeError(f"{CSV_NAME} not found in archive: {zf.namelist()}")
        zf.extract(CSV_NAME, raw_dir)

    actual = sha256_of(csv_path)
    if actual != CSV_SHA256:
        raise RuntimeError(f"checksum mismatch for {csv_path}: {actual}")
    log.info("dataset downloaded and verified", extra={"path": str(csv_path)})
    return csv_path
