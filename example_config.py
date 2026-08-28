from pathlib import Path

from coinbase_collector.config import CollectorConfig


CONFIG = CollectorConfig(
    collector_root=Path(__file__).resolve().parent,
    google_drive_destination=Path(__file__).resolve().parent
    / "Google_drive_data_storage",
    upload_enabled=True,
    retain_raw_days=7,
    rotation_minutes=5,
)
