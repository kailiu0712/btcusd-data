"""
Kraken L3 pass: one streaming reconstruction per asset, reusing the project's
validated kernel without modifying it.

What is reused, and why that is the whole point
-----------------------------------------------
``sfcore.reader`` decodes the raw parquet into kernel-ready arrays and
``sfcore.book.process_chunk`` maintains the book.  Neither is touched.  That
matters because this feed is not a naive add/delete book - it is a depth-limited
L3 book whose 100-level publication window drops orders silently, whose packets
are transiently crossed while a marketable order is published, and which needs
an explicit ghost repair.  All of that lives in ``book.py`` and has been
validated there against the feed's own snapshot blocks.  Re-deriving it here
would produce a second, unvalidated book.

How a full-depth state is read out without touching the kernel
--------------------------------------------------------------
The kernel evaluates book state at **packet boundaries**: it closes packet *k*
- repair, depth-window eviction, quote emission - only when it meets the first
row of packet *k+1*.  Reading its level arrays at any other moment would return
a mid-packet state, which is crossed roughly 80% of the time.

So this module gives it a row to meet.  At each 1 s sampling instant it splices
in a single **flush row**: ``received_at_ns = T+1``, ``order_id = 0``,
``side = -1``, ``event_type`` unrecognised.  The kernel sees a new receipt time,
runs its ordinary packet close, and then discards the row itself at its existing
``key == 0 or sd < 0`` guard (counted in ``S_BAD_ROWS``, applied to nothing).
The state left in ``lv`` / ``ln`` / ``lq`` is therefore a genuine coherent
packet-boundary state, produced by exactly the same code path as every other
packet close in the project.  Nothing is duplicated and nothing is re-derived.

Three consequences are handled explicitly:

* A flush row would clear ``S_IN_SNAPSHOT``.  If the row before the splice point
  is a snapshot row the sampling instant is **skipped**, so a snapshot block is
  never cut in half.
* Flush rows inflate ``S_N_PACKETS``, ``S_N_ROWS`` and ``S_BAD_ROWS`` by one
  each.  The audit reports them net of the splices.
* The close recomputes the same top of book, so ``changed`` is false and no
  duplicate quote-tape row is emitted.  Verified: see ``logs/kraken_flush_check``.

Outputs (cached as parquet under ``cache/``)
--------------------------------------------
``shape``   one row per sampling instant: exchange time, mid, and the displayed
            size at ranks 1..20 on each side.
``quotes``  the kernel's own quote tape - packet-close best bid/ask - which is
            what the mid-price grid is built from.
``trades``  raw execution rows (``event_type == "trade"``), exchange-stamped.
"""

from __future__ import annotations

import numpy as np
import pyarrow.parquet as pq
from numba import njit

import measures as M
import vsconfig as C
from sfcore import book as bk
from sfcore import reader as rd

#: Event-type code the kernel does not recognise; see the module docstring.
ET_FLUSH = rd.ET_OTHER

BID, ASK = 0, 1


@njit(cache=True)
def _read_levels(lv, ln, lq, k, out_bid, out_ask, row):
    """Copy the top ``k`` price-level sizes per side out of the kernel's book.

    ``lv[side]`` is the sorted tick index and ``lq[side, tick]`` the quantity
    aggregated over every order resting at that tick - the level aggregation
    the prompt asks for is already done by the kernel.  Bids are sorted
    ascending, so rank 1 is the last entry; asks are sorted ascending too, so
    rank 1 is the first.  Returns the mid, or -1.0 if the state is not valid.
    """
    nb = ln[BID]
    na = ln[ASK]
    if nb < 1 or na < 1:
        return -1.0
    bt = lv[BID, nb - 1]
    at = lv[ASK, 0]
    if bt >= at:
        return -1.0
    for j in range(k):
        out_bid[row, j] = lq[BID, lv[BID, nb - 1 - j]] if j < nb else np.nan
        out_ask[row, j] = lq[ASK, lv[ASK, j]] if j < na else np.nan
    return 0.5 * (bt + at)


