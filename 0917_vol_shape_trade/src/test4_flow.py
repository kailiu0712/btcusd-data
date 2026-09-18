"""
TEST 4 - level-by-level liquidity arrival, cancellation and turnover.

For each exchange x asset x side x price-level rank 1..10: how much quantity
arrives, how much is removed, how much of the removal was bought rather than
pulled, and how fast that is relative to the quantity actually resting there.

What "a level" means, and why the flow is diffed by price rather than by rank
------------------------------------------------------------------------------
A level is a **current price rank from the touch**: L1 is the best quote, L2 the
second-best *price*, and so on.  Ranks therefore re-label themselves every time
the touch moves, and a naive rank-by-rank difference would read that re-labelling
as an enormous amount of liquidity arriving and leaving.  It is not: the same
orders are sitting at the same prices.

So the difference is taken **by price**, never by rank:

* two consecutive coherent book states are merged on tick;
* a tick whose quantity rose contributes an **add** of the increase, booked at
  that tick's rank in the **new** state;
* a tick whose quantity fell contributes a **removal** of the decrease, booked
  at that tick's rank in the **old** state;
* a tick whose quantity is unchanged contributes nothing, however far its rank
  moved.

That is exactly the prompt's rule, and it falls out of the method rather than
needing a special case.

Removals: bought or pulled
--------------------------
The feed reports a consumed maker order exactly as it reports a cancelled one -
a delete if fully taken, a reduced quantity if partly taken.  Counting those as
cancellations would say the book was pulled when it was in fact lifted.  Both
feeds carry a trade channel with a price, a size and an exchange timestamp, so
each removal is claimed against the fills that share its side, its price and its
timestamp to within ``FILL_MATCH_NS``; quantity is consumed from the trade, so a
fill is claimed once and a partial fill leaves the rest as a genuine
cancellation.  This is the attribution ``replenish/lifecycle.py`` uses, applied
here at the level-rank granularity.

**It works on one of the two feeds.**  Kraken places 97-98% of traded quantity
against a passive removal and the figure stops moving as the tolerance widens.
Coinbase places 7-23% and the figure is still climbing at a five-second
tolerance, because the collector conflates updates and a fill's removal is often
never written as its own state.  So ``removed_qty`` - every non-positive depth
change - is the quantity reported for both, ``cancelled_qty`` is a genuine
cancellation only where ``cancel_split_is_reliable`` is true, and on Coinbase it
is labelled non-executed depth removal.  The matched share is in
``level_flow_diagnostics.csv`` and the sweep behind this is in
``logs/test4_fill_tolerance.txt``.

Standardising by resting depth
------------------------------
Raw flow at L10 can exceed L1 simply because L10 holds more quantity.  The
exposure

    E_k = integral of Q_k(t) dt = sum_j Q_kj * dt_j

is accumulated exactly from the dwell time of every coherent state - not from
the 1 s sample used for test 1 - and the standardised rates are

    lambda_add_k = (added quantity at k) / E_k        [1/s]
    lambda_cancel_k = (cancelled quantity at k) / E_k [1/s]

lambda_cancel = 0.4/s means cancelled quantity per second runs at about 40% of
the quantity resting there.  Lot size cancels between numerator and denominator,
so the standardised rate is identical whether quantity is counted in base units
or in lots; it is left in base units.

Resolution, stated plainly
--------------------------
The unit of observation is one **coherent book state** - a packet close on
Kraken, a row on Coinbase - because that is the only state this project treats
as observable.  An add and a cancel at the same price inside a single packet
therefore net out and are not counted.  ``book_rows_per_packet`` in the
diagnostics bounds how much that can matter.

For Coinbase the feed publishes ten levels, so a price can leave the visible
window entirely when the book moves.  Disappearing off the edge is not a
cancellation, so flow is attributed only at prices inside **both** the old and
the new visible range.  The quantity left out that way is accumulated in
``unattributed_qty_window_edge``, so the share of movement the window edge
swallows is visible rather than assumed small.  Kraken's window is 100 levels,
so ranks 1-10 are effectively always inside it and the guard is switched off.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C          # noqa: E402
import cbpass                 # noqa: E402
import krpass                 # noqa: E402
from sfcore import book as bk   # noqa: E402
from sfcore import reader as rd  # noqa: E402

K = 10                       # ranks reported
MAXL = 128                   # ladder depth carried between states
HOUR_NS = 3_600_000_000_000

#: A passive removal and the fill that caused it share a side, a price and an
#: exchange timestamp to within this tolerance.  One value for both feeds - the
#: one ``replenish/rpconfig.py`` settled on - because a per-feed constant tuned
#: off the matched-share curve would be a number chosen to make a number look
#: better.
#:
#: What that curve shows (``logs/test4_fill_tolerance.txt``) decides how the
#: output is *labelled*, not how it is computed:
#:
#: * **Kraken** matches 98.3% (BTC) and 97.4% (SOL) of traded quantity to a
#:   passive removal at 1 ms, and widening to 200 ms adds 0.1-0.4 points.  It has
#:   plateaued; the executed-versus-cancelled split is real.
#: * **Coinbase** matches 6.5% (BTC) and 22.6% (SOL) at 1 ms and **never
#:   plateaus** - still climbing at 5 s.  That is not a clock offset.  The
#:   collector conflates ``l2update`` messages and materialises its book only
#:   when it writes a row, so a fill's removal is often never visible as its own
#:   state.  On that feed the split cannot be made at any tolerance, and
#:   ``cancelled_qty`` is reported as **non-executed depth removal** rather than
#:   as cancellation.
#:
#: ``removed_qty`` - every non-positive depth change, whatever caused it - is
#: the quantity that means the same thing on both feeds, and is what the
#: cross-market comparison uses.
FILL_MATCH_NS = int(1e6)

BID, ASK = 0, 1


# ---------------------------------------------------------------------------
# The accumulator
# ---------------------------------------------------------------------------


@njit(cache=True, inline="always")
def _closer(side, a, b):
    """Is tick ``a`` nearer the touch than tick ``b`` on this side?"""
    return a > b if side == BID else a < b


@njit(cache=True)
def _claim_fills(side, tick, need, pkt_exch, tol,
                 tr_exch, tr_side, tr_tick, tr_left, cursor):
    """Claim a removal against the fills that share its side/price/time."""
    m = tr_exch.shape[0]
    lo = cursor[0]
    while lo < m and tr_exch[lo] < pkt_exch - tol:
        lo += 1
    cursor[0] = lo
    got = 0.0
    j = lo
    while j < m and tr_exch[j] <= pkt_exch + tol:
        if tr_left[j] > 0.0 and tr_tick[j] == tick and tr_side[j] == side:
            take = tr_left[j] if tr_left[j] < need else need
            tr_left[j] -= take
            got += take
            need -= take
            if need <= 1e-12:
                break
        j += 1
    return got


@njit(cache=True)
def _step(p_tick, p_qty, p_n,          # previous ladder, rank order, (2, MAXL)
          n_tick, n_qty, n_n,          # new ladder, rank order
          dt_s, hour, pkt_exch, tol, edge_guard,
          tr_exch, tr_side, tr_tick, tr_left, cursor,
          expo, dwell, obs, addq, canq, exeq, adde, cane, skipq):
    """One transition between two coherent book states.

    ``edge_guard`` is 1 when the feed's visible window is shallow enough that a
    price can leave it (Coinbase); flow is then attributed only inside the
    overlap of the two windows.
    """
    # --- exposure: the previous state is what held over dt -----------------
    if dt_s > 0.0:
        dwell[hour] += dt_s
        for s in range(2):
            kk = p_n[s] if p_n[s] < K else K
            for k in range(kk):
                expo[hour, s, k] += p_qty[s, k] * dt_s
                obs[hour, s, k] += dt_s

    for s in range(2):
        # Furthest-from-touch tick still visible in each window.
        if edge_guard == 1 and p_n[s] > 0 and n_n[s] > 0:
            wp = p_tick[s, p_n[s] - 1]
            wn = n_tick[s, n_n[s] - 1]
            # The binding constraint is whichever window is shallower, i.e.
            # whose furthest visible tick sits nearer the touch.  Taking the
            # deeper one instead would leave the guard inert.
            worst = wn if _closer(s, wn, wp) else wp
            has_edge = True
        else:
            worst = 0
            has_edge = False

        i = 0
        j = 0
        while i < p_n[s] or j < n_n[s]:
            if i < p_n[s] and j < n_n[s] and p_tick[s, i] == n_tick[s, j]:
                d = n_qty[s, j] - p_qty[s, i]
                t = p_tick[s, i]
                r_old = i
                r_new = j
                i += 1
                j += 1
            elif j >= n_n[s] or (i < p_n[s] and _closer(s, p_tick[s, i], n_tick[s, j])):
                d = -p_qty[s, i]
                t = p_tick[s, i]
                r_old = i
                r_new = -1
                i += 1
            else:
                d = n_qty[s, j]
                t = n_tick[s, j]
                r_old = -1
                r_new = j
                j += 1

            if d == 0.0:
                continue
            # Outside the jointly visible range the quantity change is not
            # observed, so it is neither an add nor a cancel.
            if has_edge and _closer(s, worst, t):
                if d > 0.0 and r_new >= 0 and r_new < K:
                    skipq[s, r_new] += d
                elif d < 0.0 and r_old >= 0 and r_old < K:
                    skipq[s, r_old] += -d
                continue

            if d > 0.0:
                if 0 <= r_new < K:
                    addq[hour, s, r_new] += d
                    adde[hour, s, r_new] += 1.0
            else:
                rem = -d
                got = _claim_fills(s, t, rem, pkt_exch, tol,
                                   tr_exch, tr_side, tr_tick, tr_left, cursor)
                if 0 <= r_old < K:
                    exeq[hour, s, r_old] += got
                    cancel = rem - got
                    if cancel > 1e-15:
                        canq[hour, s, r_old] += cancel
                        cane[hour, s, r_old] += 1.0


@njit(cache=True)
def _carry(p_tick, p_qty, p_n, n_tick, n_qty, n_n):
    """Make the new state the previous one, copying only what exists."""
    for s in range(2):
        m = n_n[s]
        for k in range(m):
            p_tick[s, k] = n_tick[s, k]
            p_qty[s, k] = n_qty[s, k]
        p_n[s] = m


@njit(cache=True)
def _ladder_from_kernel(lv, ln, lq, out_tick, out_qty, n):
    """Copy the kernel's book into rank order: index 0 is the touch.

    ``n`` is written in place rather than returned: this runs once per packet
    close, tens of millions of times, and a fresh two-element array each time
    is pure allocator traffic.
    """
    for s in range(2):
        m = ln[s]
        if m > MAXL:
            m = MAXL
        for k in range(m):
            # Bids are stored ascending by tick, so the touch is the last one.
            idx = ln[s] - 1 - k if s == BID else k
            t = lv[s, idx]
            out_tick[s, k] = t
            out_qty[s, k] = lq[s, t]
        n[s] = m
    return n


def _new_acc(n_hours: int):
    z3 = lambda: np.zeros((n_hours, 2, K))          # noqa: E731
    return {
        "expo": z3(), "obs": z3(), "addq": z3(), "canq": z3(), "exeq": z3(),
        "adde": z3(), "cane": z3(), "dwell": np.zeros(n_hours),
        "skipq": np.zeros((2, K)),
    }


# ---------------------------------------------------------------------------
# Kraken: drive the shared kernel one packet at a time
# ---------------------------------------------------------------------------


def _trades_for(ds: C.Dataset) -> tuple:
    """Executions as (exch_ns, consumed side, tick, qty), sorted by time.

    Read from the raw files rather than the cached trade tape, because the
    cache drops the side column and this module needs it.

    **The two feeds label opposite sides of the same trade**, which is the kind
    of thing that silently inverts a result, so it is stated here and asserted
    below:

    * Kraken's ``side`` is the **aggressor**: ``buy`` means a buyer lifted the
      offer, so the side consumed is the ask.
    * Coinbase's ``trade_side`` is the **maker**: rows labelled ``BUY`` print at
      or below the prevailing bid 81% of the time and rows labelled ``SELL`` at
      or above the ask 87% of the time, so the label already names the side that
      was consumed.

    Getting this backwards would attribute every fill to the wrong side of the
    book and turn executions into cancellations wholesale, so the realised share
    of trades printing on the expected side is checked and returned.
    """
    lo, hi = C.day_bounds_ns(ds.dates)
    ex, sd, tk, qt, ok_side = [], [], [], [], []

    for fname in ds.files:
        path = C.DATA_DIR / fname
        if ds.is_l3:
            t = pq.ParquetFile(path).read(
                columns=["exchange_timestamp", "event_type", "side", "price",
                         "qty"]).to_pandas()
            t = t[t.event_type == "trade"]
            e = t["exchange_timestamp"].astype("int64").to_numpy()
            # reader's codes: buy = 0 = SIDE_BID.  Consumed side is the other.
            aggressor = t["side"].map({"buy": BID, "sell": ASK}).to_numpy()
            consumed = 1 - aggressor.astype(np.int64)
            px = t["price"].to_numpy(np.float64)
            q = t["qty"].to_numpy(np.float64)
        else:
            t = pq.ParquetFile(path).read(
                columns=["event_time", "is_trade", "trade_side", "trade_price",
                         "trade_size", "bid_px_0", "ask_px_0"]).to_pandas()
            t = t[t.is_trade.to_numpy(dtype=bool)]
            e = cbpass._ns(t["event_time"])
            # Coinbase labels the maker, i.e. the side consumed, directly.
            consumed = t["trade_side"].map({"BUY": BID, "SELL": ASK}).to_numpy()
            px = t["trade_price"].to_numpy(np.float64)
            q = t["trade_size"].to_numpy(np.float64)
            bb = t["bid_px_0"].to_numpy(np.float64)
            aa = t["ask_px_0"].to_numpy(np.float64)
            m = np.isfinite(bb) & np.isfinite(aa) & np.isfinite(px)
            if m.any():
                expect = np.where(consumed[m] == BID, px[m] <= bb[m],
                                  px[m] >= aa[m])
                ok_side.append(expect)
        keep = np.isfinite(px) & np.isfinite(q) & (q > 0) & (e >= lo) & (e < hi)
        keep &= np.isin(consumed, (BID, ASK))
        ex.append(e[keep])
        sd.append(consumed[keep].astype(np.int64))
        tk.append(np.rint(px[keep] / ds.tick_size).astype(np.int64))
        qt.append(q[keep])

    exch = np.concatenate(ex)
    side = np.concatenate(sd)
    tick = np.concatenate(tk)
    qty = np.concatenate(qt)
    o = np.argsort(exch, kind="mergesort")
    share = float(np.concatenate(ok_side).mean()) if ok_side else np.nan
    return exch[o], side[o], tick[o], qty[o], share


def run_kraken(ds: C.Dataset, tr, tol: int) -> dict:
    """Every coherent packet close, through the project's own reconstruction."""
    cfg = C.kernel_cfg(ds)
    st = bk.BookState(cfg)
    extras, nulls, logs = bk.null_extras(), krpass._nulls(), krpass._log_params(cfg)
    eval_lo, eval_hi = C.day_bounds_ns(ds.dates)
    base_hour = eval_lo // HOUR_NS
    n_hours = int((eval_hi - eval_lo) // HOUR_NS) + 2
    acc = _new_acc(n_hours)

    tr_exch, tr_side, tr_tick, tr_qty = tr[:4]
    tr_left = tr_qty.copy()
    cursor = np.zeros(1, np.int64)

    p_tick = np.zeros((2, MAXL), np.int64)
    p_qty = np.zeros((2, MAXL))
    p_n = np.zeros(2, np.int64)
    n_tick = np.zeros((2, MAXL), np.int64)
    n_qty = np.zeros((2, MAXL))
    nn = np.zeros(2, np.int64)
    prev_exch = -1

    files = []
    if ds.warmup_file:
        files.append((C.DATA_DIR / ds.warmup_file, False))
    files.extend((C.DATA_DIR / f, True) for f in ds.files)

    diag = {"packets": 0, "book_rows": 0, "states": 0, "skipped_snapshot": 0}
    prev_etype_last = -1

    for path, measured in files:
        for rbatch in pq.ParquetFile(path).iter_batches(
                batch_size=C.READ_BATCH_ROWS, columns=rd.READ_COLUMNS):
            b = rd.decode_batch(rbatch, cfg.TICK_SIZE)
            n = b.n
            if n == 0:
                continue
            arrays = (b.recv_ns, b.exch_ns, b.etype, b.side, b.tick, b.qty, b.oid)
            cap = n + 8
            q_ts = np.zeros((cap, 2), np.int64)
            q_val = np.zeros((cap, 8), np.float32)
            q_count = np.zeros(1, np.int64)

            if not measured:
                krpass._call(st, cfg, *arrays, n, q_ts, q_val, q_count,
                             1 << 62, extras, nulls, logs)
                prev_etype_last = int(b.etype[-1])
                continue

            diag["book_rows"] += int((b.etype != rd.ET_TRADE).sum())
            bnd = np.nonzero(np.diff(b.recv_ns) != 0)[0] + 1
            before = np.where(bnd > 0, b.etype[np.maximum(bnd - 1, 0)],
                              prev_etype_last)
            keep = before != rd.ET_SNAPSHOT
            diag["skipped_snapshot"] += int((~keep).sum())
            pos = bnd[keep]
            diag["packets"] += int(bnd.size)
            if pos.size == 0:
                krpass._call(st, cfg, *arrays, n, q_ts, q_val, q_count,
                             eval_lo, extras, nulls, logs)
                prev_etype_last = int(b.etype[-1])
                continue

            times = b.recv_ns[pos - 1]
            sp = krpass._splice(arrays, pos,
                                (times + 1, np.zeros_like(times),
                                 krpass.ET_FLUSH, -1, -1, 0.0, 0))
            ends = pos + np.arange(pos.size, dtype=np.int64) + 1
            start = 0
            for jj in range(pos.size):
                end = int(ends[jj])
                q_count[0] = 0
                krpass._call(st, cfg, *(a[start:end] for a in sp), end - start,
                             q_ts, q_val, q_count, eval_lo, extras, nulls, logs)
                start = end

                if (st.ln[BID] < cfg.MIN_LEVELS_FOR_VALID_BOOK
                        or st.ln[ASK] < cfg.MIN_LEVELS_FOR_VALID_BOOK):
                    continue
                e = int(st.S[bk.S_PKT_EXCH])
                if not (eval_lo <= e < eval_hi):
                    continue
                _ladder_from_kernel(st.lv, st.ln, st.lq, n_tick, n_qty, nn)
                if prev_exch >= 0:
                    dt = (e - prev_exch) / 1e9
                    if dt < 0.0:
                        dt = 0.0
                    hour = int(e // HOUR_NS - base_hour)
                    if 0 <= hour < n_hours:
                        _step(p_tick, p_qty, p_n, n_tick, n_qty, nn,
                              dt, hour, e, tol, 0,
                              tr_exch, tr_side, tr_tick, tr_left, cursor,
                              acc["expo"], acc["dwell"], acc["obs"],
                              acc["addq"], acc["canq"], acc["exeq"],
                              acc["adde"], acc["cane"], acc["skipq"])
                        diag["states"] += 1
                _carry(p_tick, p_qty, p_n, n_tick, n_qty, nn)
                prev_exch = e

            if start < sp[0].size:
                q_count[0] = 0
                krpass._call(st, cfg, *(a[start:] for a in sp),
                             sp[0].size - start, q_ts, q_val, q_count,
                             eval_lo, extras, nulls, logs)
            prev_etype_last = int(b.etype[-1])

    diag["traded_qty_total"] = float(tr_qty.sum())
    diag["traded_qty_matched"] = float((tr_qty - tr_left).sum())
    return acc, diag


# ---------------------------------------------------------------------------
# Coinbase: every coherent row is a state
# ---------------------------------------------------------------------------


def run_coinbase(ds: C.Dataset, tr, tol: int) -> dict:
    eval_lo, eval_hi = C.day_bounds_ns(ds.dates)
    base_hour = eval_lo // HOUR_NS
    n_hours = int((eval_hi - eval_lo) // HOUR_NS) + 2
    acc = _new_acc(n_hours)

    tr_exch, tr_side, tr_tick, tr_qty = tr[:4]
    tr_left = tr_qty.copy()
    cursor = np.zeros(1, np.int64)

    p_tick = np.zeros((2, MAXL), np.int64)
    p_qty = np.zeros((2, MAXL))
    p_n = np.zeros(2, np.int64)
    prev_exch = -1
    diag = {"packets": 0, "book_rows": 0, "states": 0, "skipped_snapshot": 0}

    for fname in ds.files:
        pf = pq.ParquetFile(C.DATA_DIR / fname)
        for rg in range(pf.num_row_groups):
            df = pf.read_row_group(rg, columns=cbpass.COLUMNS).to_pandas()
            ts = cbpass._ns(df["event_time"])
            bpx = df[cbpass.BID_PX].to_numpy(np.float64)
            bsz = df[cbpass.BID_SZ].to_numpy(np.float64)
            apx = df[cbpass.ASK_PX].to_numpy(np.float64)
            asz = df[cbpass.ASK_SZ].to_numpy(np.float64)
            ok, nb, na = cbpass._coherent(bpx, bsz, apx, asz)
            ok &= (ts >= eval_lo) & (ts < eval_hi)
            if not ok.any():
                continue
            o = np.argsort(ts[ok], kind="stable")
            t_ok = ts[ok][o]
            bt = np.rint(bpx[ok][o] / ds.tick_size).astype(np.int64)
            at = np.rint(apx[ok][o] / ds.tick_size).astype(np.int64)
            bq = bsz[ok][o]
            aq = asz[ok][o]
            diag["packets"] += int(t_ok.size)
            diag["book_rows"] += int(t_ok.size)
            prev_exch, p_n_out = _cb_loop(
                t_ok, bt, bq, at, aq, base_hour, n_hours, prev_exch, tol,
                p_tick, p_qty, p_n, tr_exch, tr_side, tr_tick, tr_left, cursor,
                acc["expo"], acc["dwell"], acc["obs"], acc["addq"], acc["canq"],
                acc["exeq"], acc["adde"], acc["cane"], acc["skipq"])
            diag["states"] += int(p_n_out)

    diag["traded_qty_total"] = float(tr_qty.sum())
    diag["traded_qty_matched"] = float((tr_qty - tr_left).sum())
    return acc, diag


@njit(cache=True)
def _cb_loop(ts, bt, bq, at, aq, base_hour, n_hours, prev_exch, tol,
             p_tick, p_qty, p_n, tr_exch, tr_side, tr_tick, tr_left, cursor,
             expo, dwell, obs, addq, canq, exeq, adde, cane, skipq):
    n_tick = np.zeros((2, MAXL), np.int64)
    n_qty = np.zeros((2, MAXL))
    nn = np.zeros(2, np.int64)
    L = bt.shape[1]
    states = 0
    for r in range(ts.shape[0]):
        for k in range(L):
            n_tick[BID, k] = bt[r, k]
            n_qty[BID, k] = bq[r, k]
            n_tick[ASK, k] = at[r, k]
            n_qty[ASK, k] = aq[r, k]
        nn[BID] = L
        nn[ASK] = L
        e = ts[r]
        if prev_exch >= 0:
            dt = (e - prev_exch) / 1e9
            if dt < 0.0:
                dt = 0.0
            hour = int(e // HOUR_NS - base_hour)
            if 0 <= hour < n_hours:
                _step(p_tick, p_qty, p_n, n_tick, n_qty, nn,
                      dt, hour, e, tol, 1,
                      tr_exch, tr_side, tr_tick, tr_left, cursor,
                      expo, dwell, obs, addq, canq, exeq, adde, cane, skipq)
                states += 1
        _carry(p_tick, p_qty, p_n, n_tick, n_qty, nn)
        prev_exch = e
    return prev_exch, states


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def _tables(ds: C.Dataset, acc: dict, diag: dict, eval_lo: int):
    T = float(acc["dwell"].sum())
    rows, hrows = [], []
    for s, side in ((BID, "bid"), (ASK, "ask")):
        for k in range(K):
            E = float(acc["expo"][:, s, k].sum())
            aq = float(acc["addq"][:, s, k].sum())
            cq = float(acc["canq"][:, s, k].sum())
            xq = float(acc["exeq"][:, s, k].sum())
            ae = float(acc["adde"][:, s, k].sum())
            ce = float(acc["cane"][:, s, k].sum())
            ob = float(acc["obs"][:, s, k].sum())
            rq = cq + xq          # every non-positive depth change
            rows.append({
                "exchange": ds.exchange, "asset": ds.asset, "unit": ds.unit,
                "side": side, "level": k + 1,
                "mean_depth": E / T if T > 0 else np.nan,
                "depth_exposure_qty_seconds": E,
                "added_qty": aq, "cancelled_qty": cq, "executed_qty": xq,
                "removed_qty": rq,
                "add_events": ae, "cancel_events": ce,
                "raw_add_qty_per_sec": aq / T if T > 0 else np.nan,
                "raw_cancel_qty_per_sec": cq / T if T > 0 else np.nan,
                "raw_executed_qty_per_sec": xq / T if T > 0 else np.nan,
                "add_events_per_sec": ae / T if T > 0 else np.nan,
                "cancel_events_per_sec": ce / T if T > 0 else np.nan,
                "standardized_add_rate_per_sec": aq / E if E > 0 else np.nan,
                "standardized_cancel_rate_per_sec": cq / E if E > 0 else np.nan,
                "standardized_executed_rate_per_sec": xq / E if E > 0 else np.nan,
                "raw_removed_qty_per_sec": rq / T if T > 0 else np.nan,
                "standardized_removal_rate_per_sec": rq / E if E > 0 else np.nan,
                # On a feed whose trade and book channels cannot be aligned,
                # cancelled_qty is removal that failed to match a fill, not
                # cancellation.  This flag travels with the row so the
                # distinction cannot be lost downstream.
                "cancel_split_is_reliable": bool(ds.is_l3),
                "observed_seconds": ob,   # dwell during which this rank existed
                "unattributed_qty_window_edge": float(acc["skipq"][s, k]),
                # Share of the quantity movement seen at this rank that could
                # be attributed at all.  Below 1 means the feed's visible
                # window swallowed some of it - which happens at the deep end
                # of a ten-level book every time the price moves - so the
                # rates at that level are censored downward, not merely noisy.
                "flow_attributed_share":
                    (aq + cq + xq) / (aq + cq + xq + float(acc["skipq"][s, k]))
                    if (aq + cq + xq + float(acc["skipq"][s, k])) > 0 else np.nan,
                "total_seconds": T,
            })
            for h in range(acc["dwell"].size):
                Eh = float(acc["expo"][h, s, k])
                Th = float(acc["dwell"][h])
                if Th <= 0:
                    continue
                aqh = float(acc["addq"][h, s, k])
                cqh = float(acc["canq"][h, s, k])
                hrows.append({
                    "hour": pd.Timestamp(int(eval_lo + h * HOUR_NS),
                                         tz="UTC").isoformat(),
                    "exchange": ds.exchange, "asset": ds.asset, "unit": ds.unit,
                    "side": side, "level": k + 1,
                    "mean_depth": Eh / Th,
                    "depth_exposure_qty_seconds": Eh,
                    "added_qty": aqh, "cancelled_qty": cqh,
                    "executed_qty": float(acc["exeq"][h, s, k]),
                    "removed_qty": cqh + float(acc["exeq"][h, s, k]),
                    "add_events": float(acc["adde"][h, s, k]),
                    "cancel_events": float(acc["cane"][h, s, k]),
                    "raw_add_qty_per_sec": aqh / Th,
                    "raw_cancel_qty_per_sec": cqh / Th,
                    "standardized_add_rate_per_sec": aqh / Eh if Eh > 0 else np.nan,
                    "standardized_cancel_rate_per_sec": cqh / Eh if Eh > 0 else np.nan,
                    "standardized_removal_rate_per_sec":
                        (cqh + float(acc["exeq"][h, s, k])) / Eh if Eh > 0 else np.nan,
                    "seconds_in_hour": Th,
                })
    return pd.DataFrame(rows), pd.DataFrame(hrows)


def run(ds: C.Dataset, tol: int | None = None) -> tuple:
    tr = _trades_for(ds)
    if tol is None:
        tol = FILL_MATCH_NS
    t0 = time.time()
    acc, diag = (run_kraken if ds.is_l3 else run_coinbase)(ds, tr, int(tol))
    diag["seconds"] = round(time.time() - t0, 1)
    diag["n_trades"] = int(tr[0].size)
    diag["trade_side_check"] = tr[4]
    diag["fill_match_tolerance_ns"] = int(tol)
    diag["book_rows_per_packet"] = (diag["book_rows"] / diag["packets"]
                                    if diag["packets"] else np.nan)
    diag["matched_share_of_traded_qty"] = (
        diag["traded_qty_matched"] / diag["traded_qty_total"]
        if diag["traded_qty_total"] > 0 else np.nan)
    eval_lo, _ = C.day_bounds_ns(ds.dates)
    tab, hourly = _tables(ds, acc, diag, eval_lo)
    return tab, hourly, diag
