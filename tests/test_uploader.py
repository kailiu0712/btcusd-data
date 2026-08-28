import json
import shutil
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from coinbase_collector.config import CollectorConfig
from coinbase_collector.models import rows_to_table
from coinbase_collector.uploader import GoogleDriveUploader


def make_config(tmp_path: Path) -> CollectorConfig:
    root = tmp_path / "collector"
    drive = root / "Google_drive_data_storage"
    return CollectorConfig(collector_root=root, google_drive_destination=drive)


def write_ready_pair(config: CollectorConfig) -> tuple[Path, Path]:
    ready_dir = config.parquet_ready_root / "BTC-USD"
    ready_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = ready_dir / "BTC-USD_2026-08-28_l2.parquet"
    meta_path = ready_dir / "BTC-USD_2026-08-28_l2.meta.json"
    table = rows_to_table(
        [
            {
                "symbol": "BTC-USD",
                "received_at_ns": 1,
                "exchange_timestamp": None,
                "event_timestamp": 1,
                "event_type": "snapshot",
                "side": "buy",
                "price": 100.0,
                "qty": 1.0,
                "session_id": "s1",
                "message_index": 1,
                "change_index": 0,
            }
        ]
    )
    pq.write_table(table, parquet_path, compression="zstd")
    meta_path.write_text(
        json.dumps({"date": "2026-08-28", "symbol": "BTC-USD", "upload_status": "pending"}),
        encoding="utf-8",
    )
    return parquet_path, meta_path


def test_upload_success_verifies_and_preserves_local(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    uploader = GoogleDriveUploader(config)
    parquet_path, meta_path = write_ready_pair(config)
    destination = uploader.upload_artifact_pair(parquet_path, meta_path)
    assert destination.exists()
    assert (destination.parent / meta_path.name).exists()
    assert parquet_path.exists()
    assert (config.parquet_uploaded_root / "BTC-USD" / parquet_path.name).exists()


def test_failed_copy_keeps_local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = make_config(tmp_path)
    uploader = GoogleDriveUploader(config)
    parquet_path, meta_path = write_ready_pair(config)

    def fail_copy(*args, **kwargs):
        raise OSError("copy failed")

    monkeypatch.setattr(shutil, "copy2", fail_copy)
    with pytest.raises(OSError):
        uploader.upload_artifact_pair(parquet_path, meta_path)
    assert parquet_path.exists()
    assert meta_path.exists()


def test_only_finalized_files_uploaded(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    uploader = GoogleDriveUploader(config)
    parquet_path, meta_path = write_ready_pair(config)
    bad_parquet = parquet_path.with_suffix(".parquet.tmp")
    bad_parquet.write_bytes(parquet_path.read_bytes())
    with pytest.raises(ValueError):
        uploader.upload_artifact_pair(bad_parquet, meta_path)