def _call(st, cfg, recv, exch, etype, side, tick, qty, oid, n,
          q_ts, q_val, q_count, emit_from_ns, extras, nulls, logs):
    """One invocation of the shared kernel.  Argument order is its contract."""
    bk.process_chunk(
        recv, exch, etype, side, tick, qty, oid, n,
        st.lq, st.lt, st.lh, st.lv, st.ln,
        st.o_tick, st.o_qty, st.o_side, st.o_next, st.o_prev, st.o_key,
        st.h_key, st.h_val,
        st.S, st.F, st.prev_cost, st.prev_depth, st.cur_cost, st.cur_depth,
        st.rb_ts, st.rb_val,
        st.sizes, st.bands,
        q_ts, q_val, q_count,
        nulls[0], nulls[1], nulls[2],       # burst tape - unused here
        nulls[3], nulls[4], nulls[5],       # fill tape - unused here
        nulls[6], nulls[7],                 # snapshot validation
        st.acc_spread_tw, st.acc_spread_ew, st.acc_cost_tw, st.acc_cost_stats,
        st.acc_depth_sum, st.acc_qi, st.acc_hour,
        st.acc_gap_stats, st.acc_gap_hist,
        st.acc_ratio_stats, st.acc_ratio_hist,
        emit_from_ns, cfg.BOOK_DEPTH_LEVELS, 1 if cfg.REPAIR_CROSSED_BOOK else 0,
        cfg.MIN_LEVELS_FOR_VALID_BOOK, cfg.MAX_LEVELS_PER_SIDE,
        cfg.TICK_SIZE, st.n_ticks, st.hmask, st.n_slots,
        logs[0], logs[1], logs[2], logs[3],
        cfg.HIST_BINS, cfg.QI_HIST_BINS, 0, cfg.QUOTE_TAPE_DEPTH_BAND_INDEX,
        0, st.gap_bins, st.ratio_bins, logs[4], logs[5],
        *extras,
    )


def _log_params(cfg):
    sp_lo, sp_hi = cfg.SPREAD_HIST_RANGE_BPS
    ct_lo, ct_hi = cfg.COST_HIST_RANGE_BPS
    rt_lo, rt_hi = cfg.RATIO_HIST_RANGE
    return (
        float(np.log(sp_lo)), 1.0 / (np.log(sp_hi) - np.log(sp_lo)),
        float(np.log(ct_lo)), 1.0 / (np.log(ct_hi) - np.log(ct_lo)),
        float(np.log(rt_lo)), 1.0 / (np.log(rt_hi) - np.log(rt_lo)),
    )


def _nulls():
    """Zero-**length** tapes for the kernel outputs this task does not consume.

    Zero rows, not one row: the kernel guards every tape write with
    ``n < buffer.shape[0]``, so a zero-row buffer disables the write entirely
    and its width can never matter.  This is the same idiom ``bk.null_extras``
    uses.  A one-row buffer would not be safe - the burst tape writes
    ``B_FIXED + 2*n_bands + 2*n_sizes`` columns, and getting that width wrong
    is an out-of-bounds write into the heap, not an exception.
    """
    return (
        np.zeros((0, 2), np.int64),      # b_ts
        np.zeros((0, 32), np.float64),   # b_val
        np.zeros(1, np.int64),           # b_count
        np.zeros(0, np.int64),           # f_ts
        np.zeros((0, 4), np.float64),    # f_val
        np.zeros(1, np.int64),           # f_count
        np.zeros((0, 16), np.float64),   # sv
        np.zeros(1, np.int64),           # sv_count
    )


def _splice(arrays, positions, values):
    """Insert one flush row at each position (positions ascending)."""
    return tuple(np.insert(a, positions, v) for a, v in zip(arrays, values))


def _event_stride(ds: C.Dataset) -> int:
    """Sample every N-th packet, with N sized to hit ``EVENT_SAMPLE_TARGET``."""
    n_rows = sum(pq.ParquetFile(C.DATA_DIR / f).metadata.num_rows
                 for f in ds.files)
    return max(1, int(round(n_rows / C.EVENT_SAMPLE_TARGET)))


