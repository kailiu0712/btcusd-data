import gzip
import json
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq

from coinbase_collector.config import CollectorConfig
from coinbase_collector.processor import DailyProcessor


BASE_DAY_NS = 1_787_875_200_000_000_000


def make_config(tmp_path: Path, batch_rows: int = 100_000) -> CollectorConfig:
    root = tmp_path / "collector"
    drive = root / "Google_drive_data_storage"
    return CollectorConfig(
        collector_root=root,
        google_drive_destination=drive,
        normalization_batch_rows=batch_rows,
    )


def write_raw_file(config: CollectorConfig, day: str, hour: str, name: str, messages: list[dict]) -> Path:
    path = config.raw_ready_root / "BTC-USD" / day / hour / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        for message in messages:
            handle.write(json.dumps(message) + "\n")
    return path


def test_process_day_snapshot_and_updates(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    processor = DailyProcessor(config)
    write_raw_file(
        config,
        "2026-08-28",
        "00",
        "BTC-USD_20260828_000000_session_s1.jsonl.gz",
        [
            {
                "type": "snapshot",
                "product_id": "BTC-USD",
                "bids": [["100.0", "1.5"]],
                "asks": [["101.0", "2.5"]],
                "_recv_ts_ns": BASE_DAY_NS,
                "_session_id": "s1",
                "_collector_version": "0.1.0",
                "_message_index": 1,
            },
            {
                "type": "l2update",
                "product_id": "BTC-USD",
                "time": "2026-08-28T00:00:01Z",
                "changes": [["buy", "100.0", "3.0"], ["sell", "101.0", "0"]],
                "_recv_ts_ns": BASE_DAY_NS + 1_000_000_000,
                "_session_id": "s1",
                "_collector_version": "0.1.0",
                "_message_index": 2,
            },
        ],
    )
    result = processor.process_day(date(2026, 8, 28))
    table = pq.read_table(result.parquet_path)
    assert table.num_rows == 4
    assert "order_id" not in table.schema.names
    rows = table.to_pylist()
    assert rows[0]["event_type"] == "snapshot"
    assert rows[0]["exchange_timestamp"] is None
    assert rows[0]["event_timestamp"] is not None
    assert rows[2]["change_index"] == 0
    assert rows[3]["change_index"] == 1
    assert rows[3]["qty"] == 0.0
    meta = json.loads(result.metadata_path.read_text(encoding="utf-8"))
    assert meta["snapshot_rows"] == 2
    assert meta["update_rows"] == 2


def test_process_day_batches_incrementally(tmp_path: Path) -> None:
    config = make_config(tmp_path, batch_rows=3)
    processor = DailyProcessor(config)
    messages = [
        {
            "type": "snapshot",
            "product_id": "BTC-USD",
            "bids": [["100.0", "1.0"]],
            "asks": [["101.0", "1.0"]],
            "_recv_ts_ns": BASE_DAY_NS,
            "_session_id": "s1",
            "_collector_version": "0.1.0",
            "_message_index": 1,
        }
    ]
    for idx in range(2, 8):
        messages.append(
                {
                    "type": "l2update",
                    "product_id": "BTC-USD",
                    "time": f"2026-08-28T00:00:0{idx-1}Z",
                    "changes": [["buy", "100.0", str(float(idx))]],
                    "_recv_ts_ns": BASE_DAY_NS + idx,
                    "_session_id": "s1",
                    "_collector_version": "0.1.0",
                    "_message_index": idx,
            }
        )
    write_raw_file(
        config,
        "2026-08-28",
        "00",
        "BTC-USD_20260828_000000_session_s1.jsonl.gz",
        messages,
    )
    result = processor.process_day(date(2026, 8, 28))
    table = pq.read_table(result.parquet_path)
    assert table.num_rows == 8
    assert result.row_count == 8


def test_process_day_warns_missing_snapshot(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    processor = DailyProcessor(config)
    write_raw_file(
        config,
        "2026-08-28",
        "00",
        "BTC-USD_20260828_000000_session_s2.jsonl.gz",
        [
            {
                "type": "l2update",
                "product_id": "BTC-USD",
                "time": "2026-08-28T00:00:01Z",
                "changes": [["buy", "100.0", "3.0"]],
                "_recv_ts_ns": BASE_DAY_NS + 1_000_000_000,
                "_session_id": "s2",
                "_collector_version": "0.1.0",
                "_message_index": 1,
            }
        ],
    )
    result = processor.process_day(date(2026, 8, 28))
    meta = json.loads(result.metadata_path.read_text(encoding="utf-8"))
    assert meta["sessions_missing_snapshot"] == ["s2"]
    assert meta["warnings"]
