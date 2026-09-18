"""
Streaming passes over the raw feed for the liquidity-refill module.

Both passes drive ``sfcore.book.process_chunk`` - the framework's validated L3
reconstruction - with the framework's own reader.  Nothing here re-implements
the book; the module only chooses which files to feed it and which of its
optional output buffers to attach.

Pass 1 walks the whole Jul 5 - Aug 5 sample and writes the aggressive-order and
top-of-book tapes.  Pass 2 walks it again with the shock list attached, so the
kernel samples the coherent book state on a horizon grid after each shock and
writes the L3 lifecycle rows inside the shock windows.

Segments
--------
The book is cold-started once per *contiguous* run of readable daily files.
``2026-07-14.parquet`` has no parquet footer, so the sample splits into
Jul 5 - Jul 13 and Jul 15 - Aug 5.  Carrying a day-old book across that hole
would leave stale levels pinning the depth window, so each segment starts from
an empty book; the first ``SEGMENT_WARMUP_MINUTES`` of a segment update the book
but are excluded from the shock universe.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from tqdm import tqdm

from sfcore import book as bk
from sfcore import reader as rd
from sfcore import tapes as tp

from . import rpconfig as rc


# ---------------------------------------------------------------------------
# File discovery
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Segment:
    """A contiguous run of readable daily files, reconstructed from cold."""

    index: int
    files: list[Path]
    start_date: str
    end_date: str
    start_ns: int
    end_ns: int
    measure_from_ns: int      # start_ns + warm-up
    rows: int = 0


def _ns_of_date(date: str) -> int:
    return int(dt.datetime.fromisoformat(date)
               .replace(tzinfo=dt.timezone.utc).timestamp() * 1e9)


def _readable(path: Path) -> bool:
    try:
        pq.ParquetFile(path).metadata
        return True
    except Exception:
        return False


def discover_segments(verbose: bool = True) -> tuple[list[Segment], dict]:
    """Readable daily files of the sample, grouped into contiguous segments."""
    start = dt.date.fromisoformat(rc.SAMPLE_START)
    end = dt.date.fromisoformat(rc.SAMPLE_END)

    days: list[tuple[str, Path]] = []
    missing: list[str] = []
    unreadable: list[str] = []
    day = start
    while day <= end:
        iso = day.isoformat()
        path = rc.DATA_DIR / f"{iso}.parquet"
        if not path.exists():
            missing.append(iso)
        elif not _readable(path):
            unreadable.append(iso)
        else:
            days.append((iso, path))
        day += dt.timedelta(days=1)

    if not days:
        raise FileNotFoundError(f"no readable daily files in {rc.DATA_DIR}")

    segments: list[Segment] = []
    run: list[tuple[str, Path]] = []

    def _flush() -> None:
        if not run:
            return
        s0, s1 = run[0][0], run[-1][0]
        start_ns = _ns_of_date(s0)
        end_ns = _ns_of_date(s1) + 86_400_000_000_000
        segments.append(Segment(
            index=len(segments),
            files=[p for _, p in run],
            start_date=s0,
            end_date=s1,
            start_ns=start_ns,
            end_ns=end_ns,
            measure_from_ns=start_ns + int(rc.SEGMENT_WARMUP_MINUTES * 60e9),
            rows=sum(pq.ParquetFile(p).metadata.num_rows for _, p in run),
        ))

    for iso, path in days:
        if run and dt.date.fromisoformat(iso) - dt.date.fromisoformat(run[-1][0]) > dt.timedelta(days=1):
            _flush()
            run = []
        run.append((iso, path))
    _flush()

    manifest = {
        "sample_start": rc.SAMPLE_START,
        "sample_end": rc.SAMPLE_END,
        "calendar_days_in_sample": (end - start).days + 1,
        "days_used": len(days),
        "days_missing": missing,
        "days_unreadable": unreadable,
        "segments": [
            {"index": s.index, "start_date": s.start_date, "end_date": s.end_date,
             "n_files": len(s.files), "rows": s.rows,
             "warmup_minutes": rc.SEGMENT_WARMUP_MINUTES}
            for s in segments
        ],
        "total_rows": sum(s.rows for s in segments),
    }
    if verbose:
        print(f"sample {rc.SAMPLE_START}..{rc.SAMPLE_END}: "
              f"{len(days)} readable days in {len(segments)} segment(s), "
              f"{manifest['total_rows']:,} rows")
        if unreadable:
            print(f"  unreadable (excluded): {', '.join(unreadable)}")
        if missing:
            print(f"  missing (excluded): {', '.join(missing)}")
    return segments, manifest


# ---------------------------------------------------------------------------
# The shared streaming loop
# ---------------------------------------------------------------------------


@dataclass
class PassOutputs:
    """Optional sinks for one pass."""

    trades: tp.TapeWriter | None = None
    quotes: tp.TapeWriter | None = None
    fills: tp.TapeWriter | None = None
    on_events: object = None            # callable(ev_i64_view, ev_f64_view)
    snapshot_rows: list = field(default_factory=list)


def _hist_params(cfg):
    sp_lo, sp_hi = cfg.SPREAD_HIST_RANGE_BPS
    ct_lo, ct_hi = cfg.COST_HIST_RANGE_BPS
    return (float(np.log(sp_lo)), 1.0 / (np.log(sp_hi) - np.log(sp_lo)),
            float(np.log(ct_lo)), 1.0 / (np.log(ct_hi) - np.log(ct_lo)))


def run_pass(cfg, segments: list[Segment], outputs: PassOutputs,
             extras: tuple, desc: str, event_capacity: int = 0) -> dict:
    """Drive the framework kernel over every segment, cold-starting each one."""
    sizes = tuple(cfg.VIRTUAL_ORDER_SIZES_BTC)
    bands = tuple(cfg.DEPTH_BANDS_BPS)
    n_sizes, n_bands = len(sizes), len(bands)
    trade_cols = tp.trade_columns(bands, sizes)
    sp_loglo, sp_invrange, ct_loglo, ct_invrange = _hist_params(cfg)
    ref_size_idx = int(np.argmin(np.abs(np.asarray(sizes) - 1.0)))
    _rt_lo, _rt_hi = getattr(cfg, "RATIO_HIST_RANGE", (0.02, 200.0))
    _rt_loglo = float(np.log(_rt_lo))
    _rt_invrange = 1.0 / (np.log(_rt_hi) - _rt_loglo)

    ev_i64, ev_f64, ev_count = extras[13], extras[14], extras[15]
    total_rows = sum(s.rows for s in segments)
    bar = tqdm(total=total_rows, unit="ev", unit_scale=True, desc=desc,
               dynamic_ncols=True, smoothing=0.05)
    started = time.perf_counter()
    diag_per_segment = []

    q_count = np.zeros(1, dtype=np.int64)
    b_count = np.zeros(1, dtype=np.int64)
    f_count = np.zeros(1, dtype=np.int64)
    sv_count = np.zeros(1, dtype=np.int64)

    for seg in segments:
        state = bk.BookState(cfg)
        emit_from_ns = seg.measure_from_ns
        for batch, path in rd.iter_batches(seg.files, cfg.READ_BATCH_ROWS,
                                           cfg.TICK_SIZE,
                                           cfg.SMOKE_TEST_ROWS_PER_DAY):
            n = batch.n
            n_trade_rows = int(np.count_nonzero(batch.etype == rd.ET_TRADE))
            q_ts = np.zeros((n, 2), dtype=np.int64)
            q_val = np.zeros((n, 8), dtype=np.float32)
            cap_b = n_trade_rows + 8
            b_ts = np.zeros((cap_b, 2), dtype=np.int64)
            b_val = np.zeros((cap_b, tp.burst_matrix_columns(n_bands, n_sizes)),
                             dtype=np.float64)
            f_ts = np.zeros(cap_b, dtype=np.int64)
            f_val = np.zeros((cap_b, 4), dtype=np.float64)
            sv = np.zeros((64, len(tp.SNAPSHOT_VALIDATION_COLUMNS)), dtype=np.float64)

            q_count[0] = b_count[0] = f_count[0] = sv_count[0] = 0
            ev_count[0] = 0

            bk.process_chunk(
                batch.recv_ns, batch.exch_ns, batch.etype, batch.side, batch.tick,
                batch.qty, batch.oid, n,
                state.lq, state.lt, state.lh, state.lv, state.ln,
                state.o_tick, state.o_qty, state.o_side, state.o_next, state.o_prev,
                state.o_key, state.h_key, state.h_val,
                state.S, state.F, state.prev_cost, state.prev_depth,
                state.cur_cost, state.cur_depth,
                state.rb_ts, state.rb_val,
                state.sizes, state.bands,
                q_ts, q_val, q_count,
                b_ts, b_val, b_count,
                f_ts, f_val, f_count,
                sv, sv_count,
                state.acc_spread_tw, state.acc_spread_ew, state.acc_cost_tw,
                state.acc_cost_stats, state.acc_depth_sum, state.acc_qi,
                state.acc_hour, state.acc_gap_stats, state.acc_gap_hist,
                state.acc_ratio_stats, state.acc_ratio_hist,
                emit_from_ns, cfg.BOOK_DEPTH_LEVELS,
                1 if cfg.REPAIR_CROSSED_BOOK else 0,
                cfg.MIN_LEVELS_FOR_VALID_BOOK, cfg.MAX_LEVELS_PER_SIDE,
                cfg.TICK_SIZE, state.n_ticks, state.hmask, state.n_slots,
                sp_loglo, sp_invrange, ct_loglo, ct_invrange, cfg.HIST_BINS,
                cfg.QI_HIST_BINS, ref_size_idx, cfg.QUOTE_TAPE_DEPTH_BAND_INDEX,
                rc.GUARD_NS, state.gap_bins,
                state.ratio_bins, _rt_loglo, _rt_invrange,
                *extras,
            )

            nq, nbst, nf, nsv = (int(q_count[0]), int(b_count[0]),
                                 int(f_count[0]), int(sv_count[0]))
            nev = int(ev_count[0])

            if outputs.quotes is not None and nq:
                outputs.quotes.write({
                    "recv_ns": q_ts[:nq, 0], "exch_ns": q_ts[:nq, 1],
                    "bid_tick": q_val[:nq, 0].astype(np.int32),
                    "ask_tick": q_val[:nq, 1].astype(np.int32),
                    "bid_qty": q_val[:nq, 2], "ask_qty": q_val[:nq, 3],
                    "bid_depth": q_val[:nq, 4], "ask_depth": q_val[:nq, 5],
                    "bid_tick2": q_val[:nq, 6].astype(np.int32),
                    "ask_tick2": q_val[:nq, 7].astype(np.int32),
                })
            if outputs.trades is not None and nbst:
                block = {"recv_ns": b_ts[:nbst, 0], "exch_ns": b_ts[:nbst, 1]}
                for j, name in enumerate(trade_cols[2:]):
                    block[name] = b_val[:nbst, j]
                outputs.trades.write(block)
            if outputs.fills is not None and nf:
                outputs.fills.write({
                    "recv_ns": f_ts[:nf],
                    "sign": f_val[:nf, 0].astype(np.int8),
                    "price": f_val[:nf, 1], "qty": f_val[:nf, 2],
                    "burst_idx": f_val[:nf, 3].astype(np.int64),
                })
            if nsv:
                outputs.snapshot_rows.append(sv[:nsv].copy())
            if outputs.on_events is not None and nev:
                if nev >= ev_i64.shape[0]:
                    raise RuntimeError(
                        "lifecycle event buffer filled exactly - rows were "
                        f"dropped (capacity {ev_i64.shape[0]}). Raise it.")
                outputs.on_events(ev_i64[:nev], ev_f64[:nev])

            bar.update(n)
            bar.set_postfix_str(f"seg{seg.index} {path.stem}", refresh=False)

        S = state.S
        tested = int(S[bk.S_SIDE_TESTED])
        diag_per_segment.append({
            "segment": seg.index,
            "start_date": seg.start_date, "end_date": seg.end_date,
            "rows_processed": int(S[bk.S_N_ROWS]),
            "packets": int(S[bk.S_N_PACKETS]),
            "packets_measured": int(S[bk.S_EMITTED_PACKETS]),
            "aggressive_orders": int(S[bk.S_BURST]),
            "snapshot_blocks": int(S[bk.S_SNAP_BLOCKS]),
            "crossed_packets_after_repair": int(S[bk.S_CROSSED]),
            "levels_dropped_by_cross_repair": int(S[bk.S_REPAIRS]),
            "orphan_deletes": int(S[bk.S_ORPHAN_DELETE]),
            "bad_rows": int(S[bk.S_BAD_ROWS]),
            "level_overflow_events": int(S[bk.S_LEVEL_OVERFLOW]),
            "order_slot_exhaustion_events": int(S[bk.S_HASH_FULL]),
            "pre_trade_ring_misses": int(S[bk.S_RING_MISS]),
            "aggressor_side_agreement_exchange_aligned":
                round(S[bk.S_SIDE_AGREE] / tested, 5) if tested else None,
            "aggressor_side_agreement_receipt_aligned":
                round(S[bk.S_SIDE_AGREE_RECV] / tested, 5) if tested else None,
            "measured_time_hours": round(float(state.F[bk.F_TOTAL_W]) / 3.6e12, 3),
        })

    bar.close()
    return {"elapsed_seconds": round(time.perf_counter() - started, 1),
            "segments": diag_per_segment}


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, default=str)
