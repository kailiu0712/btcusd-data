from __future__ import annotations

import asyncio
import logging
import signal
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from coinbase_collector.collector import CollectorService
    from coinbase_collector.config import CollectorConfig
else:
    from .collector import CollectorService
    from .config import CollectorConfig


def configure_logging(config: CollectorConfig) -> None:
    config.ensure_directories()
    log_path = config.logs_root / "coinbase_collector.log"
    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(getattr(logging, config.log_level.upper(), logging.INFO))
    if not root.handlers:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        file_handler = RotatingFileHandler(
            log_path, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(console)
        root.addHandler(file_handler)


async def _run() -> None:
    config = CollectorConfig()
    configure_logging(config)
    service = CollectorService(config)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, service.stop_event.set)
        except NotImplementedError:  # pragma: no cover - windows handler limitation
            pass
    await service.run()


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
