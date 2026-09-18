"""
Figures for TEST 5, laid out after Cont, Stoikov and Talreja (2010), Figure 1:
arrival rate and cancellation rate against distance from the opposite best
quote, data and fitted model on the same axes.

Two things are drawn that the paper does not have, because this data needs them:

* the **price-anchored** estimate alongside the paper's fixed-index one, so the
  reader can see where the coordinate slide matters (it does, at i = 1-2, and
  almost nowhere else);
* the paper's own Sky Perfect numbers as a faint reference, to give the shape a
  published yardstick - a different market in a different decade, so a shape
  comparison only, never a target.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import vsconfig as C
from sfcore import plotting as pl
from test5_cst import CST_TABLE2, FIT_MAX, IMAX

NAIVE_KW = dict(marker="o", ls="-", ms=5.5, lw=2.0)
PX_KW = dict(marker="s", ls="--", ms=4.5, lw=1.7, color="#374151")
FIT_KW = dict(ls=":", lw=1.6, color="#9CA3AF")


def _pooled(tab: pd.DataFrame) -> pd.DataFrame:
    """Bid and ask averaged, as CST do (their Q is the mean of Q_A and Q_B)."""
    return tab.groupby("distance_ticks").agg(
        lam=("lambda_per_min", "mean"),
        th=("theta_per_min", "mean"),
        lam_px=("lambda_per_sec_price_anchored", "mean"),
        th_px=("theta_per_sec_price_anchored", "mean"),
        Q=("Q_i_in_limit_order_units", "mean"))


def cst_figure(ds: C.Dataset, tab: pd.DataFrame, diag: dict, path):
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.2, height=4.5)
    g = _pooled(tab)
    i = g.index.to_numpy()

    ax = axes[0]
    ax.plot(i, g.lam, color=ds.colour, label="data (fixed distance index)",
            **NAIVE_KW)
    ax.plot(i, g.lam_px * 60.0, label="data (price-anchored)", **PX_KW)
    k, a = diag["power_law_k"], diag["power_law_alpha"]
    if np.isfinite(k) and np.isfinite(a):
        ax.plot(i, k * 60.0 * i ** (-a), label=f"$k/i^\\alpha$ fit", **FIT_KW)
    ax.set_xticks(i)
    ax.set_ylim(bottom=0)
    pl.finish(ax, title=r"Limit-order arrival rate  $\lambda(i)$",
              xlabel="distance from the opposite best quote (ticks)",
              ylabel="events per minute", legend=True,
              note=(f"Counts of size increases at each tick distance, divided "
                    f"by observed time. Power law fitted over i = 1..{FIT_MAX} "
                    f"as in the paper: k = {k * 60:.2f}/min, "
                    f"alpha = {a:.2f}, R2 = {diag['power_law_r2']:.2f}. "
                    f"Fixed-index and price-anchored series separate only "
                    f"where the opposite quote moves, which is at the touch."))

    ax = axes[1]
    ax.plot(i, g.th, color=ds.colour, label="data (fixed distance index)",
            **NAIVE_KW)
    ax.plot(i, g.th_px * 60.0, label="data (price-anchored)", **PX_KW)
    ax.set_xticks(i)
    ax.set_ylim(bottom=0)
    pl.finish(ax, title=r"Cancellation rate  $\theta(i)$",
              xlabel="distance from the opposite best quote (ticks)",
              ylabel="per resting order, per minute", legend=True,
              note=(f"Cancellations per minute per unit of resting queue, "
                    f"executions excluded by matching against the trade "
                    f"channel. theta(1) = {g.th.loc[1]:.1f}/min means the "
                    f"quantity resting one tick from the opposite quote is "
                    f"cancelled at {g.th.loc[1] / 60:.2f} times its own size "
                    f"per second. Market-order rate mu = "
                    f"{diag['mu_per_min']:.2f}/min."))

    fig.suptitle(f"Cont-Stoikov-Talreja rates - {ds.label}", x=0.01, ha="left",
                 fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def compare_figure(tabs: dict, diags: dict, path):
    pl.apply_style()
    keys = [k for k in C.BY_KEY if k in tabs]
    fig, axes = pl.new_figure(1, 3, width=4.6, height=4.4)
    ref_i = np.array(sorted(CST_TABLE2["lambda"]))

    ax = axes[0]
    for key in keys:
        ds, g = C.BY_KEY[key], _pooled(tabs[key])
        ax.plot(g.index, g.lam, "o-", ms=4.5, lw=1.8, color=ds.colour,
                label=ds.label)
    ax.plot(ref_i, [CST_TABLE2["lambda"][j] for j in ref_i], "^:", ms=4,
            lw=1.4, color="#9CA3AF", label="CST 2010, Sky Perfect")
    ax.set_xticks(range(1, IMAX + 1))
    ax.set_yscale("log")
    pl.finish(ax, title=r"Arrival rate $\lambda(i)$",
              xlabel="distance from opposite best quote (ticks)",
              ylabel="events per minute (log)", legend=True,
              note="Log axis: these four span two decades against the paper's "
                   "Tokyo equity. The reference is a different market in a "
                   "different decade and is here for shape, not level.")

    ax = axes[1]
    for key in keys:
        ds, g = C.BY_KEY[key], _pooled(tabs[key])
        ax.plot(g.index, g.th, "o-", ms=4.5, lw=1.8, color=ds.colour,
                label=ds.label)
    ax.plot(ref_i, [CST_TABLE2["theta"][j] for j in ref_i], "^:", ms=4, lw=1.4,
            color="#9CA3AF", label="CST 2010, Sky Perfect")
    ax.set_xticks(range(1, IMAX + 1))
    ax.set_yscale("log")
    pl.finish(ax, title=r"Cancellation rate $\theta(i)$",
              xlabel="distance from opposite best quote (ticks)",
              ylabel="per resting order, per minute (log)",
              note="The paper's model wants this fastest at the touch and "
                   "falling away. The two SOL books do that; the two BTC "
                   "books invert it, because their tick is so fine that "
                   "levels 2-10 hold almost nothing and the few orders that "
                   "appear there are fleeting - see the queue-length panel, "
                   "and read those points as a ratio of two small numbers.")

    ax = axes[2]
    for key in keys:
        ds, g = C.BY_KEY[key], _pooled(tabs[key])
        ax.plot(g.index, g.Q, "o-", ms=4.5, lw=1.8, color=ds.colour,
                label=ds.label)
    ax.set_xticks(range(1, IMAX + 1))
    pl.finish(ax, title=r"Queue length $Q_i$",
              xlabel="distance from opposite best quote (ticks)",
              ylabel="average size, in limit-order units",
              note="What the two rates produce between them, and it "
                   "reproduces test 1's split: quantity accumulates with "
                   "depth on the SOL books, where arrival is broadly flat in "
                   "price and cancellation falls steeply, and does not on the "
                   "BTC books, where both collapse past the first tick. Test "
                   "1 found the same rising and falling ladders from the "
                   "stock side rather than the flow side.")

    fig.suptitle("Arrival, cancellation and queue length by tick distance",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.93))
    return pl.save(fig, path)
