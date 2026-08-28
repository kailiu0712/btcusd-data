from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Iterable

import pyarrow as pa


PARQUET_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("received_at_ns", pa.int64(), nullable=False),
        pa.field("exchange_timestamp", pa.timestamp("ns", tz="UTC"), nullable=True),
        pa.field("event_timestamp", pa.timestamp("ns", tz="UTC"), nullable=False),
        pa.field("event_type", pa.string(), nullable=False),
        pa.field("side", pa.string(), nullable=False),
        pa.field("price", pa.float64(), nullable=False),
        pa.field("qty", pa.float64(), nullable=False),
        pa.field("session_id", pa.string(), nullable=False),
        pa.field("message_index", pa.int64(), nullable=False),
        pa.field("change_index", pa.int32(), nullable=False),
    ]
)

REQUIRED_COLUMNS = [field.name for field in PARQUET_SCHEMA]


def parse_exchange_time_ns(value: str | None) -> int | None:
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt = dt.astimezone(UTC)
    return int(dt.timestamp() * 1_000_000_000)


def ns_to_utc_date(received_at_ns: int) -> date:
    return datetime.fromtimestamp(received_at_ns / 1_000_000_000, tz=UTC).date()


def utc_date_path_part(day: date) -> str:
    return day.isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rows_to_table(rows: list[dict]) -> pa.Table:
    columns: dict[str, list] = {name: [] for name in REQUIRED_COLUMNS}
    for row in rows:
        for name in REQUIRED_COLUMNS:
            columns[name].append(row[name])
    arrays = [
        pa.array(columns["symbol"], type=pa.string()),
        pa.array(columns["received_at_ns"], type=pa.int64()),
        pa.array(columns["exchange_timestamp"], type=pa.timestamp("ns", tz="UTC")),
        pa.array(columns["event_timestamp"], type=pa.timestamp("ns", tz="UTC")),
        pa.array(columns["event_type"], type=pa.string()),
        pa.array(columns["side"], type=pa.string()),
        pa.array(columns["price"], type=pa.float64()),
        pa.array(columns["qty"], type=pa.float64()),
        pa.array(columns["session_id"], type=pa.string()),
        pa.array(columns["message_index"], type=pa.int64()),
        pa.array(columns["change_index"], type=pa.int32()),
    ]
    return pa.Table.from_arrays(arrays, schema=PARQUET_SCHEMA)


