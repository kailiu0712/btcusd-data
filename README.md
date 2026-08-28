# Coinbase BTC-USD L2 Collector

This directory contains a deliberately simple research-grade collector for Coinbase `BTC-USD` `level2` data. It stages raw WebSocket messages locally as compressed JSONL chunks, converts finalized raw chunks into day-level L2 Parquet, validates the Parquet locally, then copies validated artifacts into the existing Drive folder at `collector/Google_drive_data_storage`.

## Architecture

```
Coinbase level2 WS
        |
        v
receiver
        |
        v
bounded queue
        |
        v
raw JSONL.gz writer
        |
        v
5-min local chunks
        |
        v
daily processor
        |
        v
day-level Parquet
        |
        v
local validation
        |
        v
existing Google Drive folder inside collector/
        |
        v
raw retention / cleanup
```

The collector uses one bounded `asyncio.Queue` between the receiver and a single raw-file writer. If the queue stays full longer than the configured timeout, the collector raises instead of silently dropping data.

## Why Raw JSON Is Staged Locally

The live collector's first job is durable raw preservation, not feature generation. Every received Coinbase message is written locally with collector metadata:

- `_recv_ts_ns`
- `_session_id`
- `_collector_version`
- `_message_index`

Raw chunks are kept in `collector/data/raw/...` so the collector can keep running even if Google Drive is slow or unavailable.

## Coinbase L2 Semantics

- A `snapshot` is a full aggregate book image for that WebSocket session.
- An `l2update` carries aggregate post-update size at each price level.
- `qty` is the new absolute level size, not a delta.
- `qty == 0` means delete that price level.
- Coinbase L2 has no `order_id`, `trade_id`, or `ord_type`, so the Parquet schema does not invent them.

## Day-Level Parquet Schema

Arrow schema:

```text
symbol: string not null
received_at_ns: int64 not null
exchange_timestamp: timestamp[ns, tz=UTC]
event_timestamp: timestamp[ns, tz=UTC] not null
event_type: string not null
side: string not null
price: double not null
qty: double not null
session_id: string not null
message_index: int64 not null
change_index: int32 not null
```

Ordering is preserved for deterministic replay by:

1. `received_at_ns`
2. `session_id`
3. `message_index`
4. `change_index`

## File Layout

Example local raw layout:

```text
collector/data/raw/ready/BTC-USD/2026-08-28/09/
    BTC-USD_20260828_090000_session_<session>.jsonl.gz
```

Example local Parquet layout:

```text
collector/data/parquet/ready/BTC-USD/
    BTC-USD_2026-08-28_l2.parquet
    BTC-USD_2026-08-28_l2.meta.json
```

Example Drive layout:

```text
collector/Google_drive_data_storage/BTC-USD/2026/08/
    BTC-USD_2026-08-28_l2.parquet
    BTC-USD_2026-08-28_l2.meta.json
```

## Session And Reconnect Behavior

- Every reconnect creates a new `session_id`.
- Each session must receive its own `snapshot`.
- Session boundaries are explicit in Parquet.
- Disconnects are persisted as synthetic collector events in raw JSON.
- The processor warns when a session has `l2update` rows but no snapshot.

## Crash Recovery

On startup, abandoned `.active` raw files are quarantined under `collector/data/raw/failed/abandoned_active/...`. The collector does not append to them blindly.

## Raw Retention

Raw files are not deleted immediately after Parquet creation. They become eligible for cleanup only after Parquet validation and verified upload. The current implementation moves uploaded raw files from `raw/ready` to `raw/processed`.

## Configuration

Configuration is a single dataclass in `coinbase_collector/config.py`. `collector/example_config.py` shows a minimal override. The default Drive destination is auto-discovered from directories inside `collector/` containing `drive`; in this workspace it resolves to `collector/Google_drive_data_storage`.

Important settings:

- `rotation_minutes`
- `writer_queue_maxsize`
- `writer_queue_timeout`
- `daily_processing_delay_minutes`
- `retain_raw_days`
- `upload_enabled`
- `ping_interval`
- `ping_timeout`

## Install And Run

From `collector/`:

```bash
python -m pip install -r requirements.txt
python -m coinbase_collector.main
```

## Run Tests

From the workspace root:

```bash
pytest collector/tests -q
```

## Integration Test

This requires network access and the `websockets` dependency:

```bash
cd collector
python -m coinbase_collector.integration_test --duration-seconds 30
```

The integration test connects live, waits for snapshot and updates, finalizes a raw file, converts it to Parquet, validates the schema, replays one session into an in-memory book, and checks `best_bid < best_ask`.

## Replay One Session

To replay one session offline:

1. Read one session's rows in `message_index` and `change_index` order.
2. Initialize the book from `snapshot` rows.
3. For each `l2update`, set `book[side][price] = qty` if `qty > 0`.
4. Remove the level if `qty == 0`.
5. Never carry book state across different `session_id` values.

## Failure Modes And Expected Behavior

- WebSocket disconnect: a synthetic disconnect record is written and the collector reconnects with backoff.
- Queue saturation: the collector raises instead of dropping messages silently.
- Disk low or full: health logging warns, and critical disk shortage is treated as an ingestion risk.
- Malformed JSON: raw payload is preserved as a synthetic malformed message and collection continues.
- Processing failure: raw files remain local for retry.
- Drive copy failure: live collection continues, ready Parquet remains local, and metadata upload status is marked failed.

## Limitations

- The live WebSocket path depends on `websockets` being installed.
- The included integration test is optional and not required for offline processing tests.
- The current validation is intentionally simple and optimized for clarity over exhaustive exchange-specific auditing.
