"""
Two ways to put a number on "how much does the mid move in a day".

**A - realized volatility** (what ``daily_volatility`` reports).  Sum the squared
non-overlapping 5-minute log returns inside the day and take the root.  It
estimates the *diffusion* of the price: how far it wanders, accumulated from 288
independent increments.

**B - standard deviation of the mid itself.**  Take every mid sample in the day
and compute its standard deviation.  Simpler to state, and it measures something
real - but it measures the *dispersion of the price level around its own daily
mean*, which is not the same quantity.

They are connected, but only under an assumption.  For a driftless random walk
of volatility ``sigma`` per unit time observed over a day of length ``T``, the
time-average variance of the level about its own mean is

    E[ Var_t( m(t) ) ] = sigma^2 * T / 6

so ``sigma_day = sigma*sqrt(T) = sqrt(6) * Std(level)``.  The factor sqrt(6)
= 2.449 is what converts B into something comparable with A.

The assumption is doing real work.  Std(level) is driven by the single path the
day happened to take: a day that trends steadily has a large level-dispersion
and a modest realized volatility, and a day that oscillates inside a range has
the reverse.  A is an average over 288 increments; B is essentially one
observation of one excursion.  This script measures both on the data and then
shows, by simulation from a known random walk, how much less precise B is even
when its assumption holds exactly.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measures as M   # noqa: E402
import vsconfig as C   # noqa: E402

SQRT6 = np.sqrt(6.0)
N_SIM = 4000
RNG = np.random.default_rng(20260918)


def level_std_daily(ds: C.Dataset, grid_ns, mid, valid) -> pd.DataFrame:
    """Standard deviation of the mid level inside each UTC day."""
    rows = []
    for u in np.unique(M.day_index(grid_ns)):
        m = (M.day_index(grid_ns) == u) & valid
        if m.sum() < 100:
            continue
        v = mid[m]
        mu = float(v.mean())
        sd = float(v.std(ddof=1))
        rows.append({
            "exchange": ds.exchange, "asset": ds.asset,
            "date": pd.Timestamp(int(u) * 86_400_000_000_000,
                                 tz="UTC").date().isoformat(),
            "n_samples": int(m.sum()),
            "mean_mid": mu,
            "std_of_mid_usd": sd,
            "std_of_mid_rel": sd / mu,
            "implied_sigma_day": SQRT6 * sd / mu,
            "open_to_close_return": float(np.log(v[-1] / v[0])),
        })
    return pd.DataFrame(rows)


def precision_simulation() -> None:
    """How noisy is each estimator when the random-walk assumption is exactly true?"""
    n_steps = 288                       # 5-minute increments in a day
    sigma_day = 0.02                    # 2% per day, true value
    step = sigma_day / np.sqrt(n_steps)
    fine = 2000                         # mid samples per day for the level std

    rv, ls = np.empty(N_SIM), np.empty(N_SIM)
    for i in range(N_SIM):
        w = np.concatenate([[0.0], np.cumsum(RNG.normal(0, step / np.sqrt(fine / n_steps),
                                                        fine))])
        idx = np.linspace(0, fine, n_steps + 1).astype(int)
        r = np.diff(w[idx])
        rv[i] = np.sqrt(np.sum(r ** 2))
        ls[i] = SQRT6 * w.std(ddof=1)

    print(f"\nSimulation: {N_SIM:,} driftless random-walk days, "
          f"true sigma_day = {sigma_day:.4f}")
    print(f"  {'estimator':34s} {'mean':>9s} {'bias':>8s} {'rel. SD':>9s} "
          f"{'5th-95th pct':>22s}")
    for name, v in (("A realized vol, 288 returns", rv),
                    ("B sqrt(6) x std of level", ls)):
        lo, hi = np.percentile(v, [5, 95])
        print(f"  {name:34s} {v.mean():>9.5f} {v.mean() / sigma_day - 1:>+7.1%} "
              f"{v.std(ddof=1) / v.mean():>8.1%} "
              f"{f'[{lo:.4f}, {hi:.4f}]':>22s}")
    print(f"  B is {(ls.std(ddof=1) / ls.mean()) / (rv.std(ddof=1) / rv.mean()):.1f}x "
          f"noisier than A, with the random-walk assumption holding exactly.")


def main() -> None:
    step_ns = int(round(C.MID_GRID_S * 1e9))
    gap_col = ["start_ns", "end_ns"]
    out = []
    for ds in C.DATASETS:
        q = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__quotes.parquet")
        g = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__gaps.parquet")[gap_col]
        lo, hi = C.day_bounds_ns(ds.dates)
        grid, mid, valid = M.asof_grid(q["exch_ns"].to_numpy(),
                                       q["mid"].to_numpy(), lo, hi, step_ns,
                                       g.to_numpy(np.int64))
        seg = M.segment_ids(valid)
        b = level_std_daily(ds, grid, mid, valid)
        a = M.realized_daily_volatility(ds, grid, mid, valid, seg)
        col = f"sigma_day_{C.DAILY_VOL_HEADLINE_S:g}s"
        m = b.merge(a[["date", col]], on="date")
        m = m.rename(columns={col: "realized_sigma_day"})
        m["ratio_B_over_A"] = m.implied_sigma_day / m.realized_sigma_day
        out.append(m)

    df = pd.concat(out, ignore_index=True)
    df.to_csv(C.TAB_DIR / "check_daily_vol_methods.csv", index=False)

    pd.set_option("display.width", 250)
    print("Per day: A = realized (5-min returns), B = sqrt(6) x std of the mid level\n")
    print(df[["exchange", "asset", "date", "std_of_mid_usd", "std_of_mid_rel",
              "implied_sigma_day", "realized_sigma_day", "ratio_B_over_A",
              "open_to_close_return"]].to_string(
        index=False, float_format=lambda v: f"{v:,.5g}"))

    print("\n3-day averages:")
    print(f"  {'dataset':26s} {'A realized':>11s} {'B level-std':>12s} "
          f"{'B/A':>7s} {'|open-close| mean':>18s}")
    for ds in C.DATASETS:
        d = df[(df.exchange == ds.exchange) & (df.asset == ds.asset)]
        print(f"  {ds.label:26s} {d.realized_sigma_day.mean():>11.5f} "
              f"{d.implied_sigma_day.mean():>12.5f} "
              f"{d.implied_sigma_day.mean() / d.realized_sigma_day.mean():>7.2f} "
              f"{d.open_to_close_return.abs().mean():>18.5f}")

    precision_simulation()
    print(f"\nwritten: {C.TAB_DIR / 'check_daily_vol_methods.csv'}")


if __name__ == "__main__":
    main()
