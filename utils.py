"""Small helpers shared across the L3 event-time pipeline."""

from __future__ import annotations

import sys

import pandas as pd


class ProgressBar:
    def __init__(self, total: int, width: int = 30) -> None:
        self.total = max(int(total), 1)
        self.width = width
        self.last_line = ""

    def update(self, completed: int, *, prefix: str = "") -> None:
        completed = min(max(int(completed), 0), self.total)
        frac = completed / self.total
        filled = int(round(self.width * frac))
        bar = "#" * filled + "-" * (self.width - filled)
        line = f"\r{prefix}[{bar}] {frac * 100:6.2f}%"
        if line != self.last_line:
            sys.stdout.write(line)
            sys.stdout.flush()
            self.last_line = line

    def finish(self, *, prefix: str = "") -> None:
        self.update(self.total, prefix=prefix)
        sys.stdout.write("\n")
        sys.stdout.flush()


def latex_escape(text: object) -> str:
    return (
        str(text)
        .replace("\\", "\\textbackslash{}")
        .replace("&", "\\&")
        .replace("%", "\\%")
        .replace("_", "\\_")
        .replace("#", "\\#")
    )


def safe_divide(numerator: float, denominator: float) -> float:
    if denominator == 0 or pd.isna(denominator):
        return float("nan")
    return numerator / denominator


def format_ts(ts: pd.Timestamp | None) -> str:
    if ts is None or pd.isna(ts):
        return "n/a"
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%d %H:%M:%S UTC")


def trade_horizon_label(horizon_trades: int) -> str:
    return f"{int(horizon_trades)}tr"
