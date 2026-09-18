"""
TEST 5 - arrival and cancellation rates the Cont-Stoikov-Talreja way.

Cont, Stoikov and Talreja (2010), *A stochastic model for order book dynamics*,
Section 3.2.  Their estimator is simpler than test 4's and, on these feeds,
better posed.  The whole difference is the coordinate.

The coordinate is what matters
------------------------------
Test 4 indexes levels by **rank from the own-side touch**: L1 is the best quote,
L2 the next occupied price.  CST index by **distance in ticks from the opposite
best quote**: on the bid side, level *i* is the price ``p_A - i`` ticks.  Three
consequences, all of them improvements here:

1.  **An empty level is a level.**  In rank coordinates a price with no quantity
    simply does not exist and the ranks close up behind it, so "L2" is one tick
    away in a dense book and fifty in a sparse one.  In tick coordinates level
    *i* is always the same price relative to the spread, empty or not, and a
    thin book shows up as a small ``Q_i`` rather than as a compressed ladder.
    That is most of why test 4's standardised profile came out flat from L2
    outward: it was averaging over a coordinate whose meaning moved with the
    book.

2.  **No visible-window censoring.**  Ten ticks is 1.00 USD on Kraken BTC and
    0.10 USD on the other three, while the published windows reach 100 levels
    (Kraken) or about 8 USD (Coinbase).  Distances 1-10 are therefore fully
    observable on every feed, and the edge problem that censored 75% of test 4's
    Coinbase L10 flow does not arise at all.

3.  **Rates are per order, not per unit quantity.**  CST count *events* - the
    number of times a quote increases or decreases in size at distance *i* -
    with quantity entering only through the size normalisation below.

The estimator, as written in the paper
--------------------------------------
Sizes are normalised so that one average limit order is one unit: ``S_l``,
``S_m`` and ``S_c`` are the mean sizes of limit orders, market orders and
cancellations.

    lambda(i) = N_l(i) / T                          limit-order arrivals
    Q_i       = (1/S_l) * mean displayed size at i   queue length, in S_l units
    theta(i)  = N_c(i) / (T * Q_i) * (S_c / S_l)     cancellation, per order
    mu        = (N_m / T) * (S_m / S_l)              market orders

``N_l(i)`` counts increases in size at distance *i*; ``N_c(i)`` counts decreases,
**excluding decreases caused by market orders**, which is the same
fill-versus-cancel split test 4 uses and rests on the same trade matching.
``lambda`` is then fitted with the power law ``k / i^alpha`` that CST take from
Zovko and Farmer (2002), least squares over i = 1..5 as in the paper.

Note ``theta`` is dimensionally the same hazard test 4 reports: substituting
``Q_i`` shows ``theta(i) = (cancelled quantity at i) / (T * mean size at i)``,
i.e. cancelled quantity per unit of resting quantity per second.  The estimators
agree; only the coordinate differs.

One honest deviation, measured rather than assumed
--------------------------------------------------
Taken literally, CST compare the size at distance *i* between consecutive quote
rows.  When the opposite best quote moves between two rows, distance *i* points
at a different price in each, and the difference is not an arrival or a
cancellation at all - it is the coordinate sliding.  CST's data is 5-level
Tokyo equity quotes where that is rarer than it is here.

So both are computed: the paper's comparison at a fixed distance index
(``_naive``), and the same comparison between the *same price* in the two states,
re-indexed by the shift in the opposite quote (``_px``).  The share of
transitions in which the opposite quote moved is reported, and the two sets of
estimates are plotted together.  Where they agree the coordinate slide does not
matter; where they do not, the price-anchored one is the defensible number.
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
import test4_flow as T4       # noqa: E402
from sfcore import book as bk   # noqa: E402
from sfcore import reader as rd  # noqa: E402

#: Distances estimated directly, in ticks from the opposite best quote.
IMAX = 10
#: CST fit their power law on i = 1..5 and extrapolate; same here.
FIT_MAX = 5

#: Search range for the power-law exponent.  Wide, because a 0.1 USD tick on a
#: 64,000 USD asset makes ten ticks a very short distance and the arrival decay
#: over it can be far steeper than the 0.52 the paper fits on Tokyo equities.
#: The fit reports whether the optimum landed on an edge of this range.
ALPHA_RANGE = (-1.0, 12.0)

HOUR_NS = T4.HOUR_NS
BID, ASK = 0, 1

#: Cont, Stoikov and Talreja (2010), Table 2 - Sky Perfect Communications,
#: Tokyo Stock Exchange.  Events per minute.  A different market in a different
#: decade; carried only so the shape of these curves can be read against a
#: published one, never as a target.
CST_TABLE2 = {
    "lambda": {1: 1.85, 2: 1.51, 3: 1.09, 4: 0.88, 5: 0.77},
    "theta": {1: 0.71, 2: 0.81, 3: 0.68, 4: 0.56, 5: 0.47},
    "mu": 0.94, "k": 1.92, "alpha": 0.52,
}


# ---------------------------------------------------------------------------
# Accumulator
# ---------------------------------------------------------------------------


@njit(cache=True)
def _cst_step(pq, nq, p_opp, n_opp, dt_s, hour, pkt_exch, tol,
              tr_exch, tr_side, tr_tick, tr_left, cursor,
              n_l, n_c, add_q, can_q, exe_q,
              n_l_px, n_c_px, can_q_px, dw_add_px, dw_can_px,
              q_sum, q_rows, expo, dwell, opp_moved, n_states):
    """One transition, in distance-from-opposite-quote coordinates.

    ``pq[s, i]`` / ``nq[s, i]`` are the quantities at distance ``i`` on side
    ``s`` in the previous and current state; ``p_opp[s]`` / ``n_opp[s]`` the
    opposite best quote's tick, which is what distance is measured from.
    """
    n_states[0] += 1
    if dt_s > 0.0:
        dwell[hour] += dt_s
        q_rows[hour] += 1.0
        for s in range(2):
            for i in range(1, IMAX + 1):
                q_sum[hour, s, i - 1] += pq[s, i]
                expo[hour, s, i - 1] += pq[s, i] * dt_s

    for s in range(2):
        # Bid distances run down from the ask, ask distances up from the bid.
        sgn = -1 if s == BID else 1
        shift = int(n_opp[s] - p_opp[s]) * sgn
        if shift != 0:
            opp_moved[0] += 1

        for i in range(1, IMAX + 1):
            price = p_opp[s] + sgn * i

            # --- the paper, literally: same distance index, both states -----
            d = nq[s, i] - pq[s, i]
            if d > 0.0:
                n_l[s, i - 1] += 1.0
                add_q[s, i - 1] += d
            elif d < 0.0:
                rem = -d
                got = T4._claim_fills(s, price, rem, pkt_exch, tol,
                                      tr_exch, tr_side, tr_tick, tr_left, cursor)
                exe_q[s, i - 1] += got
                if rem - got > 1e-15:
                    n_c[s, i - 1] += 1.0
                    can_q[s, i - 1] += rem - got

            # --- same price in both states, re-indexed by the shift ---------
            # Only observable while the shifted index stays in range, so each
            # index carries its own exposure: dividing these counts by the full
            # sample would read low purely because the comparison was sometimes
            # impossible.
            j = i + shift
            if 1 <= j <= IMAX:
                dw_add_px[s, j - 1] += dt_s
                dw_can_px[s, i - 1] += dt_s
                d2 = nq[s, j] - pq[s, i]
                if d2 > 0.0:
                    n_l_px[s, j - 1] += 1.0
                elif d2 < 0.0:
                    n_c_px[s, i - 1] += 1.0
                    can_q_px[s, i - 1] += -d2


@njit(cache=True)
def _fill_dist_kraken(lq, lv, ln, out, opp):
    """Quantity at each distance 1..IMAX from the opposite best quote."""
    b = lv[BID, ln[BID] - 1]
    a = lv[ASK, 0]
    opp[BID] = a
    opp[ASK] = b
    n_ticks = lq.shape[1]
    for i in range(1, IMAX + 1):
        tb = a - i
        ta = b + i
        out[BID, i] = lq[BID, tb] if 0 <= tb < n_ticks else 0.0
        out[ASK, i] = lq[ASK, ta] if 0 <= ta < n_ticks else 0.0


def _new_acc(n_hours: int):
    z = lambda: np.zeros((2, IMAX))              # noqa: E731
    z3 = lambda: np.zeros((n_hours, 2, IMAX))    # noqa: E731
    return {
        "n_l": z(), "n_c": z(), "add_q": z(), "can_q": z(), "exe_q": z(),
        "n_l_px": z(), "n_c_px": z(), "can_q_px": z(),
        "dw_add_px": z(), "dw_can_px": z(),
        "q_sum": z3(), "expo": z3(),
        "q_rows": np.zeros(n_hours), "dwell": np.zeros(n_hours),
        "opp_moved": np.zeros(1), "n_states": np.zeros(1),
    }


def _args(acc):
    return (acc["n_l"], acc["n_c"], acc["add_q"], acc["can_q"], acc["exe_q"],
            acc["n_l_px"], acc["n_c_px"], acc["can_q_px"],
            acc["dw_add_px"], acc["dw_can_px"],
            acc["q_sum"], acc["q_rows"], acc["expo"], acc["dwell"],
            acc["opp_moved"], acc["n_states"])


# ---------------------------------------------------------------------------
# Kraken
# ---------------------------------------------------------------------------


def run_kraken(ds: C.Dataset, tr, tol: int):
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

    pq_ = np.zeros((2, IMAX + 1))
    nq = np.zeros((2, IMAX + 1))
    p_opp = np.zeros(2, np.int64)
    n_opp = np.zeros(2, np.int64)
    prev_exch = -1

    files = []
    if ds.warmup_file:
        files.append((C.DATA_DIR / ds.warmup_file, False))
    files.extend((C.DATA_DIR / f, True) for f in ds.files)
    prev_etype_last = -1

    for path, measured in files:
        for rbatch in pq_iter(path):
            b = rd.decode_batch(rbatch, cfg.TICK_SIZE)
            n = b.n
            if n == 0:
                continue
            arrays = (b.recv_ns, b.exch_ns, b.etype, b.side, b.tick, b.qty, b.oid)
            q_ts = np.zeros((n + 8, 2), np.int64)
            q_val = np.zeros((n + 8, 8), np.float32)
            q_count = np.zeros(1, np.int64)

            if not measured:
                krpass._call(st, cfg, *arrays, n, q_ts, q_val, q_count,
                             1 << 62, extras, nulls, logs)
                prev_etype_last = int(b.etype[-1])
                continue

            bnd = np.nonzero(np.diff(b.recv_ns) != 0)[0] + 1
            before = np.where(bnd > 0, b.etype[np.maximum(bnd - 1, 0)],
                              prev_etype_last)
            pos = bnd[before != rd.ET_SNAPSHOT]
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
                _fill_dist_kraken(st.lq, st.lv, st.ln, nq, n_opp)
                if prev_exch >= 0:
                    dt = max((e - prev_exch) / 1e9, 0.0)
                    hour = int(e // HOUR_NS - base_hour)
                    if 0 <= hour < n_hours:
                        _cst_step(pq_, nq, p_opp, n_opp, dt, hour, e, tol,
                                  tr_exch, tr_side, tr_tick, tr_left, cursor,
                                  *_args(acc))
                pq_[:, :] = nq
                p_opp[:] = n_opp
                prev_exch = e

            if start < sp[0].size:
                q_count[0] = 0
                krpass._call(st, cfg, *(a[start:] for a in sp),
                             sp[0].size - start, q_ts, q_val, q_count,
                             eval_lo, extras, nulls, logs)
            prev_etype_last = int(b.etype[-1])

    return acc, float((tr_qty - tr_left).sum()), float(tr_qty.sum())


def pq_iter(path):
    return pq.ParquetFile(path).iter_batches(batch_size=C.READ_BATCH_ROWS,
                                             columns=rd.READ_COLUMNS)


# ---------------------------------------------------------------------------
# Coinbase
# ---------------------------------------------------------------------------


@njit(cache=True)
def _fill_dist_cb(bt, bq, at, aq, r, out, opp):
    """Quantity at each tick distance, from a published ten-level image."""
    b = bt[r, 0]
    a = at[r, 0]
    opp[BID] = a
    opp[ASK] = b
    for i in range(1, IMAX + 1):
        out[BID, i] = 0.0
        out[ASK, i] = 0.0
    L = bt.shape[1]
    for k in range(L):
        d = a - bt[r, k]
        if 1 <= d <= IMAX:
            out[BID, d] = bq[r, k]
        d = at[r, k] - b
        if 1 <= d <= IMAX:
            out[ASK, d] = aq[r, k]


@njit(cache=True)
def _cb_loop(ts, bt, bq, at, aq, base_hour, n_hours, prev_exch, tol,
             pq, p_opp, tr_exch, tr_side, tr_tick, tr_left, cursor,
             n_l, n_c, add_q, can_q, exe_q, n_l_px, n_c_px, can_q_px,
             dw_add_px, dw_can_px,
             q_sum, q_rows, expo, dwell, opp_moved, n_states):
    nq = np.zeros((2, IMAX + 1))
    n_opp = np.zeros(2, np.int64)
    for r in range(ts.shape[0]):
        _fill_dist_cb(bt, bq, at, aq, r, nq, n_opp)
        e = ts[r]
        if prev_exch >= 0:
            dt = (e - prev_exch) / 1e9
            if dt < 0.0:
                dt = 0.0
            hour = int(e // HOUR_NS - base_hour)
            if 0 <= hour < n_hours:
                _cst_step(pq, nq, p_opp, n_opp, dt, hour, e, tol,
                          tr_exch, tr_side, tr_tick, tr_left, cursor,
                          n_l, n_c, add_q, can_q, exe_q,
                          n_l_px, n_c_px, can_q_px, dw_add_px, dw_can_px,
                          q_sum, q_rows, expo, dwell, opp_moved, n_states)
        for s in range(2):
            for i in range(IMAX + 1):
                pq[s, i] = nq[s, i]
            p_opp[s] = n_opp[s]
        prev_exch = e
    return prev_exch


def run_coinbase(ds: C.Dataset, tr, tol: int):
    eval_lo, eval_hi = C.day_bounds_ns(ds.dates)
    base_hour = eval_lo // HOUR_NS
    n_hours = int((eval_hi - eval_lo) // HOUR_NS) + 2
    acc = _new_acc(n_hours)
    tr_exch, tr_side, tr_tick, tr_qty = tr[:4]
    tr_left = tr_qty.copy()
    cursor = np.zeros(1, np.int64)
    pq_ = np.zeros((2, IMAX + 1))
    p_opp = np.zeros(2, np.int64)
    prev_exch = -1

    for fname in ds.files:
        pf = pq.ParquetFile(C.DATA_DIR / fname)
        for rg in range(pf.num_row_groups):
            df = pf.read_row_group(rg, columns=cbpass.COLUMNS).to_pandas()
            ts = cbpass._ns(df["event_time"])
            bpx = df[cbpass.BID_PX].to_numpy(np.float64)
            bsz = df[cbpass.BID_SZ].to_numpy(np.float64)
            apx = df[cbpass.ASK_PX].to_numpy(np.float64)
            asz = df[cbpass.ASK_SZ].to_numpy(np.float64)
            ok, _, _ = cbpass._coherent(bpx, bsz, apx, asz)
            ok &= (ts >= eval_lo) & (ts < eval_hi)
            if not ok.any():
                continue
            o = np.argsort(ts[ok], kind="stable")
            prev_exch = _cb_loop(
                ts[ok][o],
                np.rint(bpx[ok][o] / ds.tick_size).astype(np.int64), bsz[ok][o],
                np.rint(apx[ok][o] / ds.tick_size).astype(np.int64), asz[ok][o],
                base_hour, n_hours, prev_exch, tol, pq_, p_opp,
                tr_exch, tr_side, tr_tick, tr_left, cursor, *_args(acc))

    return acc, float((tr_qty - tr_left).sum()), float(tr_qty.sum())


# ---------------------------------------------------------------------------
# Estimation
# ---------------------------------------------------------------------------


def _power_law(lam: np.ndarray, imax: int = FIT_MAX):
    """Least-squares fit of lambda(i) = k / i^alpha, as CST do, over i=1..imax.

    ``k`` enters linearly, so for each ``alpha`` the optimal ``k`` is closed
    form and only ``alpha`` needs searching - the same trick the replenish
    module uses for its relaxation fits, and it removes any dependence on a
    starting guess.
    """
    i = np.arange(1, imax + 1, dtype=np.float64)
    y = lam[:imax]
    ok = np.isfinite(y)
    if ok.sum() < 2:
        return np.nan, np.nan, np.nan
    lo, hi = ALPHA_RANGE
    best = (np.inf, np.nan, np.nan)
    for a in np.linspace(lo, hi, 12001):
        b = i[ok] ** (-a)
        k = float((y[ok] * b).sum() / (b * b).sum())
        sse = float(((y[ok] - k * b) ** 2).sum())
        if sse < best[0]:
            best = (sse, k, a)
    sse, k, a = best
    ss_tot = float(((y[ok] - y[ok].mean()) ** 2).sum())
    r2 = 1 - sse / ss_tot if ss_tot > 0 else np.nan
    # An optimum sitting on the edge of the search range is a censored value,
    # not an estimate, and must not be quoted as one.
    at_edge = bool(abs(a - lo) < 1e-6 or abs(a - hi) < 1e-6)
    return k, a, r2, at_edge


def estimate(ds: C.Dataset, acc: dict, matched: float, traded: float) -> tuple:
    T = float(acc["dwell"].sum())                       # seconds
    rows_tot = float(acc["q_rows"].sum())

    add_q = acc["add_q"].sum()
    can_q = acc["can_q"].sum()
    n_l_tot = acc["n_l"].sum()
    n_c_tot = acc["n_c"].sum()
    S_l = add_q / n_l_tot if n_l_tot > 0 else np.nan
    S_c = can_q / n_c_tot if n_c_tot > 0 else np.nan

    trades = T4._trades_for(ds)
    S_m = float(trades[3].mean()) if trades[3].size else np.nan
    N_m = int(trades[3].size)
    mu = (N_m / T) * (S_m / S_l) if T > 0 and S_l > 0 else np.nan

    rows = []
    for s, side in ((BID, "bid"), (ASK, "ask")):
        for i in range(1, IMAX + 1):
            k = i - 1
            # CST's Q_i is a row average; the dwell-weighted mean is the same
            # quantity measured properly, and both are reported.
            q_row = (acc["q_sum"][:, s, k].sum() / rows_tot
                     if rows_tot > 0 else np.nan)
            q_time = (acc["expo"][:, s, k].sum() / T if T > 0 else np.nan)
            Qi = q_row / S_l if S_l > 0 else np.nan
            lam = acc["n_l"][s, k] / T
            th = (acc["n_c"][s, k] / (T * Qi) * (S_c / S_l)
                  if T > 0 and Qi > 0 and S_l > 0 else np.nan)
            rows.append({
                "exchange": ds.exchange, "asset": ds.asset, "unit": ds.unit,
                "side": side, "distance_ticks": i,
                "mean_size_row_weighted": q_row,
                "mean_size_time_weighted": q_time,
                "Q_i_in_limit_order_units": Qi,
                "n_limit_orders": acc["n_l"][s, k],
                "n_cancellations": acc["n_c"][s, k],
                "added_qty": acc["add_q"][s, k],
                "cancelled_qty": acc["can_q"][s, k],
                "executed_qty": acc["exe_q"][s, k],
                "lambda_per_sec": lam,
                "theta_per_sec": th,
                "lambda_per_min": lam * 60.0,
                "theta_per_min": th * 60.0,
                "n_limit_orders_price_anchored": acc["n_l_px"][s, k],
                "n_cancellations_price_anchored": acc["n_c_px"][s, k],
                "observable_seconds_price_anchored": acc["dw_add_px"][s, k],
                "lambda_per_sec_price_anchored":
                    (acc["n_l_px"][s, k] / acc["dw_add_px"][s, k]
                     if acc["dw_add_px"][s, k] > 0 else np.nan),
                "theta_per_sec_price_anchored":
                    (acc["n_c_px"][s, k] / (acc["dw_can_px"][s, k] * Qi)
                     * (S_c / S_l)
                     if acc["dw_can_px"][s, k] > 0 and Qi > 0 and S_l > 0
                     else np.nan),
                "total_seconds": T,
            })
    tab = pd.DataFrame(rows)

    pooled = tab.groupby("distance_ticks").agg(
        lam=("lambda_per_sec", "mean"), th=("theta_per_sec", "mean"),
        lam_px=("lambda_per_sec_price_anchored", "mean"),
        th_px=("theta_per_sec_price_anchored", "mean"))
    k_, a_, r2, edge = _power_law(pooled.lam.to_numpy())
    kx, ax, r2x, edgex = _power_law(pooled.lam_px.to_numpy())

    diag = {
        "exchange": ds.exchange, "asset": ds.asset, "feed": ds.feed,
        "seconds": T, "states": int(acc["n_states"][0]),
        "mean_limit_order_size_Sl": S_l,
        "mean_cancel_size_Sc": S_c,
        "mean_market_order_size_Sm": S_m,
        "n_market_orders": N_m,
        "mu_per_sec": mu, "mu_per_min": mu * 60.0,
        "power_law_k": k_, "power_law_alpha": a_, "power_law_r2": r2,
        "power_law_alpha_at_search_edge": edge,
        "power_law_k_price_anchored": kx,
        "power_law_alpha_price_anchored": ax,
        "power_law_alpha_price_anchored_at_search_edge": edgex,
        "opposite_quote_moved_share":
            float(acc["opp_moved"][0]) / max(2.0 * acc["n_states"][0], 1.0),
        "traded_qty_matched_share": matched / traded if traded > 0 else np.nan,
    }
    return tab, diag


def refit(tab: pd.DataFrame, diag: dict) -> dict:
    """Redo the power-law fit from an already-computed rate table.

    The per-distance rates are the expensive part; the fit over them is
    trivial, so correcting the fit never requires walking the book again.
    """
    pooled = tab.groupby("distance_ticks").agg(
        lam=("lambda_per_sec", "mean"),
        lam_px=("lambda_per_sec_price_anchored", "mean"))
    k_, a_, r2, edge = _power_law(pooled.lam.to_numpy())
    kx, ax, _, edgex = _power_law(pooled.lam_px.to_numpy())
    diag = dict(diag)
    diag.update({"power_law_k": k_, "power_law_alpha": a_, "power_law_r2": r2,
                 "power_law_alpha_at_search_edge": edge,
                 "power_law_k_price_anchored": kx,
                 "power_law_alpha_price_anchored": ax,
                 "power_law_alpha_price_anchored_at_search_edge": edgex})
    return diag


def run(ds: C.Dataset, tol: int | None = None):
    if tol is None:
        tol = T4.FILL_MATCH_NS
    tr = T4._trades_for(ds)
    t0 = time.time()
    acc, matched, traded = (run_kraken if ds.is_l3 else run_coinbase)(
        ds, tr, int(tol))
    tab, diag = estimate(ds, acc, matched, traded)
    diag["wall_seconds"] = round(time.time() - t0, 1)
    return tab, diag
