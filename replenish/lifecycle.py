"""
Turning the windowed L3 tape into atomic liquidity events, and telling
cancellations apart from fills.

The feed reports a consumed maker order the same way it reports a cancelled
one: a ``delete`` if it was fully taken, a ``modify`` with reduced quantity if
it was partly taken.  Counting those as cancellations would say the book was
pulled when it was in fact bought, which is the single easiest way to get a
liquidity-replenishment study wrong.

The fix is to match removals against the trade rows.  Both channels carry the
matching engine's own timestamp, so a passive removal and the fill that caused
it share a side, a price and (to within a tolerance) an exchange timestamp.
Quantity is consumed from the trade, so a fill can only ever be claimed once
and a partial fill leaves the rest of the removal as a genuine cancellation.
The share of traded quantity the matcher manages to place is reported, so the
reader can see how much of the decomposition rests on it.

Each book row is reduced to at most two atomic effects - a removal of what was
resting and an addition of what is now resting - which handles price-changing
amendments correctly: the removal is booked at the old price, the addition at
the new one.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from numba import njit

from . import pass2_windows as p2
from . import rpconfig as rc

ET_ADD, ET_MODIFY, ET_DELETE, ET_TRADE = 0, 1, 2, 3
SIDE_BID, SIDE_ASK = 0, 1

KIND_ADD, KIND_CANCEL, KIND_EXEC = 0, 1, 2
KIND_NAMES = ("add", "cancel", "execution")

#: Only these columns of the windowed tape are ever needed.  Receipt time, the
#: packet index and the touch prices are written for auditability but are not
#: read here, and the tape is large enough that leaving them out matters.
LIFECYCLE_LOAD_COLUMNS = ['exch_ns', 'order_key', 'etype', 'side', 'tick', 'tick_prev', 'qty', 'qty_prev', 'mid']


@dataclass(slots=True)
class AtomicEvents:
    """Flat, exchange-time-sorted liquidity events near the touch."""

    exch: np.ndarray        # int64
    side: np.ndarray        # int8
    tick: np.ndarray        # int32
    qty: np.ndarray         # float64, always positive
    kind: np.ndarray        # int8, KIND_*
    mid: np.ndarray         # float64, mid at the previous packet close
    order_key: np.ndarray   # int64, 0 for trade-derived rows
    diagnostics: dict

    def off_bps(self) -> np.ndarray:
        """Distance of the event's price inside its own side of the book."""
        px = self.tick.astype(np.float64) * rc.TICK_SIZE
        with np.errstate(invalid="ignore", divide="ignore"):
            off = np.where(self.side == SIDE_BID,
                           (self.mid - px) / self.mid * 1e4,
                           (px - self.mid) / self.mid * 1e4)
        return off


@njit(cache=True, nogil=True)
def _attribute(rem_exch, rem_side, rem_tick, rem_qty, exec_out,
               tr_exch, tr_pside, tr_tick, tr_left, tol):
    """Claim each removal against the fills that share its side/price/time."""
    n = rem_exch.shape[0]
    m = tr_exch.shape[0]
    lo = 0
    for i in range(n):
        t = rem_exch[i]
        while lo < m and tr_exch[lo] < t - tol:
            lo += 1
        need = rem_qty[i]
        j = lo
        while j < m and tr_exch[j] <= t + tol:
            if (tr_left[j] > 0.0 and tr_tick[j] == rem_tick[i]
                    and tr_pside[j] == rem_side[i]):
                take = tr_left[j] if tr_left[j] < need else need
                tr_left[j] -= take
                exec_out[i] += take
                need -= take
                if need <= 1e-12:
                    break
            j += 1


