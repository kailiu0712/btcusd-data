"""
Reading a run written by ``main.py``.

A run directory holds the exchange's LOBSTER message tape ``message.csv``
(columns: time µs, event type 1 submit / 2 partial cancel / 3 delete /
4 execute, order id, lots, price × 10 000, side of the resting order +1 bid /
-1 ask; see docs/event_tape_schema.md), ``meta.json``, and the liquidation
bot's ``metaorders.csv``, ``children.csv`` (best quotes just before each
child) and ``fills.csv``.

``load(d)`` replays the tape into the book: best bid and ask after every
event, and the best ``DEPTH`` levels per side once a second.  Runs recorded
before the tape replaced the book observer carry ``book.npz`` instead (the
observer's samples); they load into the same ``Run``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

ROOT = Path(__file__).resolve().parents[1]
PAIR_COLORS = {"coinbase_btc": "#0E9E6E", "coinbase_sol": "#B5179E",
               "kraken_btc": "#2A78D6", "kraken_sol": "#DE6C06"}
DEPTH = 20          # levels per side kept in the once-a-second snapshots
SNAPSHOT_S = 1.0
HOUR_US = 3_600_000_000


@dataclass
class Run:
    meta: dict
    t: np.ndarray            # times of the book states below, datetime64[us]
    bid: np.ndarray          # best bid after each state, USD (nan if a side is empty)
    ask: np.ndarray
    depth_t: np.ndarray      # snapshot times, datetime64[us]
    bid_lots: np.ndarray     # (snapshots, DEPTH) lots per level from the best
    ask_lots: np.ndarray
    metaorders: pd.DataFrame
    children: pd.DataFrame
    fills: pd.DataFrame
    tape: np.ndarray | None  # raw message tape (None for observer-era runs)

    @property
    def mid(self) -> np.ndarray:
        return (self.bid + self.ask) / 2

    @property
    def usd_per_tick(self) -> float:
        return self.meta["tick_size"] * self.meta["price_unit"]

    @property
    def spread_ticks(self) -> np.ndarray:
        return np.round((self.ask - self.bid) / self.usd_per_tick)

    def asof(self, times, values=None):
        """Value at the last book state at or before each time."""
        values = self.mid if values is None else values
        i = np.searchsorted(self.t, _us(times), side="right") - 1
        return np.where(i >= 0, values[np.clip(i, 0, None)], np.nan)

    def after(self, times, values=None):
        """Value at the first book state at or after each time."""
        values = self.mid if values is None else values
        i = np.searchsorted(self.t, _us(times), side="left")
        return np.where(i < self.t.size, values[np.clip(i, 0, self.t.size - 1)], np.nan)


def _us(times):
    return np.asarray(pd.to_datetime(times).values, dtype="datetime64[us]")


def _realign(t_us: np.ndarray, start_us: int) -> np.ndarray:
    """The exchange stamps naive simulation times with ``datetime.timestamp()``,
    which reads them as local time: remove that whole-hour offset."""
    if not t_us.size:
        return t_us
    return t_us - round((t_us[0] - start_us) / HOUR_US) * HOUR_US


@njit(cache=True)
def _replay(typ, size, k, side, n, snap_at, depth):
    """Aggregate lots per price level event by event.  Returns the best bid and
    ask level after every event (-1 / n when a side is empty) and, after event
    snap_at[j], the best ``depth`` levels per side (level index, lots)."""
    bid = np.zeros(n, np.int64)
    ask = np.zeros(n, np.int64)
    bb = np.empty(typ.size, np.int64)
    ba = np.empty(typ.size, np.int64)
    m = snap_at.size
    bpx = np.full((m, depth), -1, np.int64)
    apx = np.full((m, depth), -1, np.int64)
    bl = np.zeros((m, depth), np.int64)
    al = np.zeros((m, depth), np.int64)
    best_b, best_a, j = -1, n, 0
    while j < m and snap_at[j] < 0:
        j += 1
    for i in range(typ.size):
        s = size[i] if typ[i] == 1 else -size[i]
        if side[i] == 1:
            bid[k[i]] += s
            if s > 0 and k[i] > best_b:
                best_b = k[i]
            while best_b >= 0 and bid[best_b] == 0:
                best_b -= 1
        else:
            ask[k[i]] += s
            if s > 0 and k[i] < best_a:
                best_a = k[i]
            while best_a < n and ask[best_a] == 0:
                best_a += 1
        bb[i] = best_b
        ba[i] = best_a
        while j < m and snap_at[j] == i:
            c, p = 0, best_b
            while c < depth and p >= 0:
                if bid[p] > 0:
                    bpx[j, c] = p
                    bl[j, c] = bid[p]
                    c += 1
                p -= 1
            c, p = 0, best_a
            while c < depth and p < n:
                if ask[p] > 0:
                    apx[j, c] = p
                    al[j, c] = ask[p]
                    c += 1
                p += 1
            j += 1
    return bb, ba, bpx, bl, apx, al


def _read(d: Path, name: str, dates=()) -> pd.DataFrame:
    p = d / name
    if not p.exists() or p.stat().st_size < 5:
        return pd.DataFrame()
    df = pd.read_csv(p)
    for c in dates:
        if c in df:
            df[c] = pd.to_datetime(df[c])
    return df


def load(d) -> Run:
    d = Path(d)
    meta = json.loads((d / "meta.json").read_text())
    usd = meta["tick_size"] * meta["price_unit"]
    start_us = int(np.datetime64(meta["start_time"], "us").astype(np.int64))
    stop_us = int(np.datetime64(meta["stop_time"], "us").astype(np.int64))
    tape = None
    if (d / "message.csv").exists():
        tape = pd.read_csv(d / "message.csv", header=None, dtype=np.int64).to_numpy()
        tape[:, 0] = _realign(tape[:, 0], start_us)
        ticks = np.round(tape[:, 4] / (10_000 * meta["tick_size"])).astype(np.int64)
        lo = int(ticks.min()) - 1
        n = int(ticks.max()) - lo + 2
        snap_us = np.arange(start_us, stop_us + 1, int(SNAPSHOT_S * 1e6), dtype=np.int64)
        snap_at = np.searchsorted(tape[:, 0], snap_us, side="right") - 1
        bb, ba, bpx, bl, apx, al = _replay(tape[:, 1], tape[:, 3], ticks - lo, tape[:, 5], n,
                                           snap_at, DEPTH)
        ok = (bb >= 0) & (ba < n)
        t = tape[:, 0].astype("datetime64[us]")
        bid = np.where(ok, (bb + lo) * usd, np.nan)
        ask = np.where(ok, (ba + lo) * usd, np.nan)
        depth_t, bid_lots, ask_lots = snap_us.astype("datetime64[us]"), bl, al
    else:   # observer-era run
        z = np.load(d / "book.npz")
        t_us = _realign(z["t_us"].astype(np.int64), start_us)
        bp, ap = z["bid_px"][:, 0].astype(float), z["ask_px"][:, 0].astype(float)
        ok = (bp >= 0) & (ap >= 0)
        t = t_us.astype("datetime64[us]")
        bid, ask = np.where(ok, bp * usd, np.nan), np.where(ok, ap * usd, np.nan)
        depth_t, bid_lots, ask_lots = t, z["bid_lots"], z["ask_lots"]
    return Run(meta=meta, t=t, bid=bid, ask=ask, depth_t=depth_t,
               bid_lots=bid_lots, ask_lots=ask_lots,
               metaorders=_read(d, "metaorders.csv", ("start",)),
               children=_read(d, "children.csv", ("time",)),
               fills=_read(d, "fills.csv", ("time",)), tape=tape)


def identical_before(a: Run, b: Run, t_cut) -> tuple[bool, int, str]:
    """Is the market the same in two runs until ``t_cut`` (the first liquidation)?

    With both tapes: every exchange event before ``t_cut`` must match.
    Otherwise: best bid and ask at the observer-era run's sample times."""
    cut = int(_us([t_cut])[0].astype(np.int64))
    if a.tape is not None and b.tape is not None:
        ea, eb = a.tape[a.tape[:, 0] < cut], b.tape[b.tape[:, 0] < cut]
        return bool(ea.shape == eb.shape and np.array_equal(ea, eb)), len(ea), "events"
    sampled = a if a.tape is None else b
    grid = sampled.t[sampled.t < _us([t_cut])[0]]
    same = all(np.array_equal(np.nan_to_num(a.asof(grid, va)), np.nan_to_num(b.asof(grid, vb)))
               for va, vb in ((a.bid, b.bid), (a.ask, b.ask)))
    return bool(same), len(grid), "observer samples"


def power_fit(x, y, lo=-1.0, hi=1.5):
    """y ~ A x^s by bounded 1-D search on signed y (the method of
    Stylized facts/sffacts/fact_meta_compare.fit_size); NaN at a boundary."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y) & (x > 0)
    x, y = x[ok], y[ok]
    if x.size < 3:
        return np.nan, np.nan
    slopes = np.linspace(lo, hi, int((hi - lo) * 1000) + 1)
    scale = np.exp(np.mean(np.log(x)))
    basis = (x[:, None] / scale) ** slopes[None, :]
    amp = np.maximum(0, (basis.T @ y) / np.sum(basis ** 2, axis=0))
    err = np.sum((y[:, None] - basis * amp) ** 2, axis=0)
    b = int(np.argmin(err))
    if not 0 < b < slopes.size - 1:
        return np.nan, np.nan
    return float(slopes[b]), float(amp[b] / scale ** slopes[b])


def style(ax):
    ax.grid(alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)
