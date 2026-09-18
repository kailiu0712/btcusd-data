"""
Is a 1 s clock grid the right way to average the book, or should every event
count?

Three different estimands hide behind the phrase "average displayed size":

    event-weighted   mean over book updates       - "at a random update"
    time-weighted    mean weighted by dwell time  - "at a random moment"
    grid-sampled     mean over a regular clock grid

The first two are genuinely different quantities, not two estimates of one
quantity.  The third is an *estimator* of the second, and the only questions
about it are bias (does a regular grid alias against anything periodic in the
feed?) and variance.

Two experiments, because the two feeds can answer different halves:

**A - Coinbase, exact.**  Every row carries the full 10-level image, so all
three can be computed in closed form over the whole sample.  This measures how
far apart the event and time measures actually are, and whether the 1 s grid
recovers the time-weighted answer.

**C - what event weighting does to the shape**, on both feeds: exactly on
Coinbase, and on Kraken through the event clock (``clock="event"``), which
flushes at every N-th packet boundary so that each sample is one book state
counted once.

**B - Kraken, resolution sweep.**  The exact dwell-weighted mean would need an
accumulator inside the reconstruction kernel, which is not this module's to
change.  Instead the same day is sampled at several grid spacings: if 1 s, 250
ms and 50 ms agree, the 1 s grid is not aliasing against anything and is not
short of samples.  Divergence at fine spacing would mean the opposite.
"""

from __future__ import annotations

import dataclasses
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C   # noqa: E402
import cbpass          # noqa: E402
import krpass          # noqa: E402

K = 10
GRIDS_S = (1.0, 0.25, 0.05)


# ---------------------------------------------------------------------------
# A - Coinbase: all three, exactly
# ---------------------------------------------------------------------------


def coinbase_exact(ds: C.Dataset) -> pd.DataFrame:
    lo, hi = C.day_bounds_ns(ds.dates)
    ts_all, bid_all, ask_all = [], [], []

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
            ok &= (ts >= lo) & (ts < hi)
            if ok.any():
                ts_all.append(ts[ok])
                bid_all.append(bsz[ok])
                ask_all.append(asz[ok])

    ts = np.concatenate(ts_all)
    bid = np.concatenate(bid_all)
    ask = np.concatenate(ask_all)
    order = np.argsort(ts, kind="stable")
    ts, bid, ask = ts[order], bid[order], ask[order]

    # Dwell time: how long each state held before the next observation.  The
    # last state's dwell is unknown, so it is dropped rather than guessed.
    dwell = np.diff(ts).astype(np.float64)
    ts, bid, ask = ts[:-1], bid[:-1], ask[:-1]

    rows = []
    for side, arr in (("bid", bid), ("ask", ask)):
        for k in range(K):
            v = arr[:, k]
            m = np.isfinite(v)
            rows.append({
                "exchange": ds.exchange, "asset": ds.asset, "side": side,
                "level": k + 1,
                "event_weighted": float(v[m].mean()),
                "time_weighted": float(np.average(v[m], weights=dwell[m])),
                "n_events": int(m.sum()),
            })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# B - Kraken: does the grid spacing matter?
# ---------------------------------------------------------------------------


def kraken_grid_sweep(ds: C.Dataset, date: str) -> pd.DataFrame:
    one = dataclasses.replace(ds, dates=(date,),
                              files=(f"Kraken_{ds.asset[:3].lower()}_{date}.parquet",))
    orig = C.SHAPE_SAMPLE_S
    out = []
    try:
        for g in GRIDS_S:
            C.SHAPE_SAMPLE_S = g
            krpass.C.SHAPE_SAMPLE_S = g
            t0 = time.time()
            res = krpass.run(one)
            sh = res["shape"]
            print(f"    {g:>5g} s grid: {sh['exch_ns'].size:>7,} samples, "
                  f"{time.time() - t0:.0f} s", flush=True)
            for side, arr in (("bid", sh["bid"]), ("ask", sh["ask"])):
                for k in range(K):
                    out.append({"exchange": ds.exchange, "asset": ds.asset,
                                "side": side, "level": k + 1, "grid_s": g,
                                "mean_size": float(np.nanmean(arr[:, k])),
                                "n_samples": int(sh["exch_ns"].size)})
    finally:
        C.SHAPE_SAMPLE_S = orig
        krpass.C.SHAPE_SAMPLE_S = orig
    return pd.DataFrame(out)


