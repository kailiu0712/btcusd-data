from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


def discover_default_drive_destination(collector_root: Path) -> Path:
    candidates = [
        path
        for path in collector_root.iterdir()
        if path.is_dir() and "drive" in path.name.lower()
    ]
    if not candidates:
        return collector_root / "Google_drive_data_storage"
    exact = [path for path in candidates if path.name == "Google_drive_data_storage"]
    return (exact or sorted(candidates))[0]


@dataclass(slots=True)
class CollectorConfig:
    collector_root: Path = field(
        default_factory=lambda: Path(__file__).resolve().parents[1]
    )
    websocket_url: str = "wss://ws-feed.exchange.coinbase.com"
    product_id: str = "BTC-USD"
    channels: tuple[str, ...] = ("level2",)
    rotation_minutes: int = 5
    upload_enabled: bool = True
    retain_raw_days: int = 7
    retain_uploaded_parquet_locally: bool = True
    writer_queue_maxsize: int = 10_000
    writer_queue_timeout: float = 5.0
    flush_interval_seconds: float = 1.0
    health_log_interval_seconds: float = 60.0
    ping_interval: float = 20.0
    ping_timeout: float = 20.0
    reconnect_initial_seconds: float = 1.0
    reconnect_max_seconds: float = 30.0
    disk_warning_free_gb: float = 20.0
    disk_critical_free_gb: float = 5.0
    daily_processing_delay_minutes: int = 10
    normalization_batch_rows: int = 100_000
    log_level: str = "INFO"
    collector_version: str = "0.1.0"
    google_drive_destination: Path | None = None

    def __post_init__(self) -> None:
        self.collector_root = Path(self.collector_root)
        if self.google_drive_destination is None:
            self.google_drive_destination = discover_default_drive_destination(
                self.collector_root
            )
        else:
            self.google_drive_destination = Path(self.google_drive_destination)

    @property
    def data_root(self) -> Path:
        return self.collector_root / "data"

    @property
    def raw_active_root(self) -> Path:
        return self.data_root / "raw" / "active"

    @property
    def raw_ready_root(self) -> Path:
        return self.data_root / "raw" / "ready"

    @property
    def raw_processed_root(self) -> Path:
        return self.data_root / "raw" / "processed"

    @property
    def raw_failed_root(self) -> Path:
        return self.data_root / "raw" / "failed"

    @property
    def parquet_staging_root(self) -> Path:
        return self.data_root / "parquet" / "staging"

    @property
    def parquet_ready_root(self) -> Path:
        return self.data_root / "parquet" / "ready"

    @property
    def parquet_uploaded_root(self) -> Path:
        return self.data_root / "parquet" / "uploaded"

    @property
    def metadata_root(self) -> Path:
        return self.data_root / "metadata"

    @property
    def logs_root(self) -> Path:
        return self.data_root / "logs"

    def ensure_directories(self) -> None:
        for path in self.required_directories():
            path.mkdir(parents=True, exist_ok=True)

    def required_directories(self) -> Iterable[Path]:
        return (
            self.raw_active_root,
            self.raw_ready_root,
            self.raw_processed_root,
            self.raw_failed_root,
            self.parquet_staging_root,
            self.parquet_ready_root,
            self.parquet_uploaded_root,
            self.metadata_root,
            self.logs_root,
            self.google_drive_destination,
        )