def build(tape: pd.DataFrame | None = None) -> AtomicEvents:
    """Load the windowed lifecycle tape and reduce it to atomic events."""
    if tape is None:
        tape = p2.load_lifecycle(LIFECYCLE_LOAD_COLUMNS)

    etype = tape["etype"].to_numpy(np.int8)
    side = tape["side"].to_numpy(np.int8)
    tick = tape["tick"].to_numpy(np.int32)
    tick_prev = tape["tick_prev"].to_numpy(np.int32)
    qty = tape["qty"].to_numpy(np.float64)
    qty_prev = tape["qty_prev"].to_numpy(np.float64)
    exch = tape["exch_ns"].to_numpy(np.int64)
    mid = tape["mid"].to_numpy(np.float64)
    okey = tape["order_key"].to_numpy(np.int64)

    is_trade = etype == ET_TRADE
    is_book = ~is_trade
    new_qty = np.where(etype == ET_DELETE, 0.0, qty)
    same_price = is_book & (tick_prev == tick) & (tick_prev >= 0)
    had_rest = is_book & (tick_prev >= 0)

    # In-place change at one price nets out; everything else splits into a
    # removal at the old price and an addition at the new one.
    net = np.where(same_price, new_qty - qty_prev, 0.0)

    add_qty = np.where(same_price, np.maximum(net, 0.0), new_qty)
    add_ok = is_book & (add_qty > 0)

    rem_qty = np.where(same_price, np.maximum(-net, 0.0),
                       np.where(had_rest, qty_prev, 0.0))
    rem_ok = is_book & (rem_qty > 0)

    # Removals first: they are what has to be split into fills and cancels.
    r_exch, r_side = exch[rem_ok], side[rem_ok]
    r_tick = np.where(same_price[rem_ok], tick[rem_ok], tick_prev[rem_ok]).astype(np.int32)
    r_qty = rem_qty[rem_ok]
    r_mid, r_key = mid[rem_ok], okey[rem_ok]

    order = np.argsort(r_exch, kind="mergesort")
    r_exch, r_side, r_tick, r_qty = (r_exch[order], r_side[order],
                                     r_tick[order], r_qty[order])
    r_mid, r_key = r_mid[order], r_key[order]

    t_exch = exch[is_trade]
    t_pside = (1 - side[is_trade]).astype(np.int8)   # side consumed by the fill
    t_tick = tick[is_trade]
    t_qty = qty[is_trade]
    t_order = np.argsort(t_exch, kind="mergesort")
    t_exch, t_pside, t_tick, t_qty = (t_exch[t_order], t_pside[t_order],
                                      t_tick[t_order], t_qty[t_order])

    t_left = t_qty.copy()
    exec_qty = np.zeros(len(r_exch))
    _attribute(r_exch, r_side, r_tick, r_qty, exec_qty,
               t_exch, t_pside, t_tick, t_left,
               np.int64(rc.FILL_MATCH_TOLERANCE_NS))
    cancel_qty = np.maximum(r_qty - exec_qty, 0.0)

    # Diagnostic: how much of the traded quantity found a passive removal.
    px = t_tick.astype(np.float64) * rc.TICK_SIZE
    t_mid = mid[is_trade][t_order]
    with np.errstate(invalid="ignore", divide="ignore"):
        t_off = np.where(t_pside == SIDE_BID, (t_mid - px) / t_mid * 1e4,
                         (px - t_mid) / t_mid * 1e4)
    inband = np.isfinite(t_off) & (t_off <= rc.LIFECYCLE_BAND_BPS * 0.8) & (t_off >= -1.0)
    diagnostics = {
        "lifecycle_rows": int(len(tape)),
        "trade_rows": int(is_trade.sum()),
        "book_rows": int(is_book.sum()),
        "removal_events": int(rem_ok.sum()),
        "addition_events": int(add_ok.sum()),
        "traded_btc_total": float(t_qty.sum()),
        "traded_btc_matched": float((t_qty - t_left).sum()),
        "matched_share_all": float((t_qty - t_left).sum() / t_qty.sum())
        if t_qty.sum() > 0 else np.nan,
        "matched_share_in_band": float((t_qty[inband] - t_left[inband]).sum()
                                       / t_qty[inband].sum())
        if t_qty[inband].sum() > 0 else np.nan,
        "executed_btc_attributed": float(exec_qty.sum()),
        "cancelled_btc_attributed": float(cancel_qty.sum()),
        "price_changing_amendments": int(
            (is_book & (tick_prev >= 0) & (tick_prev != tick)).sum()),
        "fill_match_tolerance_ns": int(rc.FILL_MATCH_TOLERANCE_NS),
    }

    # Assemble the three streams into one sorted table.
    a_exch = exch[add_ok]
    parts_exch = [a_exch, r_exch, r_exch]
    parts_side = [side[add_ok], r_side, r_side]
    parts_tick = [tick[add_ok], r_tick, r_tick]
    parts_qty = [add_qty[add_ok], cancel_qty, exec_qty]
    parts_kind = [np.full(len(a_exch), KIND_ADD, np.int8),
                  np.full(len(r_exch), KIND_CANCEL, np.int8),
                  np.full(len(r_exch), KIND_EXEC, np.int8)]
    parts_mid = [mid[add_ok], r_mid, r_mid]
    parts_key = [okey[add_ok], r_key, r_key]

    e = np.concatenate(parts_exch)
    order = np.argsort(e, kind="mergesort")
    ev = AtomicEvents(
        exch=e[order],
        side=np.concatenate(parts_side)[order],
        tick=np.concatenate(parts_tick)[order],
        qty=np.concatenate(parts_qty)[order],
        kind=np.concatenate(parts_kind)[order],
        mid=np.concatenate(parts_mid)[order],
        order_key=np.concatenate(parts_key)[order],
        diagnostics=diagnostics,
    )
    keep = ev.qty > 0
    return AtomicEvents(ev.exch[keep], ev.side[keep], ev.tick[keep],
                        ev.qty[keep], ev.kind[keep], ev.mid[keep],
                        ev.order_key[keep], diagnostics)


# ---------------------------------------------------------------------------


@njit(cache=True, nogil=True)
def bin_events(shock_exch, shock_group, n_group,
               ev_exch, ev_kind, ev_qty, ev_off, ev_side,
               pre_ns, post_ns, bin_ns, band_bps, acc):
    """Accumulate BTC by (group, bin, kind) for bid-side events inside the band."""
    n_shock = shock_exch.shape[0]
    n_ev = ev_exch.shape[0]
    n_bin = acc.shape[1]
    lo = 0
    for i in range(n_shock):
        t0 = shock_exch[i] - pre_ns
        t1 = shock_exch[i] + post_ns
        while lo < n_ev and ev_exch[lo] < t0:
            lo += 1
        j = lo
        g = shock_group[i]
        if g < 0:
            continue
        while j < n_ev and ev_exch[j] < t1:
            if ev_side[j] == 0 and 0.0 <= ev_off[j] <= band_bps:
                b = int((ev_exch[j] - t0) // bin_ns)
                if 0 <= b < n_bin:
                    acc[g, b, ev_kind[j]] += ev_qty[j]
            j += 1
