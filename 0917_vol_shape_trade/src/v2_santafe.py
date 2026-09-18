"""
v2 - the three facts estimated strictly as the Extended Santa Fe note specifies.

``santa-fe.pdf`` defines a two-agent model and, in "Parameter Estimation", an
exact recipe.  Tests 1-5 in this project do **not** follow it; this module does.

What the note asks for
----------------------
Three event streams over ``[0, T]``, each row ``(t, s, p, q)``:

    limit-order arrivals  {t_i^LO, s_i^LO, p_i^LO, q_i^LO}
    cancellations         {t_i^C,  s_i^C,  p_i^C,  q_i^C}
    market orders         {t_i^MO, s_i^MO, p_i^MO, q_i^MO}

Prices are converted to **levels in ticks from the mid**, closest = 1, via the
order-book snapshot at the event.  With ``m = (b+a)/2`` this is integer
arithmetic: ``d = max(1, (|2p - b - a| + 1) // 2)``.  Note level 1 can be a tick
*inside* the spread and therefore empty - that is the model's geometry, not a
defect.

The estimators, verbatim:

    q0    = median({q_i^LO})                             unit of order size
    mu    = (1 / (T q0)) * sum_i q_i^MO                  market orders
    lam_l = (1 / (T q0)) * sum_i q_i^LO 1(d_i^LO = l)    limit orders at level l
    nu_l  = sum_i q_i^C 1(d_i^C = l) / (q0 * integral V_l(t) dt)

``V_l(t)`` is the **total (bid + ask)** size of level ``l``; ``Vbar_l`` is its
time average, and it is fact 1, the mean order-book shape.

One ambiguity in the note, resolved by reporting both
-----------------------------------------------------
The model gives each side its own ``PP(lambda_l)`` and the simulation sums
``2 mu + 2 sum_l lambda_l + ...``, so ``mu`` and ``lambda_l`` are **per-side**
rates.  The estimators above sum over *all* events, both sides, so as written
they return the two-sided totals.  Both are in the output: ``*_total`` is the
formula as printed, ``*_per_side`` is half of it and is what the simulator's
``Lambda(t)`` expects.  ``nu_l`` is unambiguous - combined numerator over
combined denominator.

How the three streams are obtained
----------------------------------
**Kraken L3** carries them natively.  ``add`` rows are limit-order arrivals with
their own size, ``trade`` rows are market orders, and removals are ``delete`` /
reduced ``modify`` rows.  ``q0`` is taken directly from the ``add`` sizes, which
is the one place the note's per-event size distribution is available exactly.

Level attribution and the cancellation volumes come from the reconstruction, as
the note itself requires ("through orderbook reconstruction we would also obtain
the corresponding orderbook snapshots"): consecutive coherent states are
differenced **by price**, a rise being arrival volume and a fall removal volume,
and removals are split against the trade channel so that executions are not
counted as cancellations.  Within one packet an add and a cancel at the same
price net out; Kraken averages 1.4 book rows per packet, so that is a small
effect, and it is reported.

**Coinbase L2** has no order-level events, so the same differencing *is* the
proxy.  This is the standard construction in the literature: Cont, Stoikov and
Talreja (2010) build their arrival and cancellation counts by "enumerating the
number of times that a quote increases (decreases) in size" at a level, and
Cont, Kukanov and Stoikov (2014) build order-flow imbalance from L1 quote
changes the same way.  It recovers **volumes** exactly as long as no two events
at one price fall between snapshots, which is all the note's estimators need -
every one of them is a sum of ``q``, never a count.

The proxy's weak point is ``q0``, which is genuinely a per-order statistic: on
Coinbase it becomes the median *positive price-level size change*, which merges
simultaneous same-price arrivals and so overstates the typical order. It is
flagged in the output, and because ``q0`` enters ``mu``, ``lambda`` and ``nu``
as a common ``1/q0`` it is a units choice rather than a shape distortion.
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
import cbpass                 # noqa: E402
import krpass                 # noqa: E402
import test4_flow as T4       # noqa: E402
import vsconfig as C          # noqa: E402
from sfcore import book as bk   # noqa: E402
from sfcore import reader as rd  # noqa: E402

#: The note leaves L to be "manually chosen".  It cannot be one number here:
#: one tick is 0.0155 bps on Kraken BTC and 1.35 bps on Kraken SOL, so a level
#: index means a different distance on each book.  L is set per dataset in
#: ``vsconfig`` from two measurements on each feed's own snapshots - where 90%
#: of the resting size sits, and how far the published window reaches - so that
#: the rise *and* the fall of the depth profile are both inside it wherever the
#: data allows.  On Coinbase SOL it does not: ten published levels reach nine
#: ticks, and the far side of the hump is simply not observable.

MAXL = 128
BID, ASK = 0, 1

V2_FIG = C.ROOT / "figures" / "v2"


@njit(cache=True, inline="always")
def _level(p, b, a):
    """Tick distance from the mid, closest = 1.  m = (b+a)/2, so 2|p-m| = |2p-b-a|."""
    d = (abs(2 * p - b - a) + 1) // 2
    return 1 if d < 1 else d


@njit(cache=True)
def _sf_step(p_tick, p_qty, p_n, n_tick, n_qty, n_n, dt_s, pkt_exch, tol,
             edge_guard, tr_exch, tr_side, tr_tick, tr_left, cursor,
             lo_vol, c_vol, ex_vol, v_int, skip_vol, acc, L):
    """One transition between coherent states, in the note's coordinates."""
    pb = p_tick[BID, 0]
    pa = p_tick[ASK, 0]
    if p_n[BID] == 0 or p_n[ASK] == 0:
        return

    # --- fact 1: integral of V_l(t) dt, and the spread, over the dwell ------
    if dt_s > 0.0:
        acc[0] += dt_s                                   # T
        sp = pa - pb
        acc[1] += sp * dt_s                              # spread-ticks * time
        if sp == 1:
            acc[2] += dt_s                               # time at a 1-tick spread
        acc[4] += 0.5 * (pb + pa) * dt_s                 # mid-ticks * time
        deepest = 1 << 30
        for s in range(2):
            far = 0
            for k in range(p_n[s]):
                d = _level(p_tick[s, k], pb, pa)
                if d > far:
                    far = d
                if d > L:
                    break
                v_int[d - 1] += p_qty[s, k] * dt_s
            if far < deepest:
                deepest = far
        # How far the published window actually reaches, in ticks from the mid.
        # Levels beyond this are not thin, they are unobserved.
        acc[5] += (deepest if deepest < 1 << 29 else 0) * dt_s

    # --- the three event streams, by price difference ----------------------
    for s in range(2):
        if edge_guard == 1 and p_n[s] > 0 and n_n[s] > 0:
            wp = p_tick[s, p_n[s] - 1]
            wn = n_tick[s, n_n[s] - 1]
            if s == BID:
                worst = wn if wn > wp else wp
            else:
                worst = wn if wn < wp else wp
            has_edge = True
        else:
            worst = 0
            has_edge = False

        i = 0
        j = 0
        while i < p_n[s] or j < n_n[s]:
            if i < p_n[s] and j < n_n[s] and p_tick[s, i] == n_tick[s, j]:
                dq = n_qty[s, j] - p_qty[s, i]
                t = p_tick[s, i]
                i += 1
                j += 1
            elif j >= n_n[s] or (i < p_n[s] and (
                    (p_tick[s, i] > n_tick[s, j]) if s == BID
                    else (p_tick[s, i] < n_tick[s, j]))):
                dq = -p_qty[s, i]
                t = p_tick[s, i]
                i += 1
            else:
                dq = n_qty[s, j]
                t = n_tick[s, j]
                j += 1

            if dq == 0.0:
                continue
            # Level from the pre-event book, which is the state the order saw.
            d = _level(t, pb, pa)
            if has_edge:
                if (t < worst) if s == BID else (t > worst):
                    acc[3] += abs(dq)
                    if d <= L:
                        skip_vol[d - 1] += abs(dq)
                    continue
            if d > L:
                continue
            if dq > 0.0:
                lo_vol[d - 1] += dq
            else:
                rem = -dq
                got = T4._claim_fills(s, t, rem, pkt_exch, tol,
                                      tr_exch, tr_side, tr_tick, tr_left, cursor)
                ex_vol[d - 1] += got
                if rem - got > 1e-15:
                    c_vol[d - 1] += rem - got


