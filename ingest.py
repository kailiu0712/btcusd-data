"""Stream the raw L3 parquet once and extract only the row-order-safe state."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import heapq
import math
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from utils import ProgressBar


@dataclass
class VisibleOrder:
    side: str
    price: float
    qty: float
    birth_update_idx: int
    birth_trade_idx: int
    birth_row_idx: int
    modified_count: int = 0


@dataclass
class VisibleBookSide:
    is_bid: bool

    def __post_init__(self) -> None:
        self.levels: dict[float, float] = {}
        self.heap: list[float] = []

    def clear(self) -> None:
        self.levels.clear()
        self.heap.clear()

    def add_delta(self, price: float, delta_qty: float) -> None:
        px = float(price)
        qty = self.levels.get(px, 0.0) + float(delta_qty)
        if qty <= 1e-15:
            self.levels.pop(px, None)
            return
        self.levels[px] = qty
        heapq.heappush(self.heap, -px if self.is_bid else px)

    def best(self) -> tuple[float, float]:
        while self.heap:
            top = self.heap[0]
            price = -top if self.is_bid else top
            qty = self.levels.get(price, 0.0)
            if qty <= 1e-15:
                heapq.heappop(self.heap)
                continue
            return price, qty
        return math.nan, math.nan


def iter_input_chunks(input_paths: list[Path], chunk_size: int, max_rows: int | None) -> Iterable[pd.DataFrame]:
    """Stream row batches across one or more daily parquet files, in order.

    Feeding consecutive daily files through a single pass lets the visible
    order book carry state across the midnight boundary instead of resetting
    to empty at the start of every file.
    """
    import pyarrow.parquet as pq

    usecols = [
        "exchange_timestamp",
        "event_timestamp",
        "event_type",
        "side",
        "price",
        "qty",
        "order_id",
        "trade_id",
        "ord_type",
    ]
    rows_read = 0
    for input_path in input_paths:
        if max_rows is not None and rows_read >= max_rows:
            break
        pf = pq.ParquetFile(input_path)
        for batch in pf.iter_batches(batch_size=chunk_size, columns=usecols):
            chunk = batch.to_pandas()
            if max_rows is not None and rows_read >= max_rows:
                break
            if max_rows is not None and rows_read + len(chunk) > max_rows:
                chunk = chunk.iloc[: max_rows - rows_read]
            rows_read += len(chunk)
            yield chunk


def _best_snapshot_prices(snapshot_rows: list[dict[str, object]]) -> tuple[float | None, float | None]:
    bid_prices = [float(row["price"]) for row in snapshot_rows if row["side"] == "buy"]
    ask_prices = [float(row["price"]) for row in snapshot_rows if row["side"] == "sell"]
    best_bid = max(bid_prices) if bid_prices else None
    best_ask = min(ask_prices) if ask_prices else None
    return best_bid, best_ask


def _current_visible_state(bids: VisibleBookSide, asks: VisibleBookSide) -> dict[str, float]:
    bid_price, bid_size = bids.best()
    ask_price, ask_size = asks.best()
    if any(math.isnan(value) for value in (bid_price, bid_size, ask_price, ask_size)):
        return {
            "visible_bid_price": np.nan,
            "visible_bid_size": np.nan,
            "visible_ask_price": np.nan,
            "visible_ask_size": np.nan,
            "visible_mid": np.nan,
            "visible_spread": np.nan,
            "visible_obi": np.nan,
            "visible_bid_share": np.nan,
            "visible_is_valid": False,
        }

    denom = bid_size + ask_size
    spread = ask_price - bid_price
    visible_obi = (bid_size - ask_size) / denom if denom > 0 else np.nan
    bid_share = bid_size / denom if denom > 0 else np.nan
    return {
        "visible_bid_price": bid_price,
        "visible_bid_size": bid_size,
        "visible_ask_price": ask_price,
        "visible_ask_size": ask_size,
        "visible_mid": (bid_price + ask_price) / 2.0,
        "visible_spread": spread,
        "visible_obi": visible_obi,
        "visible_bid_share": bid_share,
        "visible_is_valid": bool(pd.notna(spread) and spread > 0),
    }


class _BufferedCsvWriter:
    """Accumulate row dicts and periodically flush them to disk.

    `passive_updates` and `completed_orders` grow one entry per effective
    book update / completed order across the *entire* configured date range
    (tens of millions of rows over a multi-day run). Keeping them as Python
    dict lists for the whole run is what caused the MemoryError; flushing in
    bounded batches keeps peak memory independent of how many days are fed
    in, however far the test period is widened.
    """

    def __init__(self, path: Path, flush_rows: int) -> None:
        self.path = path
        self.flush_rows = flush_rows
        self.buffer: list[dict[str, object]] = []
        self.row_count = 0
        self._header_written = False

    def append(self, row: dict[str, object]) -> None:
        self.buffer.append(row)
        self.row_count += 1
        if len(self.buffer) >= self.flush_rows:
            self.flush()

    def flush(self) -> None:
        if not self.buffer:
            return
        pd.DataFrame(self.buffer).to_csv(
            self.path, mode="a" if self._header_written else "w", header=not self._header_written, index=False
        )
        self._header_written = True
        self.buffer = []


def _finalize_snapshot_block(
    snapshot_rows: list[dict[str, object]],
    snapshot_block_idx: int,
    snapshot_block_rows: list[dict[str, object]],
) -> None:
    if not snapshot_rows:
        return
    best_bid, best_ask = _best_snapshot_prices(snapshot_rows)
    snapshot_block_rows.append(
        {
            "snapshot_block": snapshot_block_idx,
            "exchange_timestamp": snapshot_rows[0]["exchange_timestamp"],
            "rows": len(snapshot_rows),
            "buy_orders": sum(1 for row in snapshot_rows if row["side"] == "buy"),
            "sell_orders": sum(1 for row in snapshot_rows if row["side"] == "sell"),
            "best_bid": best_bid,
            "best_ask": best_ask,
            "spread": (best_ask - best_bid) if best_bid is not None and best_ask is not None else None,
        }
    )


def reconstruct_l3(
    input_paths: Path | Iterable[Path],
    chunk_size: int,
    output_dir: Path,
    max_rows: int | None = None,
    flush_rows: int = 1_000_000,
) -> dict[str, object]:
    """Reconstruct the visible L3 book across one or more daily parquet files.

    `input_paths` may be a single file (legacy single-day usage) or an
    ordered iterable of daily files, in which case they are treated as one
    continuous event stream and the visible book carries state across file
    boundaries.

    `passive_updates.csv` and `completed_orders.csv` are streamed directly to
    `output_dir` in bounded batches (see `_BufferedCsvWriter`) rather than
    held in memory for the whole run, since they scale with total effective
    updates across the whole date range, not with book depth.
    """
    import pyarrow.parquet as pq

    paths = [Path(input_paths)] if isinstance(input_paths, (str, Path)) else [Path(p) for p in input_paths]
    if not paths:
        raise ValueError("reconstruct_l3 received no input files")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    active_orders: dict[str, VisibleOrder] = {}
    bids = VisibleBookSide(is_bid=True)
    asks = VisibleBookSide(is_bid=False)
    raw_action_counts: Counter[str] = Counter()
    effective_action_counts: Counter[str] = Counter()
    issue_counts: Counter[str] = Counter()

    passive_writer = _BufferedCsvWriter(output_dir / "passive_updates.csv", flush_rows=flush_rows)
    completed_writer = _BufferedCsvWriter(output_dir / "completed_orders.csv", flush_rows=flush_rows)
    trade_rows: list[dict[str, object]] = []
    snapshot_block_rows: list[dict[str, object]] = []

    total_rows = 0
    update_idx = 0
    trade_idx = 0
    snapshot_block_idx = 0
    peak_active_orders = 0
    cumulative_passive_signed_notional = 0.0
    cumulative_passive_abs_notional = 0.0

    prev_exchange_ts: pd.Timestamp | None = None
    prev_event_ts: pd.Timestamp | None = None
    exchange_reversal_count = 0
    exchange_equal_count = 0
    event_reversal_count = 0
    event_equal_count = 0
    prev_event_type: str | None = None
    current_snapshot_rows: list[dict[str, object]] = []

    min_exchange_ts: pd.Timestamp | None = None
    max_exchange_ts: pd.Timestamp | None = None

    progress_total = max_rows if max_rows is not None else sum(pq.ParquetFile(p).metadata.num_rows for p in paths)
    progress = ProgressBar(progress_total)

    for chunk in iter_input_chunks(paths, chunk_size, max_rows):
        progress.update(total_rows, prefix="Profiling L3 feed ")
        chunk["event_type"] = chunk["event_type"].astype("string").str.lower()
        chunk["side"] = chunk["side"].astype("string").str.lower()
        chunk["ord_type"] = chunk["ord_type"].astype("string").str.lower()

        for exchange_ts, event_ts, event_type, side, price, qty, order_id, trade_id, ord_type in chunk.itertuples(
            index=False, name=None
        ):
            total_rows += 1
            event_type_str = str(event_type) if pd.notna(event_type) else "missing"
            raw_action_counts[event_type_str] += 1

            if pd.notna(exchange_ts):
                exchange_ts = pd.Timestamp(exchange_ts)
                min_exchange_ts = exchange_ts if min_exchange_ts is None else min(min_exchange_ts, exchange_ts)
                max_exchange_ts = exchange_ts if max_exchange_ts is None else max(max_exchange_ts, exchange_ts)
                if prev_exchange_ts is not None:
                    if exchange_ts < prev_exchange_ts:
                        exchange_reversal_count += 1
                    elif exchange_ts == prev_exchange_ts:
                        exchange_equal_count += 1
                prev_exchange_ts = exchange_ts
            if pd.notna(event_ts):
                event_ts = pd.Timestamp(event_ts)
                if prev_event_ts is not None:
                    if event_ts < prev_event_ts:
                        event_reversal_count += 1
                    elif event_ts == prev_event_ts:
                        event_equal_count += 1
                prev_event_ts = event_ts

            if event_type_str == "snapshot":
                if prev_event_type != "snapshot":
                    if current_snapshot_rows:
                        _finalize_snapshot_block(current_snapshot_rows, snapshot_block_idx, snapshot_block_rows)
                        current_snapshot_rows = []
                    if active_orders:
                        issue_counts["snapshot_censored_orders"] += len(active_orders)
                    active_orders = {}
                    bids.clear()
                    asks.clear()
                    snapshot_block_idx += 1
                if pd.isna(order_id) or pd.isna(price) or pd.isna(qty) or side not in ("buy", "sell"):
                    issue_counts["bad_snapshot_rows"] += 1
                    prev_event_type = event_type_str
                    continue
                order_id_str = str(order_id)
                price_float = float(price)
                qty_float = float(qty)
                existing_snapshot = active_orders.get(order_id_str)
                if existing_snapshot is not None:
                    old_book = bids if existing_snapshot.side == "buy" else asks
                    old_book.add_delta(existing_snapshot.price, -existing_snapshot.qty)
                active_orders[order_id_str] = VisibleOrder(
                    side=side,
                    price=price_float,
                    qty=qty_float,
                    birth_update_idx=update_idx,
                    birth_trade_idx=trade_idx,
                    birth_row_idx=total_rows,
                )
                book = bids if side == "buy" else asks
                book.add_delta(price_float, qty_float)
                current_snapshot_rows.append(
                    {
                        "exchange_timestamp": exchange_ts,
                        "side": side,
                        "price": price_float,
                        "qty": qty_float,
                        "order_id": order_id_str,
                    }
                )
                peak_active_orders = max(peak_active_orders, len(active_orders))
                prev_event_type = event_type_str
                continue

            if prev_event_type == "snapshot" and current_snapshot_rows:
                _finalize_snapshot_block(current_snapshot_rows, snapshot_block_idx, snapshot_block_rows)
                current_snapshot_rows = []
            prev_event_type = event_type_str

            if event_type_str == "trade":
                if pd.isna(price) or pd.isna(qty) or side not in ("buy", "sell"):
                    issue_counts["bad_trade_rows"] += 1
                    continue
                trade_idx += 1
                trade_sign = 1 if side == "buy" else -1
                price_float = float(price)
                qty_float = float(qty)
                visible_state = _current_visible_state(bids, asks)
                trade_rows.append(
                    {
                        "trade_idx": trade_idx,
                        "exchange_timestamp": exchange_ts,
                        "event_timestamp": event_ts,
                        "trade_id": int(trade_id) if pd.notna(trade_id) else None,
                        "trade_price": price_float,
                        "trade_qty": qty_float,
                        "trade_notional": price_float * qty_float,
                        "trade_side": side,
                        "trade_sign": trade_sign,
                        "ord_type": str(ord_type) if pd.notna(ord_type) else None,
                        "pre_update_idx": update_idx,
                        "cum_passive_signed_notional": cumulative_passive_signed_notional,
                        "cum_passive_abs_notional": cumulative_passive_abs_notional,
                        **visible_state,
                    }
                )
                continue

            if pd.isna(order_id):
                issue_counts["missing_order_id_rows"] += 1
                continue
            if side not in ("buy", "sell"):
                issue_counts["bad_side_rows"] += 1
                continue

            order_id_str = str(order_id)
            existing = active_orders.get(order_id_str)

            if event_type_str in ("add", "modify"):
                if pd.isna(price) or pd.isna(qty):
                    issue_counts["bad_upsert_rows"] += 1
                    continue
                price_float = float(price)
                qty_float = float(qty)
                if existing is not None and (
                    existing.side == side and existing.price == price_float and existing.qty == qty_float
                ):
                    issue_counts["idempotent_upserts"] += 1
                    continue

                old_signed = 0.0
                if existing is not None:
                    old_sign = 1 if existing.side == "buy" else -1
                    old_signed = old_sign * existing.price * existing.qty
                    old_book = bids if existing.side == "buy" else asks
                    old_book.add_delta(existing.price, -existing.qty)
                new_sign = 1 if side == "buy" else -1
                new_signed = new_sign * price_float * qty_float
                delta_signed = new_signed - old_signed
                delta_abs = abs(delta_signed)

                update_idx += 1
                effective_action_counts[event_type_str] += 1
                cumulative_passive_signed_notional += delta_signed
                cumulative_passive_abs_notional += delta_abs

                new_book = bids if side == "buy" else asks
                new_book.add_delta(price_float, qty_float)
                active_orders[order_id_str] = VisibleOrder(
                    side=side,
                    price=price_float,
                    qty=qty_float,
                    birth_update_idx=existing.birth_update_idx if existing is not None else update_idx,
                    birth_trade_idx=existing.birth_trade_idx if existing is not None else trade_idx,
                    birth_row_idx=existing.birth_row_idx if existing is not None else total_rows,
                    modified_count=(
                        existing.modified_count + 1 if existing is not None and event_type_str == "modify" else existing.modified_count
                        if existing is not None
                        else 0
                    ),
                )
                passive_writer.append(
                    {
                        "update_idx": update_idx,
                        "trade_idx": trade_idx,
                        "event_type": event_type_str,
                        "side": side,
                        "price": price_float,
                        "qty": qty_float,
                        "delta_signed_notional": delta_signed,
                        "delta_abs_notional": delta_abs,
                    }
                )
                peak_active_orders = max(peak_active_orders, len(active_orders))
                continue

            if event_type_str == "delete":
                if existing is None:
                    issue_counts["orphan_deletes"] += 1
                    continue
                old_sign = 1 if existing.side == "buy" else -1
                delta_signed = -old_sign * existing.price * existing.qty
                delta_abs = abs(delta_signed)
                old_book = bids if existing.side == "buy" else asks
                old_book.add_delta(existing.price, -existing.qty)
                update_idx += 1
                effective_action_counts[event_type_str] += 1
                cumulative_passive_signed_notional += delta_signed
                cumulative_passive_abs_notional += delta_abs
                passive_writer.append(
                    {
                        "update_idx": update_idx,
                        "trade_idx": trade_idx,
                        "event_type": event_type_str,
                        "side": existing.side,
                        "price": existing.price,
                        "qty": existing.qty,
                        "delta_signed_notional": delta_signed,
                        "delta_abs_notional": delta_abs,
                    }
                )
                completed_writer.append(
                    {
                        "side": existing.side,
                        "birth_price": existing.price,
                        "birth_qty": existing.qty,
                        "birth_update_idx": existing.birth_update_idx,
                        "death_update_idx": update_idx,
                        "birth_trade_idx": existing.birth_trade_idx,
                        "death_trade_idx": trade_idx,
                        "lifetime_updates": update_idx - existing.birth_update_idx,
                        "lifetime_trades": trade_idx - existing.birth_trade_idx,
                        "modified_count": existing.modified_count,
                    }
                )
                active_orders.pop(order_id_str, None)
                continue

            issue_counts["other_rows"] += 1

    if current_snapshot_rows:
        _finalize_snapshot_block(current_snapshot_rows, snapshot_block_idx, snapshot_block_rows)
    if active_orders:
        issue_counts["final_censored_orders"] += len(active_orders)

    progress.finish(prefix="Profiling L3 feed ")

    passive_writer.flush()
    completed_writer.flush()

    trades_df = pd.DataFrame(trade_rows)
    snapshots_df = pd.DataFrame(snapshot_block_rows)

    # Downstream reporting/plotting only ever read these four numeric columns
    # out of completed_orders (median/quantile/mean lifetime stats), so only
    # they are reloaded here - a full reload would repeat the same memory
    # blowup this streaming path exists to avoid.
    completed_cols = ["lifetime_updates", "lifetime_trades", "modified_count", "birth_qty"]
    completed_orders_df = (
        pd.read_csv(completed_writer.path, usecols=completed_cols)
        if completed_writer.row_count > 0
        else pd.DataFrame(columns=completed_cols)
    )

    if not trades_df.empty:
        trades_df["dt"] = pd.to_datetime(trades_df["exchange_timestamp"], utc=True)
        trades_df["hour_utc"] = trades_df["dt"].dt.floor("h")
    if not snapshots_df.empty:
        snapshots_df["dt"] = pd.to_datetime(snapshots_df["exchange_timestamp"], utc=True)
        snapshots_df["spread_bps"] = (snapshots_df["spread"] / ((snapshots_df["best_bid"] + snapshots_df["best_ask"]) / 2.0)) * 10_000

    return {
        "trades_df": trades_df,
        "passive_row_count": passive_writer.row_count,
        "passive_csv_path": passive_writer.path,
        "completed_orders_df": completed_orders_df,
        "completed_orders_csv_path": completed_writer.path,
        "snapshots_df": snapshots_df,
        "raw_action_counts": raw_action_counts,
        "effective_action_counts": effective_action_counts,
        "issue_counts": issue_counts,
        "total_rows": total_rows,
        "effective_update_count": update_idx,
        "trade_count": trade_idx,
        "snapshot_block_count": snapshot_block_idx,
        "peak_active_orders": peak_active_orders,
        "min_exchange_ts": min_exchange_ts,
        "max_exchange_ts": max_exchange_ts,
        "exchange_reversal_count": exchange_reversal_count,
        "exchange_equal_count": exchange_equal_count,
        "event_reversal_count": event_reversal_count,
        "event_equal_count": event_equal_count,
    }
