from __future__ import annotations

import gzip
import json
import logging
import os
import shutil
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pyarrow.parquet as pq

from .config import CollectorConfig
from .models import (
    PARQUET_SCHEMA,
    ProcessingMetadata,
    SessionState,
    ns_to_utc_date,
    parse_exchange_time_ns,
    rows_to_table,
    session_table,
    sha256_file,
)


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class ProcessingResult:
    date: date
    parquet_path: Path
    metadata_path: Path
    raw_files: list[Path]
    row_count: int
    warnings: list[str]


class DailyProcessor:
    def __init__(self, config: CollectorConfig) -> None:
        self.config = config
        self.config.ensure_directories()

    def iter_day_raw_files(self, day: date) -> list[Path]:
        day_root = self.config.raw_ready_root / self.config.product_id / day.isoformat()
        if not day_root.exists():
            return []
        return sorted(day_root.rglob("*.jsonl.gz"))

    def process_available_days(self, now_utc: datetime | None = None) -> list[ProcessingResult]:
        now_utc = now_utc or datetime.now(tz=UTC)
        latest_day = (now_utc - timedelta(minutes=self.config.daily_processing_delay_minutes)).date()
        results: list[ProcessingResult] = []
        product_root = self.config.raw_ready_root / self.config.product_id
        if not product_root.exists():
            return results
        for path in sorted(product_root.iterdir()):
            if not path.is_dir():
                continue
            day = date.fromisoformat(path.name)
            if day > latest_day:
                continue
            parquet_path = self.ready_parquet_path(day)
            if parquet_path.exists():
                continue
            results.append(self.process_day(day))
        return results

    def ready_parquet_path(self, day: date) -> Path:
        return (
            self.config.parquet_ready_root
            / self.config.product_id
            / f"{self.config.product_id}_{day.isoformat()}_l2.parquet"
        )

    def ready_metadata_path(self, day: date) -> Path:
        return self.ready_parquet_path(day).with_suffix(".meta.json")

    def process_day(self, day: date) -> ProcessingResult:
        raw_files = self.iter_day_raw_files(day)
        if not raw_files:
            raise FileNotFoundError(f"no raw files for {day.isoformat()}")

        staging_dir = self.config.parquet_staging_root / self.config.product_id
        ready_dir = self.config.parquet_ready_root / self.config.product_id
        ready_dir.mkdir(parents=True, exist_ok=True)
        staging_dir.mkdir(parents=True, exist_ok=True)
        tmp_parquet = staging_dir / f"{self.config.product_id}_{day.isoformat()}_l2.parquet.tmp"
        final_parquet = ready_dir / f"{self.config.product_id}_{day.isoformat()}_l2.parquet"
        tmp_meta = staging_dir / f"{self.config.product_id}_{day.isoformat()}_l2.meta.json.tmp"
        final_meta = ready_dir / f"{self.config.product_id}_{day.isoformat()}_l2.meta.json"

        metadata = ProcessingMetadata(date=day.isoformat(), symbol=self.config.product_id)
        metadata.raw_file_count = len(raw_files)
        session_states: dict[str, SessionState] = {}
        last_message_index: dict[str, int] = {}
        rows_batch: list[dict] = []
        writer: pq.ParquetWriter | None = None

        LOGGER.info("Processing %s raw files for %s", len(raw_files), day.isoformat())
        try:
            for raw_file in raw_files:
                for row in self._iter_normalized_rows(
                    raw_file=raw_file,
                    target_day=day,
                    metadata=metadata,
                    session_states=session_states,
                    last_message_index=last_message_index,
                ):
                    rows_batch.append(row)
                    if len(rows_batch) >= self.config.normalization_batch_rows:
                        table = rows_to_table(rows_batch)
                        if writer is None:
                            writer = pq.ParquetWriter(tmp_parquet, PARQUET_SCHEMA, compression="zstd")
                        writer.write_table(table)
                        rows_batch.clear()
            if rows_batch:
                table = rows_to_table(rows_batch)
                if writer is None:
                    writer = pq.ParquetWriter(tmp_parquet, PARQUET_SCHEMA, compression="zstd")
                writer.write_table(table)
                rows_batch.clear()
            if writer is None:
                raise ValueError(f"no normalized rows produced for {day.isoformat()}")
        finally:
            if writer is not None:
                writer.close()

        self.validate_parquet(tmp_parquet)
        tmp_parquet.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp_parquet, final_parquet)
        metadata.parquet_size_bytes = final_parquet.stat().st_size
        metadata.sha256 = sha256_file(final_parquet)
        metadata.processing_status = "validated"
        tmp_meta.write_text(json.dumps(metadata.finalize(), indent=2), encoding="utf-8")
        os.replace(tmp_meta, final_meta)
        self._write_session_metadata(day, session_states.values())
        return ProcessingResult(
            date=day,
            parquet_path=final_parquet,
            metadata_path=final_meta,
            raw_files=raw_files,
            row_count=metadata.row_count,
            warnings=metadata.warnings,
        )

    def _iter_normalized_rows(
        self,
        raw_file: Path,
        target_day: date,
        metadata: ProcessingMetadata,
        session_states: dict[str, SessionState],
        last_message_index: dict[str, int],
    ):
        with gzip.open(raw_file, "rt", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    metadata.malformed_message_count += 1
                    continue
                received_at_ns = int(message.get("_recv_ts_ns", 0))
                if received_at_ns <= 0 or ns_to_utc_date(received_at_ns) != target_day:
                    continue
                metadata.touch_received_at(received_at_ns)
                session_id = str(message.get("_session_id", "unknown"))
                if session_id not in session_states:
                    session_states[session_id] = SessionState(
                        session_id=session_id,
                        connected_at_ns=received_at_ns,
                    )
                state = session_states[session_id]
                state.first_message_ns = state.first_message_ns or received_at_ns
                state.last_message_ns = received_at_ns
                state.messages_received += 1
                state.raw_files.add(str(raw_file.name))
                metadata.session_ids.add(session_id)
                message_index = int(message.get("_message_index", 0))
                previous_index = last_message_index.get(session_id)
                if previous_index is not None:
                    if message_index == previous_index:
                        metadata.duplicate_message_index_count += 1
                    elif message_index < previous_index:
                        metadata.non_monotonic_message_index_count += 1
                last_message_index[session_id] = message_index
                if message.get("_collector_event") == "disconnect":
                    metadata.disconnect_count += 1
                    state.disconnect_at_ns = received_at_ns
                    state.disconnect_reason = message.get("error_type") or message.get(
                        "error_message"
                    )
                    continue
                msg_type = message.get("type")
                if msg_type == "snapshot":
                    state.valid_snapshot = True
                    state.snapshot_received_at_ns = received_at_ns
                    metadata.sessions_with_snapshot.add(session_id)
                    yield from self._normalize_snapshot(message, raw_file, metadata)
                elif msg_type == "l2update":
                    metadata.sessions_with_updates.add(session_id)
                    yield from self._normalize_l2update(message, raw_file, metadata)
                else:
                    continue

    def _normalize_snapshot(self, message: dict, raw_file: Path, metadata: ProcessingMetadata):
        received_at_ns = int(message["_recv_ts_ns"])
        exchange_time_ns = parse_exchange_time_ns(message.get("time"))
        event_time_ns = exchange_time_ns if exchange_time_ns is not None else received_at_ns
        change_index = 0
        for side, levels in (("buy", message.get("bids", [])), ("sell", message.get("asks", []))):
            for price_str, qty_str in levels:
                row = self._build_row(
                    message=message,
                    event_type="snapshot",
                    side=side,
                    price_str=price_str,
                    qty_str=qty_str,
                    exchange_time_ns=exchange_time_ns,
                    event_time_ns=event_time_ns,
                    change_index=change_index,
                    raw_file=raw_file,
                )
                self._record_row_quality(metadata, row)
                metadata.snapshot_rows += 1
                metadata.row_count += 1
                yield row
                change_index += 1

    def _normalize_l2update(self, message: dict, raw_file: Path, metadata: ProcessingMetadata):
        received_at_ns = int(message["_recv_ts_ns"])
        exchange_time_ns = parse_exchange_time_ns(message.get("time"))
        event_time_ns = exchange_time_ns if exchange_time_ns is not None else received_at_ns
        for change_index, change in enumerate(message.get("changes", [])):
            side, price_str, qty_str = change
            row = self._build_row(
                message=message,
                event_type="l2update",
                side=side,
                price_str=price_str,
                qty_str=qty_str,
                exchange_time_ns=exchange_time_ns,
                event_time_ns=event_time_ns,
                change_index=change_index,
                raw_file=raw_file,
            )
            self._record_row_quality(metadata, row)
            metadata.update_rows += 1
            metadata.row_count += 1
            yield row

    def _build_row(
        self,
        *,
        message: dict,
        event_type: str,
        side: str,
        price_str: str,
        qty_str: str,
        exchange_time_ns: int | None,
        event_time_ns: int,
        change_index: int,
        raw_file: Path,
    ) -> dict:
        price = float(price_str)
        qty = float(qty_str)
        row = {
            "symbol": str(message.get("product_id", self.config.product_id)),
            "received_at_ns": int(message["_recv_ts_ns"]),
            "exchange_timestamp": exchange_time_ns,
            "event_timestamp": event_time_ns,
            "event_type": event_type,
            "side": side,
            "price": price,
            "qty": qty,
            "session_id": str(message["_session_id"]),
            "message_index": int(message["_message_index"]),
            "change_index": int(change_index),
        }
        return row

    def _record_row_quality(self, metadata: ProcessingMetadata, row: dict) -> None:
        if row["side"] not in {"buy", "sell"}:
            metadata.unknown_side_count += 1
        if row["qty"] < 0:
            metadata.negative_qty_count += 1
        if row["price"] <= 0:
            metadata.invalid_price_count += 1

    def validate_parquet(self, parquet_path: Path) -> None:
        parquet_file = pq.ParquetFile(parquet_path)
        if parquet_file.schema_arrow != PARQUET_SCHEMA:
            raise ValueError("unexpected parquet schema")
        if parquet_file.metadata is None or parquet_file.metadata.num_rows <= 0:
            raise ValueError("parquet file contains no rows")
        seen_symbols: set[str] = set()
        seen_sides: set[str] = set()
        min_price: float | None = None
        min_qty: float | None = None
        for batch in parquet_file.iter_batches():
            data = batch.to_pydict()
            seen_symbols.update(data["symbol"])
            seen_sides.update(data["side"])
            for name in ("received_at_ns", "session_id", "message_index", "change_index"):
                if any(value is None for value in data[name]):
                    raise ValueError(f"null values found in {name}")
            batch_min_price = min(data["price"])
            batch_min_qty = min(data["qty"])
            min_price = batch_min_price if min_price is None else min(min_price, batch_min_price)
            min_qty = batch_min_qty if min_qty is None else min(min_qty, batch_min_qty)
        if seen_symbols != {self.config.product_id}:
            raise ValueError(f"unexpected symbols {seen_symbols}")
        if not seen_sides.issubset({"buy", "sell"}):
            raise ValueError(f"unexpected sides {seen_sides}")
        if min_price is None or min_price <= 0:
            raise ValueError("non-positive price found")
        if min_qty is None or min_qty < 0:
            raise ValueError("negative qty found")

    def _write_session_metadata(self, day: date, sessions: list[SessionState] | tuple[SessionState, ...] | object) -> None:
        records = [session.to_record(self.config.product_id) for session in sessions]
        if not records:
            return
        table = session_table(records)
        path = self.config.metadata_root / f"sessions_{day.isoformat()}.parquet"
        pq.write_table(table, path, compression="zstd")

    def replay_session_rows(self, parquet_path: Path, session_id: str) -> tuple[float, float]:
        table = pq.read_table(parquet_path)
        rows = table.to_pylist()
        book = {"buy": {}, "sell": {}}
        saw_snapshot = False
        for row in rows:
            if row["session_id"] != session_id:
                continue
            if row["event_type"] == "snapshot":
                saw_snapshot = True
            side_book = book[row["side"]]
            price = float(row["price"])
            qty = float(row["qty"])
            if qty > 0:
                side_book[price] = qty
            else:
                side_book.pop(price, None)
        if not saw_snapshot:
            raise ValueError(f"session {session_id} has no snapshot rows")
        best_bid = max(book["buy"])
        best_ask = min(book["sell"])
        if best_bid >= best_ask:
            raise ValueError("crossed book detected during replay")
        return best_bid, best_ask

    def mark_raw_files_processed(self, raw_files: list[Path]) -> None:
        for raw_file in raw_files:
            relative = raw_file.relative_to(self.config.raw_ready_root)
            destination = self.config.raw_processed_root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(raw_file), str(destination))
