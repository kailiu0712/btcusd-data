from __future__ import annotations

import asyncio
import gzip
import json
import logging
import os
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import CollectorConfig


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class RawFileHandle:
    chunk_start_ns: int
    session_id: str
    active_path: Path
    final_name: str
    gzip_handle: gzip.GzipFile
    file_handle: Any


class RawChunkWriter:
    def __init__(self, config: CollectorConfig) -> None:
        self.config = config
        self.config.ensure_directories()
        self.current: RawFileHandle | None = None
        self.messages_written = 0
        self.raw_files_completed = 0
        self.bytes_written = 0

    def recover_abandoned_active_files(self) -> list[Path]:
        recovered: list[Path] = []
        for path in self.config.raw_active_root.rglob("*.active"):
            relative = path.relative_to(self.config.raw_active_root)
            target = self.config.raw_failed_root / "abandoned_active" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(target))
            recovered.append(target)
            LOGGER.warning("Quarantined abandoned active raw file: %s", target)
        return recovered

    def _chunk_start_ns(self, received_at_ns: int) -> int:
        chunk_ns = self.config.rotation_minutes * 60 * 1_000_000_000
        return (received_at_ns // chunk_ns) * chunk_ns

    def _build_paths(self, received_at_ns: int, session_id: str) -> tuple[Path, str]:
        dt = datetime.fromtimestamp(received_at_ns / 1_000_000_000, tz=UTC)
        chunk_start_ns = self._chunk_start_ns(received_at_ns)
        chunk_dt = datetime.fromtimestamp(chunk_start_ns / 1_000_000_000, tz=UTC)
        final_name = (
            f"{self.config.product_id}_{chunk_dt:%Y%m%d_%H%M%S}_session_{session_id}.jsonl.gz"
        )
        directory = (
            self.config.raw_active_root
            / self.config.product_id
            / dt.strftime("%Y-%m-%d")
            / dt.strftime("%H")
        )
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"{final_name}.active", final_name

    def _open_new_handle(self, message: dict[str, Any]) -> RawFileHandle:
        received_at_ns = int(message["_recv_ts_ns"])
        session_id = str(message["_session_id"])
        active_path, final_name = self._build_paths(received_at_ns, session_id)
        file_handle = active_path.open("wb")
        gzip_handle = gzip.GzipFile(fileobj=file_handle, mode="wb")
        LOGGER.info("Opened raw active file %s", active_path)
        return RawFileHandle(
            chunk_start_ns=self._chunk_start_ns(received_at_ns),
            session_id=session_id,
            active_path=active_path,
            final_name=final_name,
            gzip_handle=gzip_handle,
            file_handle=file_handle,
        )

    def _should_rotate(self, message: dict[str, Any]) -> bool:
        if self.current is None:
            return True
        received_at_ns = int(message["_recv_ts_ns"])
        session_id = str(message["_session_id"])
        return (
            self._chunk_start_ns(received_at_ns) != self.current.chunk_start_ns
            or session_id != self.current.session_id
        )

    def write_message(self, message: dict[str, Any]) -> Path:
        if self._should_rotate(message):
            self.finalize_current_file()
            self.current = self._open_new_handle(message)
        assert self.current is not None
        encoded = (json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8")
        self.current.gzip_handle.write(encoded)
        self.messages_written += 1
        self.bytes_written += len(encoded)
        return self.current.active_path

    def flush(self) -> None:
        if self.current is None:
            return
        self.current.gzip_handle.flush()
        self.current.file_handle.flush()

    def finalize_current_file(self) -> Path | None:
        if self.current is None:
            return None
        handle = self.current
        self.current = None
        handle.gzip_handle.flush()
        handle.gzip_handle.close()
        handle.file_handle.flush()
        os.fsync(handle.file_handle.fileno())
        handle.file_handle.close()
        ready_directory = (
            self.config.raw_ready_root
            / self.config.product_id
            / handle.active_path.parent.parent.name
            / handle.active_path.parent.name
        )
        ready_directory.mkdir(parents=True, exist_ok=True)
        final_path = ready_directory / handle.final_name
        os.replace(handle.active_path, final_path)
        self.raw_files_completed += 1
        LOGGER.info("Finalized raw file %s", final_path)
        return final_path

    def close(self) -> Path | None:
        return self.finalize_current_file()


class AsyncRawWriterService:
    def __init__(self, config: CollectorConfig, queue: asyncio.Queue) -> None:
        self.writer = RawChunkWriter(config)
        self.queue = queue
        self.stop_event = asyncio.Event()

    async def run(self) -> None:
        self.writer.recover_abandoned_active_files()
        while not self.stop_event.is_set() or not self.queue.empty():
            try:
                item = await asyncio.wait_for(self.queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                self.writer.flush()
                continue
            if item is None:
                self.queue.task_done()
                break
            self.writer.write_message(item)
            self.queue.task_done()
        self.writer.close()

    async def stop(self) -> None:
        self.stop_event.set()
        await self.queue.put(None)