# ---------------------------------------------------------------------------
# C - Kraken: what event weighting would do to the shape
# ---------------------------------------------------------------------------


def kraken_event_weighted(ds: C.Dataset, date: str):
    """Event-weighted shape, measured directly on the event clock.

    ``krpass.run(clock="event")`` places its flush at every N-th packet
    boundary, so every sample is one book state and each counts once however
    briefly it held - which is the event-weighted measure, not an approximation
    of it.  (An earlier version of this check weighted fine time-grid samples by
    packets-per-cell; that was a stopgap before the event clock existed, and it
    understated the Kraken SOL effect by half.)
    """
    one = dataclasses.replace(ds, dates=(date,),
                              files=(f"Kraken_{ds.asset[:3].lower()}_{date}.parquet",))
    ev = krpass.run(one, clock="event")["shape"]
    tw = krpass.run(one, clock="time")["shape"]
    rows = []
    for side, e_arr, t_arr in (("bid", ev["bid"], tw["bid"]),
                               ("ask", ev["ask"], tw["ask"])):
        for k in range(K):
            rows.append({
                "exchange": ds.exchange, "asset": ds.asset, "side": side,
                "level": k + 1,
                "time_weighted": float(np.nanmean(t_arr[:, k])),
                "event_weighted": float(np.nanmean(e_arr[:, k])),
                "n_events": int(ev["exch_ns"].size),
            })
    df = pd.DataFrame(rows)
    df["event_over_time"] = df.event_weighted / df.time_weighted
    return df


def _ladder_ratio(df, col):
    """Level-10 over level-1, both sides pooled - the headline shape number."""
    m = df.groupby("level")[col].mean()
    return float(m.loc[K]) / float(m.loc[1])


