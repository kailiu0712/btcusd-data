"""
One-second exchange-clock grid built from the top-of-book tape.

Three things in the module need a regular clock-time series over the whole
sample: realised volatility and returns for the stress covariates, cumulative
order-flow imbalance over a 10 s look-back, and the time-weighted quoted spread
that Test 6 averages across events.  All three are built here, once.

Two properties matter and are enforced by the kernel below.

*Time weighting is real.*  A quote-tape row is a *state*, not an observation:
it holds from its own exchange timestamp until the next change.  A state that
spans a second boundary contributes to both seconds in proportion, so the
per-second spread is genuinely time-weighted rather than an average over
updates.  On this feed the two differ a lot - the book is one tick wide most of
the *time* but much less often per *update*.

*Gaps are holes, not flat lines.*  A dwell longer than ``GAP_NS`` is attributed
only for its first ``GAP_NS``; the seconds beyond it keep zero weight and are
reported as uncovered.  Nothing is forward-filled across a feed interruption or
across the Jul 14 hole in the sample.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from numba import njit

from . import rpconfig as rc

# Column layout of the per-second value matrix.
SG_W = 0            # exchange-time weight attributed to the second, ns
SG_SPREAD_TW = 1    # sum of spread_bps * dt
SG_MID_TW = 2       # sum of mid * dt
SG_DEPTH_B_TW = 3   # sum of bid depth (10 bps band) * dt
SG_DEPTH_A_TW = 4
SG_MID_LAST = 5     # last mid whose state starts in this second
SG_MID_FIRST = 6
SG_OFI = 7          # summed Cont-Kukanov-Stoikov order-flow imbalance
SG_NQ = 8           # quote updates starting in this second
SG_MAXDWELL = 9     # longest state dwell starting in this second, ns
SG_LEN = 10

SG_COLUMNS = ["w_ns", "spread_bps_tw", "mid_tw", "depth_bid_tw", "depth_ask_tw",
              "mid_last", "mid_first", "ofi", "n_quotes", "max_dwell_ns"]

CACHE = rc.CACHE_DIR / "full" / "second_grid.npz"


@njit(cache=True, nogil=True)
def _build(exch, bid_tick, ask_tick, bid_qty, ask_qty, bid_depth, ask_depth,
           out, sec0, tick_size, gap_ns):
    """Accumulate the quote tape into a dense one-second grid."""
    n = exch.shape[0]
    n_sec = out.shape[0]
    for i in range(n):
        bt = bid_tick[i]
        at = ask_tick[i]
        if bt < 0 or at <= bt:
            continue
        bp = bt * tick_size
        ap = at * tick_size
        mid = 0.5 * (bp + ap)
        spread = (ap - bp) / mid * 1.0e4

        # Order-flow imbalance against the previous top of book.
        if i > 0:
            pbt = bid_tick[i - 1]
            pat = ask_tick[i - 1]
            e = 0.0
            if bt >= pbt:
                e += bid_qty[i]
            if bt <= pbt:
                e -= bid_qty[i - 1]
            if at <= pat:
                e -= ask_qty[i]
            if at >= pat:
                e += ask_qty[i - 1]
        else:
            e = 0.0

        t0 = exch[i]
        t1 = exch[i + 1] if i + 1 < n else t0
        dwell = t1 - t0
        if dwell < 0:
            dwell = 0
        capped = dwell if dwell <= gap_ns else gap_ns

        s = (t0 // 1000000000) - sec0
        if s < 0 or s >= n_sec:
            continue
        out[s, SG_NQ] += 1.0
        out[s, SG_OFI] += e
        out[s, SG_MID_LAST] = mid
        if out[s, SG_MID_FIRST] == 0.0:
            out[s, SG_MID_FIRST] = mid
        if dwell > out[s, SG_MAXDWELL]:
            out[s, SG_MAXDWELL] = float(dwell)

        # Spread the dwell across the seconds it covers.
        remaining = capped
        cur = t0
        si = s
        while remaining > 0 and si < n_sec:
            edge = (sec0 + si + 1) * 1000000000
            take = edge - cur
            if take > remaining:
                take = remaining
            w = float(take)
            out[si, SG_W] += w
            out[si, SG_SPREAD_TW] += spread * w
            out[si, SG_MID_TW] += mid * w
            out[si, SG_DEPTH_B_TW] += bid_depth[i] * w
            out[si, SG_DEPTH_A_TW] += ask_depth[i] * w
            remaining -= take
            cur = edge
            si += 1


def build(quotes: pd.DataFrame, tick_size: float) -> dict:
    """Build (and return) the dense one-second grid from a quote tape."""
    exch = quotes["exch_ns"].to_numpy(np.int64)
    sec0 = int(exch[0] // 1_000_000_000)
    sec1 = int(exch[-1] // 1_000_000_000) + 2
    n_sec = sec1 - sec0
    out = np.zeros((n_sec, SG_LEN), dtype=np.float64)
    _build(exch,
           quotes["bid_tick"].to_numpy(np.int64),
           quotes["ask_tick"].to_numpy(np.int64),
           quotes["bid_qty"].to_numpy(np.float64),
           quotes["ask_qty"].to_numpy(np.float64),
           quotes["bid_depth"].to_numpy(np.float64),
           quotes["ask_depth"].to_numpy(np.float64),
           out, sec0, tick_size, rc.GAP_NS)
    return {"sec0": np.int64(sec0), "values": out}


def save(grid: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(CACHE, sec0=grid["sec0"], values=grid["values"])


def load() -> dict:
    with np.load(CACHE) as data:
        return {"sec0": int(data["sec0"]), "values": data["values"]}


def exists() -> bool:
    return CACHE.exists()


# ---------------------------------------------------------------------------
# Derived series
# ---------------------------------------------------------------------------


def mid_series(grid: dict) -> tuple[np.ndarray, np.ndarray]:
    """Per-second mid and a covered mask.

    A second is covered when some quote state actually started inside it.  The
    mid used is the last such state's, which is the closest thing to a
    "price at the end of second k" this feed supports.
    """
    v = grid["values"]
    mid = v[:, SG_MID_LAST].copy()
    covered = (v[:, SG_NQ] > 0) & (mid > 0)
    return mid, covered


def spread_series(grid: dict) -> tuple[np.ndarray, np.ndarray]:
    """Per-second time-weighted quoted spread in bps, and a covered mask."""
    v = grid["values"]
    w = v[:, SG_W]
    covered = w > 0
    spread = np.full(len(w), np.nan)
    spread[covered] = v[covered, SG_SPREAD_TW] / w[covered]
    return spread, covered


def rolling_vol_and_return(mid: np.ndarray, covered: np.ndarray,
                           window_s: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Realised volatility and signed return of the previous ``window_s`` seconds.

    Both end at the *previous* second, so a value indexed at second ``k`` uses
    only information available before second ``k`` begins.  Returns are formed
    only between adjacent covered seconds; uncovered seconds contribute no
    return rather than a synthetic zero.
    """
    n = len(mid)
    logm = np.full(n, np.nan)
    logm[covered] = np.log(mid[covered])

    pair = covered[1:] & covered[:-1]
    ret = np.zeros(n)
    ret[1:][pair] = logm[1:][pair] - logm[:-1][pair]
    ok = np.zeros(n)
    ok[1:][pair] = 1.0

    c1 = np.concatenate([[0.0], np.cumsum(ret)])
    c2 = np.concatenate([[0.0], np.cumsum(ret * ret)])
    cn = np.concatenate([[0.0], np.cumsum(ok)])

    idx = np.arange(n)
    lo = np.maximum(idx - window_s, 0)
    s1 = c1[idx] - c1[lo]
    s2 = c2[idx] - c2[lo]
    cnt = cn[idx] - cn[lo]

    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(cnt > 0, s1 / np.maximum(cnt, 1), np.nan)
        var = np.where(cnt > 1, s2 / np.maximum(cnt, 1) - mean ** 2, np.nan)
        vol_bps = np.sqrt(np.maximum(var, 0.0)) * 1e4

    # Signed return over the window, from the last covered second at or before
    # ``k - window_s`` to the last covered second before ``k``.
    ret_bps = np.full(n, np.nan)
    valid = cnt >= max(2, window_s // 2)
    ret_bps[valid] = s1[valid] * 1e4

    vol_bps[cnt < max(2, window_s // 2)] = np.nan
    return vol_bps, ret_bps, cnt


def rolling_sum(x: np.ndarray, window_s: int) -> np.ndarray:
    """Sum of ``x`` over the ``window_s`` seconds strictly before each second."""
    c = np.concatenate([[0.0], np.cumsum(x)])
    idx = np.arange(len(x))
    lo = np.maximum(idx - window_s, 0)
    return c[idx] - c[lo]
