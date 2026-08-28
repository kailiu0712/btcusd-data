"""Configuration for the L3 event-time framework."""

from __future__ import annotations

OUTPUT_DIR = "data/L3_event_time_results"
CHUNK_SIZE = 250_000
MAX_ROWS: int | None = None

# Directory of daily raw L3 parquet files, named "YYYY-MM-DD.parquet".
DATA_DIR = "data/Kraken_bitcoin_l3"

# Test period fed to the pipeline by default. Both bounds are inclusive
# calendar dates and are looked up as "<DATA_DIR>/<date>.parquet".
# 2026-07-03 and 2026-07-04 are excluded by default: they are partial days
# with a ~17h gap between them (verified via diagnostics), whereas
# 2026-07-05..2026-07-10 are contiguous full days. Widen/narrow as needed.
TEST_START_DATE = "2026-07-05"
TEST_END_DATE = "2026-07-10"

# A gap between the end of one daily file and the start of the next larger
# than this is flagged as a data continuity warning.
MAX_CROSS_FILE_GAP_SECONDS = 300.0
# A file whose covered span is shorter than this is flagged as a partial day.
MIN_DAY_COVERAGE_HOURS = 20.0

TRADE_HORIZONS: tuple[int, ...] = (1, 5, 20, 100)
DECILE_HORIZON_TRADES: int = 20
OBI_VALUE_PLOT_HORIZON_TRADES: int = DECILE_HORIZON_TRADES
OBI_VALUE_PLOT_BINS: int = 20
TRADE_IMPACT_HORIZONS: tuple[int, ...] = (1, 5, 20)
STRESS_HORIZON_TRADES: int = 100