def main() -> None:
    print("=" * 78)
    print("A. Coinbase - event-weighted vs time-weighted vs the 1 s grid")
    print("=" * 78)
    frames = []
    for ds in C.DATASETS:
        if ds.is_l3:
            continue
        ex = coinbase_exact(ds)
        grid = pd.read_csv(C.TAB_DIR / "book_shape_top10.csv")
        grid = grid[(grid.exchange == ds.exchange) & (grid.asset == ds.asset)]
        ex = ex.merge(grid[["side", "level", "mean_size"]], on=["side", "level"])
        ex = ex.rename(columns={"mean_size": "grid_1s"})
        ex["event_over_time"] = ex.event_weighted / ex.time_weighted
        ex["grid_over_time"] = ex.grid_1s / ex.time_weighted
        frames.append(ex)

        print(f"\n{ds.label}   ({int(ex.n_events.max()):,} coherent states)")
        print(f"  {'side':>4} {'lvl':>3} | {'event-wtd':>10} {'time-wtd':>10} "
              f"{'1 s grid':>10} | {'event/time':>10} {'grid/time':>10}")
        for r in ex.itertuples():
            print(f"  {r.side:>4} {r.level:>3} | {r.event_weighted:>10.4g} "
                  f"{r.time_weighted:>10.4g} {r.grid_1s:>10.4g} | "
                  f"{r.event_over_time:>10.3f} {r.grid_over_time:>10.3f}")
        print(f"  event/time : {ex.event_over_time.min():.3f} to "
              f"{ex.event_over_time.max():.3f}  (1.000 = the two measures agree)")
        print(f"  grid/time  : {ex.grid_over_time.min():.3f} to "
              f"{ex.grid_over_time.max():.3f}  (1.000 = the grid is unbiased)")
    cb = pd.concat(frames, ignore_index=True)
    cb.to_csv(C.TAB_DIR / "check_shape_weighting_coinbase.csv", index=False)

    print()
    print("=" * 78)
    print("B. Kraken - does the grid spacing change the answer?")
    print("=" * 78)
    frames = []
    for ds in C.DATASETS:
        if not ds.is_l3:
            continue
        print(f"\n{ds.label}, 2026-08-05 only")
        sw = kraken_grid_sweep(ds, "2026-08-05")
        frames.append(sw)
        base = sw[sw.grid_s == 1.0].set_index(["side", "level"]).mean_size
        print(f"  {'side':>4} {'lvl':>3} | "
              + " ".join(f"{g:>10g}s" for g in GRIDS_S)
              + f" | {'finest/1s':>10}")
        for side in ("bid", "ask"):
            for k in range(1, K + 1):
                vals = [float(sw[(sw.side == side) & (sw.level == k)
                                 & (sw.grid_s == g)].mean_size.iloc[0])
                        for g in GRIDS_S]
                print(f"  {side:>4} {k:>3} | "
                      + " ".join(f"{v:>11.4g}" for v in vals)
                      + f" | {vals[-1] / vals[0]:>10.4f}")
        ratio = []
        for side in ("bid", "ask"):
            for k in range(1, K + 1):
                a = float(sw[(sw.side == side) & (sw.level == k)
                             & (sw.grid_s == GRIDS_S[0])].mean_size.iloc[0])
                b = float(sw[(sw.side == side) & (sw.level == k)
                             & (sw.grid_s == GRIDS_S[-1])].mean_size.iloc[0])
                ratio.append(b / a)
        ratio = np.array(ratio)
        print(f"  finest grid / 1 s grid: {ratio.min():.4f} to {ratio.max():.4f}, "
              f"mean {ratio.mean():.4f}")
    pd.concat(frames, ignore_index=True).to_csv(
        C.TAB_DIR / "check_shape_weighting_kraken.csv", index=False)

    print()
    print("=" * 78)
    print("C. What event weighting would do to the shape")
    print("=" * 78)
    print("\nHeadline shape number: mean size at level 10 / mean size at "
          "level 1, both sides pooled.\n")
    print(f"  {'dataset':26} | {'time-weighted':>14} {'event-weighted':>15} "
          f"{'change':>9}")
    rows = []
    for ds in C.DATASETS:
        if ds.is_l3:
            ev = kraken_event_weighted(ds, "2026-08-05")
            tw_r = _ladder_ratio(ev, "time_weighted")
            ev_r = _ladder_ratio(ev, "event_weighted")
            note = "direct, 1 day"
        else:
            d = cb[(cb.exchange == ds.exchange) & (cb.asset == ds.asset)]
            tw_r = _ladder_ratio(d, "time_weighted")
            ev_r = _ladder_ratio(d, "event_weighted")
            note = "exact"
            ev = d
        print(f"  {ds.label:26} | {tw_r:>14.2f} {ev_r:>15.2f} "
              f"{ev_r / tw_r - 1:>+8.1%}   ({note})")
        rows.append({"exchange": ds.exchange, "asset": ds.asset,
                     "basis": note,
                     "ladder_ratio_time_weighted": tw_r,
                     "ladder_ratio_event_weighted": ev_r,
                     "relative_change": ev_r / tw_r - 1,
                     "level1_event_over_time": float(
                         ev[ev.level == 1].event_over_time.mean()),
                     "level10_event_over_time": float(
                         ev[ev.level == K].event_over_time.mean())})
    pd.DataFrame(rows).to_csv(C.TAB_DIR / "check_shape_weighting_summary.csv",
                              index=False)
    print("\nwritten: tables/check_shape_weighting_{coinbase,kraken,summary}.csv")


if __name__ == "__main__":
    main()
