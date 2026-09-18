"""
Figures for TEST 4 - level-by-level arrival, cancellation and turnover.

Kept in its own module so the existing tests' plotting is untouched.  Style
comes from ``sfcore.plotting``, as everywhere else in this project.

Three figures per exchange x asset:

* **A** raw quantity flow per second, by level - what actually moves.
* **B** the same standardised by resting depth exposure, which is the plot to
  compare levels on: raw flow at L10 can beat L1 simply because L10 holds more.
* **C** hourly stability of the standardised rates, at four levels rather than
  ten, so the lines can be told apart.

Series identity never rests on colour alone: add, cancel and executed each get
their own marker and dash pattern as well, and the four levels in figure C are
labelled at the right-hand end of the line.
"""

from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd

import vsconfig as C
from sfcore import plotting as pl

#: add / cancel / executed - ordered, and never cycled.
ADD_KW = dict(marker="o", ls="-", ms=5, lw=1.9)
CAN_KW = dict(marker="s", ls="--", ms=4.5, lw=1.9, color="#374151")
EXE_KW = dict(marker="^", ls=":", ms=4.5, lw=1.6, color="#9CA3AF")

#: Levels shown in the hourly figure.  Ten lines on one axis is unreadable.
HOURLY_LEVELS = (1, 2, 5, 10)


def _cancel_label(ds: C.Dataset) -> str:
    """What the non-executed removal may honestly be called on this feed."""
    return "cancelled" if ds.is_l3 else "removed, not matched to a fill"


def _reliability_note(ds: C.Dataset) -> str:
    if ds.is_l3:
        return (" Removals are split by matching each against trades at the "
                "same price, side and time; 97-98% of traded quantity finds a "
                "passive removal on this feed, so the split is real.")
    return (" This feed's trade and book channels cannot be aligned - the "
            "collector conflates updates, so a fill's removal is often never "
            "written as its own state, and only 7-23% of traded quantity finds "
            "one. The middle series is therefore **depth removal that did not "
            "match a fill**, not cancellation, and it contains most of the "
            "executions. Compare venues on total removal, not on this.")


