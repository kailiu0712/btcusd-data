from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from coinbase_collector.collector import CollectorService
    from coinbase_collector.config import CollectorConfig
    from coinbase_collector.processor import DailyProcessor
else:
    from .collector import CollectorService
    from .config import CollectorConfig
    from .processor import DailyProcessor


async def run_integration(duration_seconds: int) -> None:
    with tempfile.TemporaryDirectory(prefix="coinbase_collector_") as tmp:
        root = Path(tmp)
        drive = root / "Google_drive_data_storage"
        config = CollectorConfig(
            collector_root=root,
            google_drive_destination=drive,
            upload_enabled=False,
            health_log_interval_seconds=3600,
        )
        service = CollectorService(config)
        task = asyncio.create_task(service.run())
        await asyncio.sleep(duration_seconds)
        service.stop_event.set()
        await task
        processor = DailyProcessor(config)
        day = datetime.now(tz=UTC).date()
        result = processor.process_day(day)
        table = pq.read_table(result.parquet_path)
        first_session = table.column("session_id")[0].as_py()
        best_bid, best_ask = processor.replay_session_rows(result.parquet_path, first_session)
        print(
            {
                "raw_files": len(result.raw_files),
                "rows": result.row_count,
                "session_id": first_session,
                "best_bid": best_bid,
                "best_ask": best_ask,
                "warnings": result.warnings,
            }
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration-seconds", type=int, default=30)
    args = parser.parse_args()
    asyncio.run(run_integration(args.duration_seconds))


if __name__ == "__main__":
    main()
