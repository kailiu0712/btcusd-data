from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

from .config import CollectorConfig
from .models import sha256_file


LOGGER = logging.getLogger(__name__)


class GoogleDriveUploader:
    def __init__(self, config: CollectorConfig) -> None:
        self.config = config
        self.config.ensure_directories()

    def upload_artifact_pair(self, parquet_path: Path, metadata_path: Path) -> Path:
        if parquet_path.suffix == ".tmp" or parquet_path.name.endswith(".active"):
            raise ValueError("refusing to upload non-finalized parquet file")
        if metadata_path.suffix == ".tmp" or metadata_path.name.endswith(".active"):
            raise ValueError("refusing to upload non-finalized metadata file")
        date_text = parquet_path.stem.split("_")[1]
        year, month = date_text.split("-")[0], date_text.split("-")[1]
        destination_dir = (
            self.config.google_drive_destination
            / self.config.product_id
            / year
            / month
        )
        destination_dir.mkdir(parents=True, exist_ok=True)
        parquet_dest = destination_dir / parquet_path.name
        meta_dest = destination_dir / metadata_path.name
        self._copy_verified(parquet_path, parquet_dest)
        self._copy_verified(metadata_path, meta_dest)
        uploaded_dir = self.config.parquet_uploaded_root / self.config.product_id
        uploaded_dir.mkdir(parents=True, exist_ok=True)
        if self.config.retain_uploaded_parquet_locally:
            shutil.copy2(parquet_path, uploaded_dir / parquet_path.name)
            shutil.copy2(metadata_path, uploaded_dir / metadata_path.name)
        return parquet_dest

    def upload_pending_ready_pairs(self) -> list[Path]:
        uploaded: list[Path] = []
        ready_dir = self.config.parquet_ready_root / self.config.product_id
        if not ready_dir.exists():
            return uploaded
        for parquet_path in sorted(ready_dir.glob("*.parquet")):
            metadata_path = parquet_path.with_name(
                parquet_path.name.replace(".parquet", ".meta.json")
            )
            if not metadata_path.exists():
                continue
            payload = json.loads(metadata_path.read_text(encoding="utf-8"))
            if payload.get("upload_status") == "uploaded":
                continue
            destination = self.upload_artifact_pair(parquet_path, metadata_path)
            self.update_metadata_upload_status(metadata_path, "uploaded")
            uploaded.append(destination)
        return uploaded

    def _copy_verified(self, source: Path, destination: Path) -> None:
        temp_dest = destination.with_name(destination.name + ".tmp")
        shutil.copy2(source, temp_dest)
        if temp_dest.stat().st_size != source.stat().st_size:
            raise IOError(f"size mismatch while copying {source} to {destination}")
        if source.suffix == ".parquet" and sha256_file(source) != sha256_file(temp_dest):
            raise IOError(f"checksum mismatch while copying {source} to {destination}")
        os.replace(temp_dest, destination)
        LOGGER.info("Uploaded %s to %s", source, destination)

    def update_metadata_upload_status(self, metadata_path: Path, status: str) -> None:
        payload = json.loads(metadata_path.read_text(encoding="utf-8"))
        payload["upload_status"] = status
        metadata_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
