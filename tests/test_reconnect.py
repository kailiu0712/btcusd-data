import asyncio
from pathlib import Path

from coinbase_collector.collector import CollectorService
from coinbase_collector.config import CollectorConfig


def make_config(tmp_path: Path) -> CollectorConfig:
    root = tmp_path / "collector"
    drive = root / "Google_drive_data_storage"
    return CollectorConfig(
        collector_root=root,
        google_drive_destination=drive,
        writer_queue_maxsize=1,
        writer_queue_timeout=0.01,
    )


def test_new_session_id_and_backoff(tmp_path: Path) -> None:
    service = CollectorService(make_config(tmp_path))
    a = service.new_session_id()
    b = service.new_session_id()
    assert a != b
    assert service.next_backoff_seconds(None) == 1.0
    assert service.next_backoff_seconds(1.0) == 2.0
    assert service.next_backoff_seconds(16.0) == 30.0


def test_disconnect_event_recording(tmp_path: Path) -> None:
    service = CollectorService(make_config(tmp_path))
    event = service.make_disconnect_event(
        session_id="s1",
        message_index=7,
        error_type="ConnectionClosed",
        error_message="socket closed",
    )
    assert event["_collector_event"] == "disconnect"
    assert event["_session_id"] == "s1"
    assert event["_message_index"] == 7


def test_queue_full_raises(tmp_path: Path) -> None:
    service = CollectorService(make_config(tmp_path))
    asyncio.run(service.queue.put({"first": True}))
    try:
        asyncio.run(service.enqueue_message({"second": True}))
    except RuntimeError:
        return
    raise AssertionError("expected queue saturation to raise RuntimeError")
