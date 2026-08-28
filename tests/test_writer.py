import gzip
import json
from pathlib import Path

from coinbase_collector.config import CollectorConfig
from coinbase_collector.writer import RawChunkWriter


def make_config(tmp_path: Path) -> CollectorConfig:
    root = tmp_path / "collector"
    drive = root / "Google_drive_data_storage"
    return CollectorConfig(collector_root=root, google_drive_destination=drive)


def test_writer_finalize_and_readback(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    writer = RawChunkWriter(config)
    message = {
        "type": "snapshot",
        "product_id": "BTC-USD",
        "bids": [["100.0", "1.0"]],
        "asks": [["101.0", "2.0"]],
        "_recv_ts_ns": 1_000_000_000,
        "_session_id": "session-a",
        "_collector_version": "0.1.0",
        "_message_index": 1,
    }
    active_path = writer.write_message(message)
    assert active_path.exists()
    final_path = writer.close()
    assert final_path is not None
    assert final_path.exists()
    assert not active_path.exists()
    with gzip.open(final_path, "rt", encoding="utf-8") as handle:
        payload = json.loads(handle.readline())
    assert payload["type"] == "snapshot"
    assert payload["_session_id"] == "session-a"


def test_writer_rotates_on_chunk_boundary(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    writer = RawChunkWriter(config)
    writer.write_message(
        {
            "type": "snapshot",
            "product_id": "BTC-USD",
            "bids": [["100.0", "1.0"]],
            "asks": [["101.0", "1.0"]],
            "_recv_ts_ns": 0,
            "_session_id": "session-a",
            "_collector_version": "0.1.0",
            "_message_index": 1,
        }
    )
    writer.write_message(
        {
            "type": "l2update",
            "product_id": "BTC-USD",
            "time": "2026-08-28T00:06:00Z",
            "changes": [["buy", "100.0", "2.0"]],
            "_recv_ts_ns": 360 * 1_000_000_000,
            "_session_id": "session-a",
            "_collector_version": "0.1.0",
            "_message_index": 2,
        }
    )
    writer.close()
    ready_files = sorted(config.raw_ready_root.rglob("*.jsonl.gz"))
    assert len(ready_files) == 2


def test_recover_abandoned_active_files(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    config.ensure_directories()
    abandoned = (
        config.raw_active_root
        / "BTC-USD"
        / "2026-08-28"
        / "00"
        / "BTC-USD_20260828_000000_session_x.jsonl.gz.active"
    )
    abandoned.parent.mkdir(parents=True, exist_ok=True)
    abandoned.write_bytes(b"partial")
    writer = RawChunkWriter(config)
    recovered = writer.recover_abandoned_active_files()
    assert len(recovered) == 1
    assert recovered[0].exists()
    assert not abandoned.exists()
