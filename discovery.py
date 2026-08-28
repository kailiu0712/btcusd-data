"""Discover and validate the daily L3 parquet files that feed the pipeline."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

DATE_FMT = "%Y-%m-%d"


def _parse_date(value: str | date) -> date:
    return value if isinstance(value, date) else datetime.strptime(value, DATE_FMT).date()


def discover_daily_files(data_dir: str | Path, start_date: str | date, end_date: str | date) -> list[Path]:
    """Return the sorted list of "<data_dir>/YYYY-MM-DD.parquet" files within [start_date, end_date].

    Any calendar date in range with no matching file is reported as a warning
    (not an error) so a still-arriving or genuinely missing day does not
    silently disappear from view.
    """
    data_dir = Path(data_dir)
    start = _parse_date(start_date)
    end = _parse_date(end_date)
    if end < start:
        raise ValueError(f"end_date ({end}) is before start_date ({start})")

    by_date: dict[date, Path] = {}
    for path in data_dir.glob("*.parquet"):
        try:
            file_date = datetime.strptime(path.stem, DATE_FMT).date()
        except ValueError:
            continue
        if start <= file_date <= end:
            by_date[file_date] = path

    n_days = (end - start).days + 1
    missing = [start + timedelta(days=i) for i in range(n_days) if (start + timedelta(days=i)) not in by_date]
    if missing:
        missing_str = ", ".join(d.strftime(DATE_FMT) for d in missing)
        print(f"WARNING: no parquet file found for {len(missing)} date(s) in [{start}, {end}]: {missing_str}")

    return [by_date[d] for d in sorted(by_date)]


def file_time_bounds(path: Path, column: str = "exchange_timestamp") -> tuple[pd.Timestamp, pd.Timestamp]:
    """Cheap (metadata-only, no row data read) min/max of `column` for a parquet file.

    Falls back to reading just that one column if a row group is missing
    statistics, which keeps this efficient even on large future files.
    """
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(path)
    col_idx = pf.metadata.schema.names.index(column)
    mins: list[pd.Timestamp] = []
    maxs: list[pd.Timestamp] = []
    for i in range(pf.metadata.num_row_groups):
        stats = pf.metadata.row_group(i).column(col_idx).statistics
        if stats is None or not stats.has_min_max:
            ts = pd.to_datetime(pf.read(columns=[column]).to_pandas()[column], utc=True)
            return ts.min(), ts.max()
        mins.append(pd.Timestamp(stats.min))
        maxs.append(pd.Timestamp(stats.max))
    return min(mins), max(maxs)


def check_continuity(
    files: list[Path],
    max_gap_seconds: float = 300.0,
    min_day_hours: float = 20.0,
) -> list[str]:
    """Flag partial-day files and gaps between consecutive files' timestamp ranges."""
    warnings: list[str] = []
    if not files:
        return warnings

    bounds = [file_time_bounds(f) for f in files]

    for path, (lo, hi) in zip(files, bounds):
        span_hours = (hi - lo).total_seconds() / 3600.0
        if span_hours < min_day_hours:
            warnings.append(f"{path.name}: covers only {span_hours:.1f}h of data ({lo} to {hi}) - likely a partial day")

    for i in range(len(files) - 1):
        hi_a = bounds[i][1]
        lo_b = bounds[i + 1][0]
        gap = (lo_b - hi_a).total_seconds()
        if gap > max_gap_seconds:
            warnings.append(
                f"{gap / 3600:.2f}h gap between {files[i].name} (ends {hi_a}) and {files[i + 1].name} (starts {lo_b})"
            )

    return warnings
