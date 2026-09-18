"""
Coinbase L2 pass.

What this feed already is
-------------------------
Unlike the Kraken files, the Coinbase parquet in ``data/`` is **not** a raw
message log that needs reconstructing.  Every row carries a complete top-10
aggregate book image in ``bid_px_0..9`` / ``bid_sz_0..9`` / ``ask_px_0..9`` /
``ask_sz_0..9``, produced upstream by the collector's own L2 book (snapshot plus
``l2update``, where ``qty`` is the new absolute level size and ``qty == 0`` is a
delete).  There is therefore no reconstruction for this module to reuse or to
re-derive: the coherent state is the row.

Two facts about that, established from the data and reported in the audit
because they bound what Coinbase numbers can be compared against:

1.  **Depth is 10 levels, full stop.**  Not 10 out of more - ten is what the
    feed carries.  The top-20 shape asked for in test 1B does not exist for
    Coinbase and is not faked.
2.  **The book is observable only when the collector writes a row, and most
    rows are trade rows.**  The collector conflates ``l2update`` messages and
    materialises its book only when it emits a row; on 2026-08-25 BTC/USD there
    are 3,527 book-only rows but 285,839 distinct top-of-book states, nearly all
    of them seen on trade rows.  The effective book-observation rate is thus
    close to the trade rate, which is what limits the shortest volatility
    horizon this feed can support.

Clock
-----
``event_time`` is the exchange timestamp of the message - of the update on a
book row, of the execution on a trade row - and it is monotone in receipt order
on 99.95% of rows.  It is the clock used throughout.

One honest caveat: on a trade row the attached book image is the collector's
book as of *receipt* of that trade, so stamping it with the trade's exchange
time shifts it by the difference between the book and trade transport lags
(medians 0.29 s and 0.09 s).  That is a sub-second effect; it matters only at
tau = 0.1 s and is flagged in the summary rather than corrected for.

Coherence filter
----------------
A row is used only if all ten levels are present on both sides with positive
size, the ladder is strictly monotone, and best bid < best ask.  Requiring the
**full publication window** is the same rule the Kraken pass applies at its own
depth of 100 levels, so the two feeds are filtered symmetrically rather than one
being held to a looser standard.

It also matters numerically.  The partial-window rows are not merely thin: they
are stub books carrying a single $1 bid against a normal ask, giving a mid near
39,000 while the market is at 78,000.  There are nine of them on 2026-08-26, and
each puts a 2x round trip into the mid - enough, at a 0.05 s grid, to dominate
the short-horizon variance of the whole day.  The filter costs 0.09% of rows and
is counted in the audit.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

import measures as M
import vsconfig as C

N_LEVELS = 10

BID_PX = [f"bid_px_{i}" for i in range(N_LEVELS)]
BID_SZ = [f"bid_sz_{i}" for i in range(N_LEVELS)]
ASK_PX = [f"ask_px_{i}" for i in range(N_LEVELS)]
ASK_SZ = [f"ask_sz_{i}" for i in range(N_LEVELS)]
COLUMNS = (["recv_ts_ns", "event_time", "is_trade", "source_type", "trade_id",
            "trade_price", "trade_size", "trade_side"]
           + BID_PX + BID_SZ + ASK_PX + ASK_SZ)


def _ns(series: pd.Series) -> np.ndarray:
    """ISO-8601 exchange timestamps to int64 nanoseconds, UTC."""
    t = pd.to_datetime(series, format="ISO8601", utc=True)
    return t.astype("datetime64[ns, UTC]").astype("int64").to_numpy()


def _coherent(bpx, bsz, apx, asz):
    """Mask of rows whose book image is usable, and the level count per side.

    A level is present when both its price and its size are finite and the size
    is positive; levels must be contiguous from the touch, so the count is the
    first break.  The ladder must be strictly monotone away from the touch.
    """
    b_ok = np.isfinite(bpx) & np.isfinite(bsz) & (bsz > 0)
    a_ok = np.isfinite(apx) & np.isfinite(asz) & (asz > 0)
    # First False along each row -> number of contiguous present levels.
    nb = np.where(b_ok.all(1), N_LEVELS, b_ok.argmin(1))
    na = np.where(a_ok.all(1), N_LEVELS, a_ok.argmin(1))

    idx = np.arange(N_LEVELS)[None, :]
    inside_b = idx < nb[:, None]
    inside_a = idx < na[:, None]
    # Strict monotonicity over the present levels only.  Rows with no levels at
    # all differ inf from inf, which is a NaN the mask below discards anyway.
    with np.errstate(invalid="ignore"):
        db = np.diff(np.where(inside_b, bpx, -np.inf), axis=1)
        da = np.diff(np.where(inside_a, apx, np.inf), axis=1)
    mono_b = ((db < 0) | ~inside_b[:, 1:]).all(1)
    mono_a = ((da > 0) | ~inside_a[:, 1:]).all(1)

    # Full publication window on both sides, which is the same rule the Kraken
    # pass applies at its own depth (100 levels).  It is not a cosmetic filter:
    # the rows it removes are stub books - a single $1 bid with every other
    # level absent - whose mid lands near 39,000 while the market is at 78,000.
    # Nine such rows on 2026-08-26 alone put a 2x round trip into the mid, which
    # is enough to dominate the short-horizon variance of a whole day.  Not one
    # of them carries a full window, and the rule costs 0.09% of rows.
    ok = (nb == N_LEVELS) & (na == N_LEVELS) & mono_b & mono_a
    ok &= np.where(ok, bpx[:, 0] < apx[:, 0], False)
    return ok, nb.astype(np.int32), na.astype(np.int32)


def _asof_fill(grid, ts, rows_idx):
    """Index into ``ts`` of the last observation at or before each grid point.

    Returns -1 where no observation precedes the grid point.
    """
    j = np.searchsorted(ts, grid, side="right") - 1
    return np.where(j >= 0, rows_idx[np.maximum(j, 0)], -1)


def run(ds: C.Dataset, progress=None, clock: str = "time") -> dict:
    """Read one Coinbase asset and return the same measurement tapes as Kraken.

    ``clock`` selects where the book is sampled:

    * ``"time"``  - previous-tick onto a ``SHAPE_SAMPLE_S`` grid, so each sample
      represents an equal slice of wall-clock time.
    * ``"event"`` - every N-th coherent row, so each sample represents an equal
      number of book materialisations.  On this feed most rows are trade rows,
      so the event clock here is close to a trade clock - which is exactly why
      it gives a different answer.
    """
    if clock not in ("time", "event"):
        raise ValueError(f"clock must be 'time' or 'event', not {clock!r}")
    eval_lo, eval_hi = C.day_bounds_ns(ds.dates)
    shape_step = int(round(C.SHAPE_SAMPLE_S * 1e9))

    shape_grid = np.arange(eval_lo, eval_hi, shape_step, dtype=np.int64)

    stride = 1
    if clock == "event":
        n_rows = sum(pq.ParquetFile(C.DATA_DIR / f).metadata.num_rows
                     for f in ds.files)
        stride = max(1, int(round(n_rows / C.EVENT_SAMPLE_TARGET)))
    ev_seen = 0
    ev_bid: list[np.ndarray] = []
    ev_ask: list[np.ndarray] = []
    ev_mid: list[np.ndarray] = []
    ev_ts: list[np.ndarray] = []
    ev_nb: list[np.ndarray] = []
    ev_na: list[np.ndarray] = []

    k = N_LEVELS
    s_bid = np.full((shape_grid.size, k), np.nan)
    s_ask = np.full((shape_grid.size, k), np.nan)
    s_mid = np.full(shape_grid.size, np.nan)
    s_exch = np.full(shape_grid.size, -1, np.int64)
    s_nb = np.zeros(shape_grid.size, np.int32)
    s_na = np.zeros(shape_grid.size, np.int32)

    obs_ts: list[np.ndarray] = []
    obs_mid: list[np.ndarray] = []

    # Feed liveness: every row carries a book image, so silence means no rows at
    # all - not no price change.  Most rows here are trade rows, so silence
    # tracks trading activity; the rate-relative threshold is what stops a quiet
    # Coinbase SOL morning from being scored as an outage.
    live = M.Liveness()

    t_ts: list[np.ndarray] = []
    t_qty: list[np.ndarray] = []
    t_px: list[np.ndarray] = []
    t_side: list[np.ndarray] = []
    t_id: list[np.ndarray] = []

    audit = {
        "raw_rows": 0, "trade_rows": 0, "book_only_rows": 0,
        "raw_rows_eval": 0, "trade_rows_eval": 0,
        "incoherent_book_rows": 0, "coherent_book_states": 0,
        "distinct_top_of_book_states": 0,
        "event_time_reversals": 0,
        "first_exch_ns": None, "last_exch_ns": None,
        "first_recv_ns": None, "last_recv_ns": None,
    }

    # Carry the last coherent state across row-group and file boundaries so a
    # grid point in a quiet stretch still resolves to the state in force.
    carry_ts = np.zeros(0, np.int64)
    carry_bid = np.zeros((0, k))
    carry_ask = np.zeros((0, k))
    carry_mid = np.zeros(0)
    carry_nb = np.zeros(0, np.int32)
    carry_na = np.zeros(0, np.int32)
    prev_top = None

    for fname in ds.files:
        path = C.DATA_DIR / fname
        if not path.exists():
            raise FileNotFoundError(f"required dataset missing: {path}")
        pf = pq.ParquetFile(path)
        for rg in range(pf.num_row_groups):
            df = pf.read_row_group(rg, columns=COLUMNS).to_pandas()
            n = len(df)
            if n == 0:
                continue
            audit["raw_rows"] += n
            is_tr = df["is_trade"].to_numpy(dtype=bool)
            audit["trade_rows"] += int(is_tr.sum())
            audit["book_only_rows"] += int((~is_tr).sum())

            ts = _ns(df["event_time"])
            recv = df["recv_ts_ns"].to_numpy(np.int64)
            if audit["first_recv_ns"] is None:
                audit["first_recv_ns"] = int(recv.min())
            audit["last_recv_ns"] = int(recv.max())
            audit["event_time_reversals"] += int((np.diff(ts) < 0).sum())

            bpx = df[BID_PX].to_numpy(np.float64)
            bsz = df[BID_SZ].to_numpy(np.float64)
            apx = df[ASK_PX].to_numpy(np.float64)
            asz = df[ASK_SZ].to_numpy(np.float64)

            ok, nb, na = _coherent(bpx, bsz, apx, asz)
            audit["incoherent_book_rows"] += int((~ok).sum())

            live.update(np.sort(ts))

            # ---- trades ------------------------------------------------
            tm = is_tr & (ts >= eval_lo) & (ts < eval_hi)
            if tm.any():
                audit["trade_rows_eval"] += int(tm.sum())
                t_ts.append(ts[tm])
                t_qty.append(df["trade_size"].to_numpy(np.float64)[tm])
                t_px.append(df["trade_price"].to_numpy(np.float64)[tm])
                t_side.append(df["trade_side"].to_numpy(dtype=object)[tm])
                t_id.append(df["trade_id"].to_numpy(dtype=object)[tm])

            # ---- book states -------------------------------------------
            sel = ok
            audit["coherent_book_states"] += int(sel.sum())
            audit["raw_rows_eval"] += int(((ts >= eval_lo) & (ts < eval_hi)).sum())
            if not sel.any():
                continue
            g_ts = ts[sel]
            g_bid = bsz[sel]
            g_ask = asz[sel]
            g_b0 = bpx[sel][:, 0]
            g_a0 = apx[sel][:, 0]
            g_m = 0.5 * (g_b0 + g_a0)

            top = np.column_stack([g_b0, g_a0, g_bid[:, 0], g_ask[:, 0]])
            chg = np.ones(top.shape[0], bool)
            chg[1:] = (top[1:] != top[:-1]).any(1)
            if prev_top is not None and top.shape[0]:
                chg[0] = bool((top[0] != prev_top).any())
            audit["distinct_top_of_book_states"] += int(chg.sum())
            prev_top = top[-1] if top.shape[0] else prev_top

            # Prepend the carry, then restore exchange-time order: event_time
            # reverses on ~0.05% of rows, and as-of sampling needs it sorted.
            g_ts = np.concatenate([carry_ts, g_ts])
            g_bid = np.concatenate([carry_bid, g_bid])
            g_ask = np.concatenate([carry_ask, g_ask])
            g_m = np.concatenate([carry_mid, g_m])
            g_nb = np.concatenate([carry_nb, nb[sel]])
            g_na = np.concatenate([carry_na, na[sel]])
            order = np.argsort(g_ts, kind="stable")
            g_ts, g_bid, g_ask = g_ts[order], g_bid[order], g_ask[order]
            g_m, g_nb, g_na = g_m[order], g_nb[order], g_na[order]

            if clock == "event":
                # Systematic sample over the coherent-row sequence, in feed
                # order: every N-th state counts once, whatever its dwell time.
                n_here = g_ts.size - carry_ts.size
                if n_here > 0:
                    idx = np.nonzero(((ev_seen + np.arange(n_here)) % stride) == 0)[0]
                    idx = idx + carry_ts.size
                    keep_ev = idx[(g_ts[idx] >= eval_lo) & (g_ts[idx] < eval_hi)]
                    if keep_ev.size:
                        ev_bid.append(g_bid[keep_ev].copy())
                        ev_ask.append(g_ask[keep_ev].copy())
                        ev_mid.append(g_m[keep_ev].copy())
                        ev_ts.append(g_ts[keep_ev].copy())
                        ev_nb.append(g_nb[keep_ev].copy())
                        ev_na.append(g_na[keep_ev].copy())
                    ev_seen += n_here

            lo, hi = int(g_ts[0]), int(g_ts[-1])
            a = int(np.searchsorted(shape_grid, lo, side="left"))
            b = int(np.searchsorted(shape_grid, hi, side="right"))
            if b > a:
                j = np.searchsorted(g_ts, shape_grid[a:b], side="right") - 1
                m = j >= 0
                if m.any():
                    jj = j[m]
                    pos = np.arange(a, b)[m]
                    s_bid[pos] = g_bid[jj]
                    s_ask[pos] = g_ask[jj]
                    s_mid[pos] = g_m[jj]
                    s_exch[pos] = g_ts[jj]
                    s_nb[pos] = g_nb[jj]
                    s_na[pos] = g_na[jj]

            # Mid observations, deduplicated on change.  Keep the *first* row
            # of each run of equal mids: that is the instant the mid took that
            # value, and as-of sampling anywhere inside the run must resolve to
            # it.  Keeping the last row instead would hand a grid point inside
            # the run the previous, different mid.
            keep = np.ones(g_m.size, bool)
            keep[1:] = g_m[1:] != g_m[:-1]
            obs_ts.append(g_ts[keep].copy())
            obs_mid.append(g_m[keep].copy())

            carry_ts = g_ts[-1:]
            carry_bid = g_bid[-1:]
            carry_ask = g_ask[-1:]
            carry_mid = g_m[-1:]
            carry_nb = g_nb[-1:]
            carry_na = g_na[-1:]
            if progress:
                progress(n)

    have = s_exch >= 0
    audit["valid_book_states"] = int(have.sum())
    audit["sampling_instants"] = int(shape_grid.size)
    audit["book_observations"] = audit["coherent_book_states"]
    lv = live.finish()
    gaps = lv.pop("gaps")
    audit.update(lv)

    trades_ts = np.concatenate(t_ts) if t_ts else np.zeros(0, np.int64)
    trades_qty = np.concatenate(t_qty) if t_qty else np.zeros(0)
    trades_px = np.concatenate(t_px) if t_px else np.zeros(0)
    trades_id = np.concatenate(t_id) if t_id else np.zeros(0, dtype=object)
    audit["duplicate_trade_ids"] = int(len(trades_id) - len(set(trades_id.tolist())))

    all_ts = np.concatenate([trades_ts, s_exch[have]]) if have.any() else trades_ts
    if all_ts.size:
        audit["first_exch_ns"] = int(all_ts.min())
        audit["last_exch_ns"] = int(all_ts.max())

    audit["clock"] = clock
    audit["event_stride"] = stride
    if clock == "event":
        ts = np.concatenate(ev_ts) if ev_ts else np.zeros(0, np.int64)
        shape = {
            "exch_ns": ts, "recv_ns": ts,
            "mid": np.concatenate(ev_mid) if ev_mid else np.zeros(0),
            "bid": np.concatenate(ev_bid) if ev_bid else np.zeros((0, k)),
            "ask": np.concatenate(ev_ask) if ev_ask else np.zeros((0, k)),
            "n_bid_levels": (np.concatenate(ev_nb) if ev_nb
                             else np.zeros(0, np.int32)),
            "n_ask_levels": (np.concatenate(ev_na) if ev_na
                             else np.zeros(0, np.int32)),
        }
        audit["valid_book_states"] = int(ts.size)
        audit["sampling_instants"] = int(ts.size)
    else:
        shape = {
            "exch_ns": s_exch[have], "recv_ns": shape_grid[have],
            "mid": s_mid[have], "bid": s_bid[have], "ask": s_ask[have],
            "n_bid_levels": s_nb[have], "n_ask_levels": s_na[have],
        }
    o_ts = np.concatenate(obs_ts) if obs_ts else np.zeros(0, np.int64)
    o_mid = np.concatenate(obs_mid) if obs_mid else np.zeros(0)
    order = np.argsort(o_ts, kind="stable")
    quotes = {"exch_ns": o_ts[order], "mid": o_mid[order]}
    trades = {
        "exch_ns": trades_ts, "recv_ns": trades_ts,
        "price": trades_px, "qty": trades_qty,
        "side": np.concatenate(t_side) if t_side else np.zeros(0, dtype=object),
    }
    return {"shape": shape, "quotes": quotes, "trades": trades,
            "gaps": gaps, "audit": audit}