@njit(cache=True)
def _ladder(lv, ln, lq, out_tick, out_qty, n):
    for s in range(2):
        m = ln[s]
        if m > MAXL:
            m = MAXL
        for k in range(m):
            idx = ln[s] - 1 - k if s == BID else k
            t = lv[s, idx]
            out_tick[s, k] = t
            out_qty[s, k] = lq[s, t]
        n[s] = m


def _new_acc(L):
    return {"lo": np.zeros(L), "c": np.zeros(L), "ex": np.zeros(L),
            "v": np.zeros(L), "skip": np.zeros(L), "acc": np.zeros(8), "L": L}


# ---------------------------------------------------------------------------
# Kraken: native events, kernel-reconstructed snapshots
# ---------------------------------------------------------------------------


def kraken_q0(ds: C.Dataset) -> tuple[float, int, float]:
    """q0 from the raw `add` sizes - the note's per-event size, exactly."""
    sizes = []
    for f in ds.files:
        t = pq.ParquetFile(C.DATA_DIR / f).read(
            columns=["event_type", "qty"]).to_pandas()
        q = t.loc[t.event_type == "add", "qty"].to_numpy(np.float64)
        sizes.append(q[np.isfinite(q) & (q > 0)])
    q = np.concatenate(sizes)
    return float(np.median(q)), int(q.size), float(q.mean())