def _panels(ds: C.Dataset, tab: pd.DataFrame, cols, ylabel, title, note, path,
            logy: bool):
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.0, height=4.4)
    add_col, can_col, exe_col = cols
    for ax, side in zip(axes, ("bid", "ask")):
        d = tab[tab.side == side].sort_values("level")
        x = d.level.to_numpy()
        ax.plot(x, d[add_col], color=ds.colour, label="added", **ADD_KW)
        ax.plot(x, d[can_col], label=_cancel_label(ds), **CAN_KW)
        if exe_col in d:
            ax.plot(x, d[exe_col], label="executed", **EXE_KW)
        ax.set_xticks(x)
        if logy:
            ax.set_yscale("log")
        else:
            ax.set_ylim(bottom=0)
        pl.finish(ax, title=f"{side.capitalize()} side",
                  xlabel="price-level rank away from the touch (1 = best quote)",
                  ylabel=ylabel, legend=(side == "bid"),
                  note=(note + _reliability_note(ds)) if side == "bid" else "")
    fig.suptitle(f"{title} - {ds.label}", x=0.01, ha="left", fontsize=12,
                 fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def raw_flow_figure(ds: C.Dataset, tab: pd.DataFrame, path):
    """Plot A - quantity per second arriving and leaving at each level."""
    return _panels(
        ds, tab,
        ("raw_add_qty_per_sec", "raw_cancel_qty_per_sec",
         "raw_executed_qty_per_sec"),
        f"quantity per second ({ds.unit}/s)",
        "Liquidity arrival and removal by level",
        ("Quantity arriving and leaving each price-level rank, per second of "
         "observed time. These are raw flows, so a deep level can beat the "
         "touch simply by holding more - see the depth-standardised figure for "
         "the comparison across levels. Log axis: executed quantity runs one "
         "to two decades below the other two series, and on a linear axis it "
         "is a flat line on the floor."),
        path, logy=True)


def standardized_figure(ds: C.Dataset, tab: pd.DataFrame, path):
    """Plot B - the same flow relative to the quantity resting there."""
    return _panels(
        ds, tab,
        ("standardized_add_rate_per_sec", "standardized_cancel_rate_per_sec",
         "standardized_executed_rate_per_sec"),
        "rate (1/s)",
        "Depth-standardised arrival and removal rates by level",
        ("Flow divided by the time-integrated resting depth at the same level, "
         "E_k = integral of Q_k(t)dt, accumulated from the dwell time of every "
         "coherent book state. A cancel rate of 0.4/s means cancelled quantity "
         "runs at about 40% of the quantity resting there, per second. Lot size "
         "cancels top and bottom, so this number is the same in base units or "
         "in lots. This is the panel to compare levels on. Log axis, so the "
         "executed series - one to two decades below the others - is visible "
         "rather than flat on the floor."),
        path, logy=True)


def hourly_figure(ds: C.Dataset, hourly: pd.DataFrame, tab: pd.DataFrame, path):
    """Plot C - are the standardised rates stable over the three days?"""
    pl.apply_style()
    fig, axes = pl.new_figure(2, 1, width=8.6, height=3.4)
    cmap = matplotlib.colormaps["viridis"]

    # Sides pooled the only way a rate can be pooled: sum the quantity and sum
    # the exposure, then divide.  Averaging the two rates would weight a thin
    # side the same as a thick one.
    g = (hourly.groupby(["hour", "level"])
         .agg(added_qty=("added_qty", "sum"),
              removed_qty=("removed_qty", "sum"),
              expo=("depth_exposure_qty_seconds", "sum"))
         .reset_index())
    g["lam_add"] = g.added_qty / g.expo
    g["lam_rem"] = g.removed_qty / g.expo
    g["t"] = pd.to_datetime(g.hour, format="ISO8601", utc=True)

    spans = {}
    for ax, col, what in ((axes[0], "lam_add", "arrival"),
                          (axes[1], "lam_rem", "removal")):
        for i, lv in enumerate(HOURLY_LEVELS):
            d = g[g.level == lv].sort_values("t")
            if d.empty:
                continue
            colour = cmap(0.06 + 0.82 * i / max(len(HOURLY_LEVELS) - 1, 1))
            ax.plot(d.t, d[col], "-", lw=1.5, color=colour)
            ax.annotate(f"L{lv}", (d.t.iloc[-1], d[col].iloc[-1]),
                        xytext=(4, 0), textcoords="offset points", fontsize=8,
                        color=colour, va="center", fontweight="semibold")
            v = d[col].to_numpy()
            v = v[np.isfinite(v) & (v > 0)]
            if v.size:
                spans[(lv, what)] = v.max() / v.min()
        ax.set_ylim(bottom=0)
        pl.finish(ax, title=f"Standardised {what} rate, hourly",
                  xlabel="UTC hour", ylabel="rate (1/s)")

    worst = max(spans.values()) if spans else float("nan")
    axes[1]._sf_note = pl._wrap_to_axes(
        axes[1],
        f"Bid and ask pooled by summing quantity and exposure separately, then "
        f"dividing. Levels {', '.join('L%d' % lv for lv in HOURLY_LEVELS)} "
        f"only - ten lines on one axis cannot be read - and each is labelled at "
        f"its right-hand end. Widest hour-to-hour swing across these levels is "
        f"{worst:.1f}x; all ten levels are in "
        f"tables/level_flow_rates_hourly.csv.")
    fig.suptitle(f"Stability of the standardised rates - {ds.label}", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def compare_figure(tabs: dict, path):
    """All four markets: the standardised profile, and the cancel/add balance."""
    pl.apply_style()
    keys = [k for k in C.BY_KEY if k in tabs]
    fig, axes = pl.new_figure(1, 3, width=4.6, height=4.3)

    for ax, col, title, note in (
        (axes[0], "standardized_add_rate_per_sec",
         "Arrival rate by level",
         "Quantity arriving per second per unit of resting quantity. Bid and "
         "ask pooled by summing quantity and exposure. Log axis: the four "
         "markets differ by more than a decade at the touch."),
        (axes[1], "standardized_removal_rate_per_sec",
         "Removal rate by level",
         "Total non-positive depth change - cancelled and executed together - "
         "because that is the quantity that means the same thing on both "
         "feeds. Kraken can split it and Coinbase cannot, so splitting it here "
         "would compare two different things."),
    ):
        num = "added_qty" if "add" in col else "removed_qty"
        for key in keys:
            ds, t = C.BY_KEY[key], tabs[key]
            gg = t.groupby("level").agg(
                num=(num, "sum"), e=("depth_exposure_qty_seconds", "sum"))
            ax.plot(gg.index, gg.num / gg.e, "o-", ms=4.5, lw=1.8,
                    color=ds.colour, label=ds.label)
        ax.set_xticks(range(1, 11))
        ax.set_yscale("log")
        pl.finish(ax, title=title, xlabel="price-level rank", ylabel="rate (1/s)",
                  legend=(ax is axes[0]), note=note)

    ax = axes[2]
    for key in keys:
        ds, t = C.BY_KEY[key], tabs[key]
        gg = t.groupby("level").agg(a=("added_qty", "sum"),
                                    c=("removed_qty", "sum"))
        ax.plot(gg.index, gg.c / gg.a, "o-", ms=4.5, lw=1.8, color=ds.colour,
                label=ds.label)
    ax.axhline(1.0, **pl.REFERENCE_KW)
    ax.set_xticks(range(1, 11))
    pl.finish(ax, title="Removed quantity per unit added",
              xlabel="price-level rank", ylabel="removed / added",
              note="Above the dashed line more quantity left that level than "
                   "arrived over the three days, below it the "
                   "reverse. The standardisation drops out of this ratio "
                   "entirely - it is the same number raw or standardised - so "
                   "it is the cleanest cross-market comparison of the three.")

    fig.suptitle("Level-by-level liquidity turnover across the four datasets",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.93))
    return pl.save(fig, path)