@dataclass(slots=True)
class ProcessingMetadata:
    date: str
    symbol: str
    row_count: int = 0
    snapshot_rows: int = 0
    update_rows: int = 0
    session_ids: set[str] = field(default_factory=set)
    raw_file_count: int = 0
    first_received_at_ns: int | None = None
    last_received_at_ns: int | None = None
    disconnect_count: int = 0
    reconnect_count: int = 0
    malformed_message_count: int = 0
    duplicate_message_index_count: int = 0
    non_monotonic_message_index_count: int = 0
    negative_qty_count: int = 0
    invalid_price_count: int = 0
    unknown_side_count: int = 0
    sessions_with_snapshot: set[str] = field(default_factory=set)
    sessions_with_updates: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)
    parquet_size_bytes: int = 0
    sha256: str = ""
    processing_status: str = "pending"
    upload_status: str = "pending"

    def touch_received_at(self, value: int) -> None:
        if self.first_received_at_ns is None or value < self.first_received_at_ns:
            self.first_received_at_ns = value
        if self.last_received_at_ns is None or value > self.last_received_at_ns:
            self.last_received_at_ns = value

    def finalize(self) -> dict:
        missing_snapshot = sorted(self.sessions_with_updates - self.sessions_with_snapshot)
        if missing_snapshot:
            self.warnings.append(
                "sessions with l2updates but no snapshot: " + ",".join(missing_snapshot)
            )
        if self.reconnect_count == 0 and self.session_ids:
            self.reconnect_count = max(0, len(self.session_ids) - 1)
        if self.duplicate_message_index_count:
            self.warnings.append(
                f"duplicate message indices detected: {self.duplicate_message_index_count}"
            )
        if self.non_monotonic_message_index_count:
            self.warnings.append(
                f"non-monotonic message indices detected: {self.non_monotonic_message_index_count}"
            )
        if self.negative_qty_count:
            self.warnings.append(f"negative qty rows detected: {self.negative_qty_count}")
        if self.invalid_price_count:
            self.warnings.append(
                f"non-positive price rows detected: {self.invalid_price_count}"
            )
        if self.unknown_side_count:
            self.warnings.append(f"unknown side rows detected: {self.unknown_side_count}")
        return {
            "date": self.date,
            "symbol": self.symbol,
            "row_count": self.row_count,
            "snapshot_rows": self.snapshot_rows,
            "update_rows": self.update_rows,
            "session_count": len(self.session_ids),
            "session_ids": sorted(self.session_ids),
            "raw_file_count": self.raw_file_count,
            "first_received_at_ns": self.first_received_at_ns,
            "last_received_at_ns": self.last_received_at_ns,
            "disconnect_count": self.disconnect_count,
            "reconnect_count": self.reconnect_count,
            "malformed_message_count": self.malformed_message_count,
            "duplicate_raw_message_indices": self.duplicate_message_index_count,
            "non_monotonic_message_index_count": self.non_monotonic_message_index_count,
            "negative_qty_count": self.negative_qty_count,
            "invalid_price_count": self.invalid_price_count,
            "unknown_side_count": self.unknown_side_count,
            "sessions_with_snapshot": sorted(self.sessions_with_snapshot),
            "sessions_missing_snapshot": missing_snapshot,
            "parquet_size_bytes": self.parquet_size_bytes,
            "sha256": self.sha256,
            "processing_status": self.processing_status,
            "upload_status": self.upload_status,
            "warnings": self.warnings,
        }


@dataclass(slots=True)
class SessionState:
    session_id: str
    connected_at_ns: int
    first_message_ns: int | None = None
    snapshot_received_at_ns: int | None = None
    last_message_ns: int | None = None
    messages_received: int = 0
    disconnect_at_ns: int | None = None
    disconnect_reason: str | None = None
    reconnect_attempts: int = 0
    valid_snapshot: bool = False
    raw_files: set[str] = field(default_factory=set)

    def to_record(self, symbol: str) -> dict:
        return {
            "symbol": symbol,
            "session_id": self.session_id,
            "connected_at_ns": self.connected_at_ns,
            "first_message_ns": self.first_message_ns,
            "snapshot_received_at_ns": self.snapshot_received_at_ns,
            "last_message_ns": self.last_message_ns,
            "disconnect_at_ns": self.disconnect_at_ns,
            "messages_received": self.messages_received,
            "disconnect_reason": self.disconnect_reason,
            "reconnect_attempts": self.reconnect_attempts,
            "valid_snapshot": self.valid_snapshot,
            "raw_files": sorted(self.raw_files),
            "date": datetime.fromtimestamp(
                self.connected_at_ns / 1_000_000_000, tz=UTC
            ).date().isoformat(),
        }


def session_table(records: Iterable[dict]) -> pa.Table:
    return pa.Table.from_pylist(
        list(records),
        schema=pa.schema(
            [
                pa.field("symbol", pa.string()),
                pa.field("session_id", pa.string()),
                pa.field("connected_at_ns", pa.int64()),
                pa.field("first_message_ns", pa.int64()),
                pa.field("snapshot_received_at_ns", pa.int64()),
                pa.field("last_message_ns", pa.int64()),
                pa.field("disconnect_at_ns", pa.int64()),
                pa.field("messages_received", pa.int64()),
                pa.field("disconnect_reason", pa.string()),
                pa.field("reconnect_attempts", pa.int32()),
                pa.field("valid_snapshot", pa.bool_()),
                pa.field("raw_files", pa.list_(pa.string())),
                pa.field("date", pa.string()),
            ]
        ),
    )