def run_kraken(ds: C.Dataset, tr, tol: int):
    cfg = C.kernel_cfg(ds)
    st = bk.BookState(cfg)
    extras, nulls, logs = bk.null_extras(), krpass._nulls(), krpass._log_params(cfg)
    lo_ns, hi_ns = C.day_bounds_ns(ds.dates)
    L = ds.santafe_L
    A = _new_acc(L)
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
    n_states = 0

    files = []
    if ds.warmup_file:
        files.append((C.DATA_DIR / ds.warmup_file, False))
    files.extend((C.DATA_DIR / f, True) for f in ds.files)
    prev_et = -1

    for path, measured in files:
        for rb in pq.ParquetFile(path).iter_batches(
                batch_size=C.READ_BATCH_ROWS, columns=rd.READ_COLUMNS):
            b = rd.decode_batch(rb, cfg.TICK_SIZE)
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
                prev_et = int(b.etype[-1])
                continue

            bnd = np.nonzero(np.diff(b.recv_ns) != 0)[0] + 1
            before = np.where(bnd > 0, b.etype[np.maximum(bnd - 1, 0)], prev_et)
            pos = bnd[before != rd.ET_SNAPSHOT]
            if pos.size == 0:
                krpass._call(st, cfg, *arrays, n, q_ts, q_val, q_count,
                             lo_ns, extras, nulls, logs)
                prev_et = int(b.etype[-1])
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
                             q_ts, q_val, q_count, lo_ns, extras, nulls, logs)
                start = end
                if (st.ln[BID] < cfg.MIN_LEVELS_FOR_VALID_BOOK
                        or st.ln[ASK] < cfg.MIN_LEVELS_FOR_VALID_BOOK):
                    continue
                e = int(st.S[bk.S_PKT_EXCH])
                if not (lo_ns <= e < hi_ns):
                    continue
                _ladder(st.lv, st.ln, st.lq, n_tick, n_qty, nn)
                if prev_exch >= 0:
                    dt = max((e - prev_exch) / 1e9, 0.0)
                    _sf_step(p_tick, p_qty, p_n, n_tick, n_qty, nn, dt, e, tol,
                             0, tr_exch, tr_side, tr_tick, tr_left, cursor,
                             A["lo"], A["c"], A["ex"], A["v"], A["skip"],
                             A["acc"], L)
                    n_states += 1
                T4._carry(p_tick, p_qty, p_n, n_tick, n_qty, nn)
                prev_exch = e

            if start < sp[0].size:
                q_count[0] = 0
                krpass._call(st, cfg, *(a[start:] for a in sp),
                             sp[0].size - start, q_ts, q_val, q_count,
                             lo_ns, extras, nulls, logs)
            prev_et = int(b.etype[-1])

    A["states"] = n_states
    A["matched"] = float((tr_qty - tr_left).sum())
    A["traded"] = float(tr_qty.sum())
    A["book_rows"] = int(st.S[bk.S_N_ROWS] - st.S[bk.S_TRADE_ROWS])
    A["packets"] = int(st.S[bk.S_N_PACKETS])
    return A


