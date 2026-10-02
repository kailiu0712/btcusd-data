"""Loader for the processed Kraken level-3 parquet files (``KrakenProcessed/<PAIR>/<date>.parquet``).

File layout (one row per feed message)
--------------------------------------
symbol             'SOL_USD'
received_at_ns     collector receive time (int64 ns); monotonic over the file.
exchange_timestamp Kraken's message time.  Monotonic inside the book channel
                   and inside the trade channel, but the two channels lag each
                   other by seconds in receive order.  The replay sorts on this
                   column (stable) so that events are applied in exchange time.
event_timestamp    the order's own time: when it was placed (snapshot / delete
                   rows carry the original placement time, which is how FIFO
                   priority is recovered from a snapshot).
event_type         snapshot | add | modify | delete | trade
side               buy | sell   (for a trade: the taker side)
price, qty         floats.  modify.qty is the NEW remaining quantity, not a delta.
                   delete.qty is the remaining quantity at deletion (0 when the
                   order was fully filled).
order_id           Kraken order id (string); NaN on trade rows.
trade_id, ord_type trade rows only.

Feed semantics learned from the data (see docs/historical_validation.md)
-----------------------------------------------------------------------
* A 'snapshot' block is the full book restricted to the top 100 price
  levels per side.  A new block arrives every 1-4 minutes; it is a hard
  re-sync point.
* A snapshot follows a collector reconnect, and the book channel is silent
  while it reconnects: 2.6-4.3 s on 2026-08-04 (3 reconnects in 24 h) but
  30-117 s on 2026-07-04 (168 reconnects, the first collection run).
  ``gap_s`` on each checkpoint records this and the report separates clean
  snapshots (gap <= 1 s) from the rest.
* Kraken does not send a delete when an order leaves the 100-level window,
  so a reconstructed book holds deeper orders than the next snapshot;
  snapshot comparisons are restricted to the snapshot's price range.
* A day file is cut at midnight, so it starts mid-session without a
  snapshot (2026-08-04: first snapshot at 09:10).  Events before the first
  snapshot are skipped by default (``wait_for_snapshot``).
* Orders that enter the 100-level window are sent as 'add' with their
  original event_timestamp; orders that leave it are sent as 'delete'.
  So an order id can be added more than once during a day and that is
  not a data error.
* A price amendment is delete + add with the same order id.
* A quantity amendment or a partial fill is 'modify' (same id, new qty).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

SIDE_CODE = {"buy": 1, "sell": -1}
ETYPE_CODE = {"snapshot": 0, "add": 1, "modify": 2, "delete": 3, "trade": 4}
SNAPSHOT, ADD, MODIFY, DELETE, TRADE = 0, 1, 2, 3, 4


@dataclass(slots=True)
class DayTable:
    """Column arrays for one day, in replay order (received_at_ns)."""

    n: int
    etype: np.ndarray  # int8, ETYPE_CODE
    side: np.ndarray  # int8, +1 buy / -1 sell
    price: np.ndarray  # float64
    qty: np.ndarray  # float64
    order_id: list  # str or None
    trade_id: np.ndarray  # int64, -1 when absent
    recv_ns: np.ndarray  # int64
    exch_ns: np.ndarray  # int64
    orig_ns: np.ndarray  # int64 (event_timestamp)
    block: np.ndarray  # int32, snapshot block number for snapshot rows, -1 otherwise
    symbol: str
    path: str
    n_dup_trades: int = 0  # trade rows dropped as re-delivered duplicates (same trade_id)


def load_day(path: str | Path, limit: int | None = None) -> DayTable:
    """Read one parquet file and return flat arrays in replay order."""
    df = pd.read_parquet(path)
    if limit is not None:
        df = df.iloc[:limit]
    return from_dataframe(df, str(path))


def from_dataframe(df: pd.DataFrame, path: str = "<memory>") -> DayTable:
    """Same as ``load_day`` for a DataFrame with the parquet columns (tests)."""
    # Replay order = exchange_timestamp (stable, so ties keep the collector's
    # receive order).  The book and trade channels lag each other by seconds in
    # receive order; exchange time puts a trade next to the maker events it
    # caused (same microsecond) and a snapshot next to the book events around it.
    df = df.sort_values("received_at_ns", kind="stable")
    # Kraken's trade channel re-sends its recent trades on every (re)subscribe,
    # so a reconnecting collector records some trades twice (250 of 13,486 on
    # 2026-08-04, median 3.5 min apart).  Keep the first copy of each trade_id.
    is_trade = (df["event_type"].astype(str) == "trade").to_numpy()
    dup = is_trade & df["trade_id"].duplicated(keep="first").to_numpy()
    n_dup_trades = int(dup.sum())
    df = df[~dup]
    df["_ens"] = _to_ns(df["exchange_timestamp"])
    # Within one exchange timestamp Kraken publishes the resting remainder of a
    # marketable order ('add') BEFORE the maker it consumed ('delete'/'modify'),
    # so apply reductions first, then adds.  Rank: trade 0, modify/delete 1, add 2.
    df["_rank"] = df["event_type"].astype(str).map({"trade": 0, "modify": 1, "delete": 1, "add": 2, "snapshot": 3})
    df = df.sort_values(["_ens", "_rank"], kind="stable").drop(columns=["_ens", "_rank"]).reset_index(drop=True)

    etype = df["event_type"].astype(str).map(ETYPE_CODE).to_numpy(dtype=np.int8)
    side = df["side"].astype(str).map(SIDE_CODE).to_numpy(dtype=np.int8)
    order_id = [None if (isinstance(o, float) and np.isnan(o)) or o is None or o is pd.NA else o
                for o in df["order_id"].tolist()]
    trade_id = df["trade_id"].fillna(-1).to_numpy(dtype=np.int64)
    recv_ns = df["received_at_ns"].to_numpy(dtype=np.int64)
    exch_ns = _to_ns(df["exchange_timestamp"])
    orig_ns = _to_ns(df["event_timestamp"])

    # number the snapshot blocks: one block = a run of snapshot rows sharing one exchange_timestamp
    block = np.full(len(df), -1, dtype=np.int32)
    snap = etype == SNAPSHOT
    if snap.any():
        codes, _ = pd.factorize(exch_ns[snap], sort=True)
        block[snap] = codes

    return DayTable(
        n_dup_trades=n_dup_trades,
        n=len(df),
        etype=etype,
        side=side,
        price=df["price"].to_numpy(dtype=np.float64),
        qty=df["qty"].to_numpy(dtype=np.float64),
        order_id=order_id,
        trade_id=trade_id,
        recv_ns=recv_ns,
        exch_ns=exch_ns,
        orig_ns=orig_ns,
        block=block,
        symbol=str(df["symbol"].iloc[0]) if len(df) else "",
        path=path,
    )


def _to_ns(col: pd.Series) -> np.ndarray:
    ts = pd.to_datetime(col, utc=True)
    return ts.astype("int64").to_numpy()


def feed_order_stats(t: DayTable) -> dict:
    """Ordering diagnostics: backwards timestamps and channel lag."""
    book = np.isin(t.etype, (ADD, MODIFY, DELETE))
    trade = t.etype == TRADE
    out = {"trade_duplicates_dropped": t.n_dup_trades}
    for name, mask in (("book", book), ("trade", trade)):
        ts = t.exch_ns[mask]
        out[f"{name}_rows"] = int(mask.sum())
        out[f"{name}_out_of_order"] = int((np.diff(ts) < 0).sum()) if len(ts) > 1 else 0
    lag = (t.recv_ns[book] - t.exch_ns[book]) / 1e9
    if len(lag):
        out["book_lag_s_p50"] = float(np.percentile(lag, 50))
        out["book_lag_s_p99"] = float(np.percentile(lag, 99))
    return out
