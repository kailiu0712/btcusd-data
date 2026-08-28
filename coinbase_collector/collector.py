from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from .config import CollectorConfig
from .processor import DailyProcessor
from .uploader import GoogleDriveUploader
from .writer import AsyncRawWriterService


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class BackoffState:
    current_seconds: float


class SessionDisconnectedError(RuntimeError):
    def __init__(self, message_index: int, error: Exception) -> None:
        super().__init__(str(error))
        self.message_index = message_index
        self.error = error


class CollectorService:
    def __init__(self, config: CollectorConfig) -> None:
        self.config = config
        self.config.ensure_directories()
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=config.writer_queue_maxsize)
        self.writer_service = AsyncRawWriterService(config, self.queue)
        self.processor = DailyProcessor(config)
        self.uploader = GoogleDriveUploader(config)
        self.stop_event = asyncio.Event()
        self.total_messages = 0
        self.session_messages = 0
        self.reconnect_count = 0
        self.upload_successes = 0
        self.upload_failures = 0
        self.processing_failures = 0
        self.parquet_days_completed = 0
        self.last_message_receive_time_ns: int | None = None
        self.current_session_id: str | None = None

    def new_session_id(self) -> str:
        return uuid.uuid4().hex

    def next_backoff_seconds(self, previous: float | None) -> float:
        if previous is None:
            return self.config.reconnect_initial_seconds
        return min(previous * 2, self.config.reconnect_max_seconds)

    def make_disconnect_event(
        self,
        *,
        session_id: str,
        message_index: int,
        error_type: str,
        error_message: str,
    ) -> dict:
        return {
            "_collector_event": "disconnect",
            "_recv_ts_ns": time.time_ns(),
            "_session_id": session_id,
            "_message_index": message_index,
            "_collector_version": self.config.collector_version,
            "error_type": error_type,
            "error_message": error_message,
        }

    async def enqueue_message(self, payload: dict) -> None:
        try:
            await asyncio.wait_for(
                self.queue.put(payload),
                timeout=self.config.writer_queue_timeout,
            )
        except asyncio.TimeoutError as exc:
            raise RuntimeError("writer queue remained full; refusing to drop market data") from exc

    async def run(self) -> None:
        writer_task = asyncio.create_task(self.writer_service.run())
        health_task = asyncio.create_task(self.health_loop())
        processing_task = asyncio.create_task(self.processing_loop())
        try:
            await self.receiver_loop()
        finally:
            self.stop_event.set()
            await self.writer_service.stop()
            await writer_task
            await asyncio.gather(health_task, processing_task, return_exceptions=True)

    async def receiver_loop(self) -> None:
        backoff: float | None = None
        while not self.stop_event.is_set():
            session_id = self.new_session_id()
            self.current_session_id = session_id
            self.session_messages = 0
            message_index = 0
            try:
                await self._run_session(session_id=session_id, starting_message_index=message_index)
                backoff = None
            except SessionDisconnectedError as exc:  # pragma: no cover - network path
                self.reconnect_count += 1
                disconnect_event = self.make_disconnect_event(
                    session_id=session_id,
                    message_index=exc.message_index,
                    error_type=type(exc.error).__name__,
                    error_message=str(exc.error),
                )
                await self.enqueue_message(disconnect_event)
                LOGGER.warning("Session %s disconnected: %s", session_id, exc.error)
                backoff = self.next_backoff_seconds(backoff)
                await asyncio.sleep(backoff)

    async def _run_session(self, session_id: str, starting_message_index: int) -> None:
        try:
            import websockets
        except ModuleNotFoundError as exc:  # pragma: no cover - integration path
            raise RuntimeError(
                "websockets is not installed; install requirements before live collection"
            ) from exc

        message_index = starting_message_index
        try:
            async with websockets.connect(
                self.config.websocket_url,
                ping_interval=self.config.ping_interval,
                ping_timeout=self.config.ping_timeout,
            ) as websocket:
                subscribe_message = {
                    "type": "subscribe",
                    "product_ids": [self.config.product_id],
                    "channels": list(self.config.channels),
                }
                await websocket.send(json.dumps(subscribe_message))
                LOGGER.info("Connected session=%s and sent subscription", session_id)
                while not self.stop_event.is_set():
                    raw_message = await websocket.recv()
                    received_at_ns = time.time_ns()
                    self.last_message_receive_time_ns = received_at_ns
                    message_index += 1
                    payload = self._wrap_raw_message(
                        raw_message=raw_message,
                        received_at_ns=received_at_ns,
                        session_id=session_id,
                        message_index=message_index,
                    )
                    await self.enqueue_message(payload)
                    self.total_messages += 1
                    self.session_messages += 1
        except Exception as exc:
            raise SessionDisconnectedError(message_index=message_index, error=exc) from exc

    def _wrap_raw_message(
        self,
        *,
        raw_message: str,
        received_at_ns: int,
        session_id: str,
        message_index: int,
    ) -> dict:
        try:
            payload = json.loads(raw_message)
        except json.JSONDecodeError:
            payload = {"type": "malformed_json", "raw_payload": raw_message}
        payload["_recv_ts_ns"] = received_at_ns
        payload["_session_id"] = session_id
        payload["_collector_version"] = self.config.collector_version
        payload["_message_index"] = message_index
        return payload

    async def health_loop(self) -> None:
        while not self.stop_event.is_set():
            await asyncio.sleep(self.config.health_log_interval_seconds)
            free_gb = shutil.disk_usage(self.config.collector_root).free / (1024**3)
            if free_gb <= self.config.disk_critical_free_gb:
                LOGGER.critical("Free disk critical: %.2f GB", free_gb)
            elif free_gb <= self.config.disk_warning_free_gb:
                LOGGER.warning("Free disk low: %.2f GB", free_gb)
            last_age = (
                (time.time_ns() - self.last_message_receive_time_ns) / 1_000_000_000
                if self.last_message_receive_time_ns
                else float("inf")
            )
            LOGGER.info(
                "HEALTH session=%s msgs=%s session_msgs=%s reconnects=%s queue=%s parquet_ready=%s last_msg_age=%.2fs",
                self.current_session_id,
                self.total_messages,
                self.session_messages,
                self.reconnect_count,
                self.queue.qsize(),
                self.parquet_days_completed,
                last_age,
            )

    async def processing_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                results = self.processor.process_available_days(datetime.now(tz=UTC))
                for result in results:
                    self.parquet_days_completed += 1
                    if not self.config.upload_enabled:
                        continue
                    try:
                        self.uploader.upload_artifact_pair(
                            result.parquet_path, result.metadata_path
                        )
                        self.uploader.update_metadata_upload_status(
                            result.metadata_path, "uploaded"
                        )
                        self.processor.mark_raw_files_processed(result.raw_files)
                        self.upload_successes += 1
                    except Exception:
                        self.uploader.update_metadata_upload_status(
                            result.metadata_path, "failed"
                        )
                        self.upload_failures += 1
                        LOGGER.exception(
                            "Upload failed for %s", result.parquet_path.name
                        )
                if self.config.upload_enabled:
                    uploaded = self.uploader.upload_pending_ready_pairs()
                    self.upload_successes += len(uploaded)
            except Exception:
                self.processing_failures += 1
                LOGGER.exception("Processing loop failure")
            await asyncio.sleep(30.0)