# ---------------------------------------------------------------------------
# Coinbase: the same differencing, used as the literature proxy
# ---------------------------------------------------------------------------


@njit(cache=True)
def _cb_loop(ts, bt, bq, at, aq, prev_exch, tol, p_tick, p_qty, p_n,
             tr_exch, tr_side, tr_tick, tr_left, cursor,
             lo_vol, c_vol, ex_vol, v_int, skip_vol, acc, L, pos_diffs, n_pos):
    n_tick = np.zeros((2, MAXL), np.int64)
    n_qty = np.zeros((2, MAXL))
    nn = np.zeros(2, np.int64)
    Lc = bt.shape[1]
    states = 0
    for r in range(ts.shape[0]):
        for k in range(Lc):
            n_tick[BID, k] = bt[r, k]
            n_qty[BID, k] = bq[r, k]
            n_tick[ASK, k] = at[r, k]
            n_qty[ASK, k] = aq[r, k]
        nn[BID] = Lc
        nn[ASK] = Lc
        e = ts[r]
        if prev_exch >= 0:
            dt = (e - prev_exch) / 1e9
            if dt < 0.0:
                dt = 0.0
            # Collect positive per-price changes so q0 has a proxy to use.
            for s in range(2):
                i = 0
                j = 0
                while i < p_n[s] or j < nn[s]:
                    if i < p_n[s] and j < nn[s] and p_tick[s, i] == n_tick[s, j]:
                        dq = n_qty[s, j] - p_qty[s, i]
                        i += 1
                        j += 1
                    elif j >= nn[s] or (i < p_n[s] and (
                            (p_tick[s, i] > n_tick[s, j]) if s == BID
                            else (p_tick[s, i] < n_tick[s, j]))):
                        dq = -p_qty[s, i]
                        i += 1
                    else:
                        dq = n_qty[s, j]
                        j += 1
                    if dq > 0.0 and n_pos[0] < pos_diffs.shape[0]:
                        pos_diffs[n_pos[0]] = dq
                        n_pos[0] += 1
            _sf_step(p_tick, p_qty, p_n, n_tick, n_qty, nn, dt, e, tol,
                     1, tr_exch, tr_side, tr_tick, tr_left, cursor,
                     lo_vol, c_vol, ex_vol, v_int, skip_vol, acc, L)
            states += 1
        for s in range(2):
            for k in range(nn[s]):
                p_tick[s, k] = n_tick[s, k]
                p_qty[s, k] = n_qty[s, k]
            p_n[s] = nn[s]
        prev_exch = e
    return prev_exch, states


def run_coinbase(ds: C.Dataset, tr, tol: int):
    lo_ns, hi_ns = C.day_bounds_ns(ds.dates)
    L = ds.santafe_L
    A = _new_acc(L)
    tr_exch, tr_side, tr_tick, tr_qty = tr[:4]
    tr_left = tr_qty.copy()
    cursor = np.zeros(1, np.int64)
    p_tick = np.zeros((2, MAXL), np.int64)
    p_qty = np.zeros((2, MAXL))
    p_n = np.zeros(2, np.int64)
    prev_exch = -1
    n_states = 0
    # Reservoir for the q0 proxy; a few million positive diffs is ample for a
    # median and keeps memory flat.
    pos = np.zeros(4_000_000)
    n_pos = np.zeros(1, np.int64)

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
            ok &= (ts >= lo_ns) & (ts < hi_ns)
            if not ok.any():
                continue
            o = np.argsort(ts[ok], kind="stable")
            prev_exch, st = _cb_loop(
                ts[ok][o],
                np.rint(bpx[ok][o] / ds.tick_size).astype(np.int64), bsz[ok][o],
                np.rint(apx[ok][o] / ds.tick_size).astype(np.int64), asz[ok][o],
                prev_exch, tol, p_tick, p_qty, p_n,
                tr_exch, tr_side, tr_tick, tr_left, cursor,
                A["lo"], A["c"], A["ex"], A["v"], A["skip"], A["acc"], L,
                pos, n_pos)
            n_states += st

    A["states"] = n_states
    A["matched"] = float((tr_qty - tr_left).sum())
    A["traded"] = float(tr_qty.sum())
    A["book_rows"] = n_states
    A["packets"] = n_states
    v = pos[:n_pos[0]]
    A["q0_proxy"] = (float(np.median(v)), int(v.size), float(v.mean()))
    return A