def run(ds: C.Dataset, progress=None, clock: str = "time") -> dict:
    """Reconstruct one Kraken asset and return the measurement tapes.

    ``clock`` selects where the book is sampled, and nothing else:

    * ``"time"``  - a flush at every ``SHAPE_SAMPLE_S`` instant, so each sample
      represents an equal slice of wall-clock time.
    * ``"event"`` - a flush at every N-th packet boundary, so each sample
      represents an equal number of book updates.

    Both go through the identical reconstruction and the identical read-out; the
    only difference is which packet closes get looked at.
    """
    if clock not in ("time", "event"):
        raise ValueError(f"clock must be 'time' or 'event', not {clock!r}")
    cfg = C.kernel_cfg(ds)
    st = bk.BookState(cfg)
    extras = bk.null_extras()
    nulls = _nulls()
    logs = _log_params(cfg)

    eval_lo, eval_hi = C.day_bounds_ns(ds.dates)
    grid_ns = int(round(C.SHAPE_SAMPLE_S * 1e9))
    k = C.SHAPE_TOP_N

    stride = _event_stride(ds) if clock == "event" else 0
    pk_seen = 0                       # packet counter, for the event clock

    if clock == "event":
        n_grid = int(C.EVENT_SAMPLE_TARGET * 1.6) + 64
    else:
        n_grid = int((eval_hi - eval_lo) // grid_ns) + 8
    s_exch = np.zeros(n_grid, np.int64)
    s_recv = np.zeros(n_grid, np.int64)
    s_mid_tick = np.zeros(n_grid, np.float64)
    s_bid = np.full((n_grid, k), np.nan)
    s_ask = np.full((n_grid, k), np.nan)
    s_nlev = np.zeros((n_grid, 2), np.int32)
    n_samp = 0

    q_out_ts: list[np.ndarray] = []
    q_out_val: list[np.ndarray] = []
    t_out: list[tuple[np.ndarray, ...]] = []

    # Feed liveness, on the same running-max exchange clock the kernel uses for
    # book state.  Book rows only, so the liveness clock is identical to the
    # sampled one.
    live = M.Liveness()

    audit = {
        "raw_rows": 0, "trade_rows": 0, "snapshot_rows": 0,
        "raw_rows_eval": 0, "trade_rows_eval": 0,
        "flush_rows": 0, "flush_skipped_snapshot": 0,
        "clock": clock, "event_stride": stride,
        "recv_reversals_in_file": 0,
        "first_recv_ns": None, "last_recv_ns": None,
        "first_exch_ns": None, "last_exch_ns": None,
    }

    files = []
    if ds.warmup_file:
        files.append((C.DATA_DIR / ds.warmup_file, False))
    files.extend((C.DATA_DIR / f, True) for f in ds.files)

    prev_etype_last = -1

    for path, measured in files:
        if not path.exists():
            raise FileNotFoundError(f"required dataset missing: {path}")
        pf = pq.ParquetFile(path)
        for rbatch in pf.iter_batches(batch_size=C.READ_BATCH_ROWS,
                                      columns=rd.READ_COLUMNS):
            b = rd.decode_batch(rbatch, cfg.TICK_SIZE)
            n = b.n
            if n == 0:
                continue

            audit["raw_rows"] += n
            is_trade = b.etype == rd.ET_TRADE
            audit["trade_rows"] += int(is_trade.sum())
            audit["snapshot_rows"] += int((b.etype == rd.ET_SNAPSHOT).sum())
            audit["recv_reversals_in_file"] += int((np.diff(b.recv_ns) < 0).sum())

            if measured:
                book = (b.etype != rd.ET_TRADE) & (b.exch_ns > 0)
                if book.any():
                    live.update(np.maximum.accumulate(b.exch_ns[book]))

                in_eval = (b.exch_ns >= eval_lo) & (b.exch_ns < eval_hi)
                audit["raw_rows_eval"] += int(
                    ((b.recv_ns >= eval_lo) & (b.recv_ns < eval_hi)).sum())
                tm = is_trade & in_eval
                if tm.any():
                    audit["trade_rows_eval"] += int(tm.sum())
                    t_out.append((b.exch_ns[tm].copy(), b.recv_ns[tm].copy(),
                                  b.tick[tm].astype(np.int64), b.qty[tm].copy(),
                                  b.side[tm].copy()))
                if audit["first_recv_ns"] is None:
                    audit["first_recv_ns"] = int(b.recv_ns[0])
                    audit["first_exch_ns"] = int(b.exch_ns.max(initial=0))
                audit["last_recv_ns"] = int(b.recv_ns[-1])
                e = b.exch_ns[b.exch_ns > 0]
                if e.size:
                    audit["last_exch_ns"] = max(audit["last_exch_ns"] or 0, int(e.max()))

            # Quote-tape buffer for this batch; views are handed to the kernel
            # at a running cursor so nothing is copied between calls.  Sized for
            # the spliced array - one extra packet close per flush row - plus
            # slack, so the cursor can never reach the end.
            cap = n + int((b.recv_ns[-1] - b.recv_ns[0]) // grid_ns) + 64
            q_ts = np.zeros((cap, 2), np.int64)
            q_val = np.zeros((cap, 8), np.float32)
            q_count = np.zeros(1, np.int64)
            q_cur = 0

            emit_from = eval_lo if measured else (1 << 62)
            arrays = (b.recv_ns, b.exch_ns, b.etype, b.side, b.tick, b.qty, b.oid)

            if not measured:
                _call(st, cfg, *arrays, n, q_ts, q_val, q_count,
                      emit_from, extras, nulls, logs)
                prev_etype_last = int(b.etype[-1])
                continue

            # ---- choose sampling instants inside this batch ---------------
            if clock == "event":
                # A packet boundary is the first row whose receipt time differs
                # from the previous row's.  Splicing a flush there closes the
                # packet that just ended, which is exactly one book state.
                bnd = np.nonzero(np.diff(b.recv_ns) != 0)[0] + 1
                if bnd.size:
                    order = pk_seen + np.arange(bnd.size)
                    take = (order % stride) == 0
                    pos = bnd[take]
                    times = b.recv_ns[pos - 1]
                    pk_seen += bnd.size
                else:
                    pos = np.zeros(0, np.int64)
                    times = np.zeros(0, np.int64)
                g_lo, g_hi = 0, (0 if pos.size else -1)
            else:
                r0, r1 = int(b.recv_ns[0]), int(b.recv_ns[-1])
                g_lo = max(r0 // grid_ns + 1, -(-eval_lo // grid_ns))
                g_hi = min(r1 // grid_ns, (eval_hi - 1) // grid_ns)
            if g_hi < g_lo:
                _call(st, cfg, *arrays, n, q_ts, q_val, q_count,
                      emit_from, extras, nulls, logs)
                q_out_ts.append(q_ts[:q_count[0]].copy())
                q_out_val.append(q_val[:q_count[0]].copy())
                prev_etype_last = int(b.etype[-1])
                continue

            if clock == "time":
                times = np.arange(g_lo, g_hi + 1, dtype=np.int64) * grid_ns
                pos = np.searchsorted(b.recv_ns, times, side="right")
            # Never splice inside a snapshot block: the flush row would clear
            # the kernel's in-snapshot flag and cut the block in half.
            before = np.where(pos > 0, b.etype[np.maximum(pos - 1, 0)],
                              prev_etype_last)
            keep = before != rd.ET_SNAPSHOT
            audit["flush_skipped_snapshot"] += int((~keep).sum())
            times, pos = times[keep], pos[keep]
            if times.size == 0:
                _call(st, cfg, *arrays, n, q_ts, q_val, q_count,
                      emit_from, extras, nulls, logs)
                q_out_ts.append(q_ts[:q_count[0]].copy())
                q_out_val.append(q_val[:q_count[0]].copy())
                prev_etype_last = int(b.etype[-1])
                continue

            recv2, exch2, etype2, side2, tick2, qty2, oid2 = _splice(
                arrays, pos,
                (times + 1, np.zeros_like(times), ET_FLUSH, -1, -1, 0.0, 0))
            audit["flush_rows"] += int(times.size)

            ends = pos + np.arange(times.size, dtype=np.int64) + 1
            start = 0
            for j in range(times.size):
                end = int(ends[j])
                q_count[0] = 0
                _call(st, cfg,
                      recv2[start:end], exch2[start:end], etype2[start:end],
                      side2[start:end], tick2[start:end], qty2[start:end],
                      oid2[start:end], end - start,
                      q_ts[q_cur:], q_val[q_cur:], q_count,
                      emit_from, extras, nulls, logs)
                q_cur += int(q_count[0])
                start = end

                mid_tick = _read_levels(st.lv, st.ln, st.lq, k,
                                        s_bid, s_ask, n_samp)
                if (mid_tick > 0.0
                        and st.ln[BID] >= cfg.MIN_LEVELS_FOR_VALID_BOOK
                        and st.ln[ASK] >= cfg.MIN_LEVELS_FOR_VALID_BOOK):
                    s_exch[n_samp] = st.S[bk.S_PKT_EXCH]
                    s_recv[n_samp] = int(times[j])
                    s_mid_tick[n_samp] = mid_tick
                    s_nlev[n_samp, 0] = st.ln[BID]
                    s_nlev[n_samp, 1] = st.ln[ASK]
                    n_samp += 1
                else:
                    s_bid[n_samp, :] = np.nan
                    s_ask[n_samp, :] = np.nan

            if start < recv2.size:
                q_count[0] = 0
                _call(st, cfg,
                      recv2[start:], exch2[start:], etype2[start:], side2[start:],
                      tick2[start:], qty2[start:], oid2[start:],
                      recv2.size - start,
                      q_ts[q_cur:], q_val[q_cur:], q_count,
                      emit_from, extras, nulls, logs)
                q_cur += int(q_count[0])

            q_out_ts.append(q_ts[:q_cur].copy())
            q_out_val.append(q_val[:q_cur].copy())
            prev_etype_last = int(b.etype[-1])
            if progress:
                progress(n)

    S = st.S
    audit.update({
        "kernel_packets": int(S[bk.S_N_PACKETS]) - audit["flush_rows"],
        "kernel_rows": int(S[bk.S_N_ROWS]) - audit["flush_rows"],
        "kernel_bad_rows": int(S[bk.S_BAD_ROWS]) - audit["flush_rows"],
        "kernel_crossed_packets": int(S[bk.S_CROSSED]),
        "kernel_repairs": int(S[bk.S_REPAIRS]),
        "kernel_evicted": int(S[bk.S_EVICTED]),
        "kernel_orphan_deletes": int(S[bk.S_ORPHAN_DELETE]),
        "kernel_off_grid": int(S[bk.S_OFF_GRID]),
        "kernel_snapshot_blocks": int(S[bk.S_SNAP_BLOCKS]),
        "kernel_recv_reversals": int(S[bk.S_RECV_REVERSALS]),
        "kernel_exch_reversals": int(S[bk.S_EXCH_REVERSALS]),
        "valid_book_states": int(n_samp),
        "sampling_instants": audit["flush_rows"],
        "book_observations": int(S[bk.S_N_PACKETS]) - audit["flush_rows"],
    })
    lv = live.finish()
    gaps = lv.pop("gaps")
    audit.update(lv)

    quotes = {
        "exch_ns": np.concatenate([a[:, 1] for a in q_out_ts]) if q_out_ts
        else np.zeros(0, np.int64),
        "recv_ns": np.concatenate([a[:, 0] for a in q_out_ts]) if q_out_ts
        else np.zeros(0, np.int64),
        "bid": (np.concatenate([a[:, 0] for a in q_out_val]) * ds.tick_size
                if q_out_val else np.zeros(0)),
        "ask": (np.concatenate([a[:, 1] for a in q_out_val]) * ds.tick_size
                if q_out_val else np.zeros(0)),
    }
    if t_out:
        trades = {
            "exch_ns": np.concatenate([t[0] for t in t_out]),
            "recv_ns": np.concatenate([t[1] for t in t_out]),
            "price": np.concatenate([t[2] for t in t_out]) * ds.tick_size,
            "qty": np.concatenate([t[3] for t in t_out]),
            "side": np.concatenate([t[4] for t in t_out]),
        }
    else:
        trades = {k2: np.zeros(0) for k2 in ("exch_ns", "recv_ns", "price", "qty", "side")}

    shape = {
        "exch_ns": s_exch[:n_samp],
        "recv_ns": s_recv[:n_samp],
        "mid": s_mid_tick[:n_samp] * ds.tick_size,
        "bid": s_bid[:n_samp] , "ask": s_ask[:n_samp],
        "n_bid_levels": s_nlev[:n_samp, 0], "n_ask_levels": s_nlev[:n_samp, 1],
    }
    return {"shape": shape, "quotes": quotes, "trades": trades,
            "gaps": gaps, "audit": audit}
