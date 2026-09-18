"""
Two independent checks on test 1.

**Check A - the read-out.**  ``krpass._read_levels`` walks the kernel's sorted
level index to pull the top-20 sizes per side.  Here the same ladder is rebuilt
from the kernel's raw tick-indexed quantity array by a completely different
route - take every tick with non-zero quantity, sort, take the ends - and the
two are required to agree exactly.  This tests the rank ordering and the level
aggregation without reference to any external data.

**Check B - the reconstruction, against the exchange's own book.**  Kraken
periodically publishes a full snapshot block: 100 price levels per side straight
from the matching engine.  Those blocks never enter the figures, so they are a
free out-of-sample comparison.

Check B has to be read with one thing in mind: **a snapshot block is a reconnect
marker**.  The exchange sends one when the subscription has just been
re-established, which is exactly the moment when the reconstruction has been
running on a feed that was dropping events.  Disagreement at those instants is
therefore expected, and it should be worse on the busier feed - Kraken BTC
carries 125 book messages a second against SOL's 30, so the same outage costs it
four times as many events.  The unconditional comparison has a second problem:
35 blocks is a small sample of a heavy-tailed size distribution, so the
difference in means is bootstrapped against 35 random draws from the 1 s samples
before it is called a difference at all.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C   # noqa: E402
import krpass          # noqa: E402
from sfcore import book as bk   # noqa: E402
from sfcore import reader as rd  # noqa: E402

K = 20
N_BOOT = 4000
RNG = np.random.default_rng(20260917)


# ---------------------------------------------------------------------------
# Check A
# ---------------------------------------------------------------------------


def check_readout(ds: C.Dataset, n_checks: int = 400) -> tuple[int, int]:
    """Rebuild the rank ladder by brute force and compare, at n_checks instants."""
    cfg = C.kernel_cfg(ds)
    st = bk.BookState(cfg)
    extras, nulls, logs = bk.null_extras(), krpass._nulls(), krpass._log_params(cfg)
    grid_ns = int(round(C.SHAPE_SAMPLE_S * 1e9))

    path = C.DATA_DIR / (ds.warmup_file or ds.files[0])
    out_b = np.zeros((1, K))
    out_a = np.zeros((1, K))
    checked = agree = 0

    for rbatch in pq.ParquetFile(path).iter_batches(batch_size=C.READ_BATCH_ROWS,
                                                    columns=rd.READ_COLUMNS):
        b = rd.decode_batch(rbatch, cfg.TICK_SIZE)
        n = b.n
        cap = n + int((b.recv_ns[-1] - b.recv_ns[0]) // grid_ns) + 64
        q_ts = np.zeros((cap, 2), np.int64)
        q_val = np.zeros((cap, 8), np.float32)
        q_count = np.zeros(1, np.int64)

        times = np.arange(b.recv_ns[0] // grid_ns + 1,
                          b.recv_ns[-1] // grid_ns + 1, dtype=np.int64) * grid_ns
        pos = np.searchsorted(b.recv_ns, times, side="right")
        keep = b.etype[np.maximum(pos - 1, 0)] != rd.ET_SNAPSHOT
        times, pos = times[keep], pos[keep]
        arrays = (b.recv_ns, b.exch_ns, b.etype, b.side, b.tick, b.qty, b.oid)
        sp = krpass._splice(arrays, pos,
                            (times + 1, np.zeros_like(times), krpass.ET_FLUSH,
                             -1, -1, 0.0, 0))
        ends = pos + np.arange(times.size, dtype=np.int64) + 1
        start = 0
        for j in range(times.size):
            end = int(ends[j])
            q_count[0] = 0
            krpass._call(st, cfg, *(a[start:end] for a in sp), end - start,
                         q_ts, q_val, q_count, 1 << 62, extras, nulls, logs)
            start = end
            if st.ln[0] < K or st.ln[1] < K:
                continue
            checked += 1
            krpass._read_levels(st.lv, st.ln, st.lq, K, out_b, out_a, 0)

            # Brute force: every tick carrying quantity, sorted, ends taken.
            bt = np.nonzero(st.lq[0] > 0)[0]
            at = np.nonzero(st.lq[1] > 0)[0]
            ref_b = st.lq[0][np.sort(bt)[::-1][:K]]
            ref_a = st.lq[1][np.sort(at)[:K]]
            if (np.array_equal(out_b[0], ref_b)
                    and np.array_equal(out_a[0], ref_a)):
                agree += 1
            if checked >= n_checks:
                return checked, agree
        if checked >= n_checks:
            break
    return checked, agree


# ---------------------------------------------------------------------------
# Check B
# ---------------------------------------------------------------------------


def snapshot_shapes(ds: C.Dataset):
    bids, asks, times = [], [], []
    lo, hi = C.day_bounds_ns(ds.dates)
    for fname in ds.files:
        t = pq.ParquetFile(C.DATA_DIR / fname).read(
            columns=["received_at_ns", "event_type", "side", "price", "qty"]
        ).to_pandas()
        t = t[t.event_type == "snapshot"]
        if t.empty:
            continue
        for recv, blk in t.groupby("received_at_ns"):
            if not (lo <= recv < hi):
                continue
            b = blk[blk.side == "buy"].groupby("price").qty.sum()
            a = blk[blk.side == "sell"].groupby("price").qty.sum()
            if len(b) < K or len(a) < K:
                continue
            bids.append(b.sort_index(ascending=False).to_numpy()[:K])
            asks.append(a.sort_index().to_numpy()[:K])
            times.append(int(recv))
    return np.array(bids), np.array(asks), np.array(times, dtype=np.int64)


def boot_band(pool: np.ndarray, m: int):
    """Central 95% of the mean of ``m`` draws from ``pool``."""
    idx = RNG.integers(0, pool.size, size=(N_BOOT, m))
    means = pool[idx].mean(axis=1)
    return np.percentile(means, [2.5, 97.5])


def main() -> None:
    rows = []
    print("CHECK A - rank read-out against a brute-force rebuild")
    for ds in C.DATASETS:
        if not ds.is_l3:
            continue
        checked, agree = check_readout(ds)
        print(f"  {ds.label}: {agree:,} / {checked:,} sampled states match "
              f"exactly on all {K} ranks, both sides"
              f"{'  OK' if agree == checked else '  *** MISMATCH ***'}")

    print("\nCHECK B - reconstruction against the exchange's published snapshots")
    for ds in C.DATASETS:
        if not ds.is_l3:
            continue
        sb, sa, st_ = snapshot_shapes(ds)
        sh = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__shape.parquet")
        rb = sh[[f"bid_sz_{i + 1}" for i in range(K)]].to_numpy()
        ra = sh[[f"ask_sz_{i + 1}" for i in range(K)]].to_numpy()
        m = len(st_)
        print(f"\n=== {ds.label}: {m} snapshot blocks vs {len(sh):,} sampled states")
        print(f"  {'rank':>4} | {'published':>10} {'sampled':>10} "
              f"{'95% band from 35 draws':>26} {'in band':>8} | "
              f"{'published':>10} {'sampled':>10} "
              f"{'95% band from 35 draws':>26} {'in band':>8}")
        n_in = n_tot = 0
        for r in range(K):
            line = f"  {r + 1:>4} |"
            for snap, rec in ((sb[:, r], rb[:, r]), (sa[:, r], ra[:, r])):
                s_m, r_m = snap.mean(), rec.mean()
                lo_, hi_ = boot_band(rec, m)
                ok = lo_ <= s_m <= hi_
                n_in += ok
                n_tot += 1
                line += (f" {s_m:>10.4g} {r_m:>10.4g} "
                         f"{f'[{lo_:.4g}, {hi_:.4g}]':>26} {'yes' if ok else 'NO':>8} |")
            print(line)
            rows.append({"exchange": ds.exchange, "asset": ds.asset, "level": r + 1,
                         "published_mean_bid": sb[:, r].mean(),
                         "sampled_mean_bid": rb[:, r].mean(),
                         "published_mean_ask": sa[:, r].mean(),
                         "sampled_mean_ask": ra[:, r].mean(),
                         "n_snapshot_blocks": m, "n_samples": len(sh)})
        print(f"  published mean inside the 95% band in {n_in}/{n_tot} of "
              f"rank x side cells")
    pd.DataFrame(rows).to_csv(C.TAB_DIR / "check_shape_vs_snapshot.csv", index=False)
    print(f"\nwritten: {C.TAB_DIR / 'check_shape_vs_snapshot.csv'}")


if __name__ == "__main__":
    main()