# ---------------------------------------------------------------------------
# Estimation
# ---------------------------------------------------------------------------


def estimate(ds: C.Dataset, A: dict, tr) -> tuple[pd.DataFrame, dict]:
    T = float(A["acc"][0])
    if ds.is_l3:
        q0, n_lo, mean_lo = kraken_q0(ds)
        q0_basis = "median size of raw `add` rows (exact, per the note)"
    else:
        q0, n_lo, mean_lo = A["q0_proxy"]
        q0_basis = ("median positive price-level size change (proxy: this feed "
                    "has no order-level events)")

    traded = float(np.sum(tr[3]))
    mu_tot = traded / (T * q0)
    lam_tot = A["lo"] / (T * q0)
    vbar = A["v"] / T                      # mean total (bid+ask) size at level l
    with np.errstate(divide="ignore", invalid="ignore"):
        nu = A["c"] / (q0 * A["v"])
        nu = np.where(np.isfinite(nu), nu, np.nan)

    rows = []
    L = A["L"]
    for l in range(1, L + 1):
        k = l - 1
        rows.append({
            "exchange": ds.exchange, "asset": ds.asset, "unit": ds.unit,
            "level": l,
            "Vbar_l": vbar[k],
            "Vbar_l_in_q0": vbar[k] / q0,
            "lambda_l_total_per_sec": lam_tot[k],
            "lambda_l_per_side_per_sec": lam_tot[k] / 2.0,
            "nu_l_per_sec": nu[k],
            "limit_volume": A["lo"][k],
            "cancel_volume": A["c"][k],
            "executed_volume": A["ex"][k],
            "V_integral_qty_seconds": A["v"][k],
            "unattributed_volume": A["skip"][k],
            "attributed_share": (
                (A["lo"][k] + A["c"][k] + A["ex"][k])
                / (A["lo"][k] + A["c"][k] + A["ex"][k] + A["skip"][k])
                if (A["lo"][k] + A["c"][k] + A["ex"][k] + A["skip"][k]) > 0
                else np.nan),
        })
    tab = pd.DataFrame(rows)

    diag = {
        "exchange": ds.exchange, "asset": ds.asset, "feed": ds.feed,
        "L": A["L"], "T_seconds": T, "states": int(A["states"]),
        "q0": q0, "q0_basis": q0_basis,
        "n_limit_orders_for_q0": n_lo, "mean_limit_order_size": mean_lo,
        "mu_total_per_sec": mu_tot, "mu_per_side_per_sec": mu_tot / 2.0,
        "traded_volume": traded,
        "n_market_orders": int(tr[3].size),
        "trade_rate_per_sec": float(tr[3].size) / T,
        "mean_trade_size": float(np.mean(tr[3])) if tr[3].size else np.nan,
        "median_trade_size": float(np.median(tr[3])) if tr[3].size else np.nan,
        "mean_spread_ticks": float(A["acc"][1] / T),
        "mean_mid": float(A["acc"][4] / T) * ds.tick_size,
        "mean_spread_bps": float(A["acc"][1] / A["acc"][4] * 1e4) if A["acc"][4] else np.nan,
        "frac_time_spread_1_tick": float(A["acc"][2] / T),
        "traded_qty_matched_share": A["matched"] / A["traded"] if A["traded"] else np.nan,
        "cancel_split_reliable": bool(ds.is_l3),
        "book_rows_per_state": A["book_rows"] / max(A["states"], 1),
        "unattributed_volume_window_edge": float(A["acc"][3]),
        "published_window_depth_ticks": float(A["acc"][5] / T),
        "levels_fully_observed": int(min(L, int(A["acc"][5] / T))),
    }
    return tab, diag


def run(ds: C.Dataset):
    tr = T4._trades_for(ds)
    t0 = time.time()
    A = (run_kraken if ds.is_l3 else run_coinbase)(ds, tr, T4.FILL_MATCH_NS)
    tab, diag = estimate(ds, A, tr)
    diag["wall_seconds"] = round(time.time() - t0, 1)
    return tab, diag
