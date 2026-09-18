"""
Figures.  House style is imported from ``sfcore.plotting`` (read-only) so these
plots read as part of the same document as the rest of the project.

Rules applied throughout, because the layouts are built around them:

* **One y-axis per panel, always.**  BTC sizes and SOL sizes never share an
  axis, and neither do a volume rate and a volatility.  Where two quantities of
  different scale must be compared the answer is small multiples or a
  dimensionless normalisation, never a second axis.
* **Identity is never carried by colour alone.**  Bid and ask are separated by
  position and by a direct label; the four datasets carry a legend, and level
  ranks are labelled at the right edge of the line.
* **A log axis wherever the quantity spans decades.**  Book depth by level,
  1-second volume and the estimator-agreement panels all do; forcing them onto
  a linear axis anchored at zero hides everything except the largest series.
"""

from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd

import measures as M
import vsconfig as C
from sfcore import plotting as pl

ASK_ALPHA = 0.62
GREYS = ("#111827", "#6B7280", "#9CA3AF")


def _ordinal(n: int) -> str:
    """1 -> 1st, 3 -> 3rd, 108 -> 108th, 113 -> 113th."""
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _levels_axis(ax, n):
    """x ticks for a mirrored book-shape panel: bids left, asks right."""
    ticks = list(range(-n, 0)) + list(range(1, n + 1))
    step = 1 if n <= 10 else 2
    show = [t for t in ticks if abs(t) % step == 0 or abs(t) == 1]
    ax.set_xticks(show)
    ax.set_xticklabels([str(abs(t)) for t in show])
    ax.axvline(0, color="#4B5563", lw=1.0, alpha=0.8)


# ---------------------------------------------------------------------------
# Test 1 - book shape
# ---------------------------------------------------------------------------


def shape_figure(ds: C.Dataset, tab: pd.DataFrame, n: int, path,
                 clock: str = "time", stride: int | None = None):
    """Mirrored average book shape: rank on the x-axis, displayed size on y.

    ``clock`` is not cosmetic - it decides what the figure is an average *of*,
    so it drives the title and the caption.  Passing event-clock data while the
    caption says "sampled at 1 s" would be a false statement about the
    measurement, not a wording slip.
    """
    if clock not in ("time", "event"):
        raise ValueError(f"clock must be 'time' or 'event', not {clock!r}")
    pl.apply_style()
    fig, ax = pl.new_figure(1, 1, width=7.6, height=4.6)

    b = tab[tab.side == "bid"].sort_values("level")
    a = tab[tab.side == "ask"].sort_values("level")
    xb, xa = -b.level.to_numpy(), a.level.to_numpy()

    ax.fill_between(xb, b.p25_size, b.p75_size, color=ds.colour, alpha=0.16, lw=0)
    ax.fill_between(xa, a.p25_size, a.p75_size, color=ds.colour, alpha=0.16, lw=0)
    ax.plot(xb, b.mean_size, "o-", ms=4.5, lw=1.8, color=ds.colour)
    ax.plot(xa, a.mean_size, "s--", ms=4.0, lw=1.8, color=ds.colour,
            alpha=ASK_ALPHA, markerfacecolor="white")
    ax.plot(xb, b.median_size, ":", lw=1.2, color="#4B5563")
    ax.plot(xa, a.median_size, ":", lw=1.2, color="#4B5563")

    _levels_axis(ax, n)
    ax.set_ylim(bottom=0)
    hi = ax.get_ylim()[1]
    ax.text(-n * 0.5, hi * 0.96, "BID SIDE", ha="center", va="top",
            fontsize=9, color="#374151", fontweight="semibold")
    ax.text(n * 0.5, hi * 0.96, "ASK SIDE", ha="center", va="top",
            fontsize=9, color="#374151", fontweight="semibold")

    n_states = int(tab.n_states.max())
    if clock == "time":
        clock_name = "time clock"
        how = (f"{n_states:,} book states sampled every "
               f"{C.SHAPE_SAMPLE_S:g} s of exchange time, so each state counts "
               f"for an equal slice of the clock and the average is "
               f"time-weighted")
    else:
        every = (f"every {_ordinal(stride)} book update" if stride and stride > 1
                 else "every book update")
        clock_name = "event clock"
        how = (f"{n_states:,} book states sampled {every}, so each state "
               f"counts once however long or briefly it held - the event "
               f"clock, which is a different average from the time-weighted "
               f"one rather than a second estimate of it")
    pl.finish(
        ax,
        title=f"Average book shape, levels 1-{n} - {ds.label} [{clock_name}]",
        xlabel="price-level rank away from the touch (1 = best quote)",
        ylabel=f"displayed size ({ds.unit})",
        note=(f"Solid circles / open squares: mean displayed size on the bid / "
              f"ask side. Dotted grey: median. Shaded: interquartile range "
              f"(p25-p75), computed at each level independently. {how}, over "
              f"{ds.dates[0]}..{ds.dates[-1]}. Rank, not price distance, so "
              f"the average is meaningful through time. Sizes are in "
              f"{ds.unit} and are not comparable across assets."),
    )
    pl.layout(fig)
    return pl.save(fig, path)


def shape_hourly_figure(ds: C.Dataset, hourly: pd.DataFrame, n: int, path):
    """Hourly mean displayed size, one line per level, bids and asks stacked."""
    pl.apply_style()
    fig, axes = pl.new_figure(2, 1, width=8.4, height=3.4)
    hourly = hourly.copy()
    hourly["t"] = pd.to_datetime(hourly.hour, format="ISO8601", utc=True)
    cmap = matplotlib.colormaps["viridis"]
    label_at = {1, max(n // 2, 2), n}

    for ax, side in zip(axes, ("bid", "ask")):
        sub = hourly[hourly.side == side]
        for k in range(1, n + 1):
            s = sub[sub.level == k].sort_values("t")
            if s.empty:
                continue
            col = cmap(0.08 + 0.80 * (k - 1) / max(n - 1, 1))
            ax.plot(s.t, s.mean_size, "-", lw=1.4, color=col,
                    alpha=1.0 if k in label_at else 0.75)
            if k in label_at:
                ax.annotate(f"L{k}", (s.t.iloc[-1], s.mean_size.iloc[-1]),
                            xytext=(4, 0), textcoords="offset points",
                            fontsize=8, color=col, va="center",
                            fontweight="semibold")
        # Log scale: level 1 runs several times the others on these books, and
        # on a linear axis it flattens ranks 2..n into a single band.
        ax.set_yscale("log")
        pl.finish(ax, title=f"{side.capitalize()} levels 1-{n}, hourly mean",
                  xlabel="UTC hour", ylabel=f"displayed size ({ds.unit}, log)")

    axes[1]._sf_note = pl._wrap_to_axes(
        axes[1],
        f"One line per price-level rank, colour dark (L1) to light (L{n}); "
        f"L1, L{max(n // 2, 2)} and L{n} are labelled at the right edge so "
        f"level identity never depends on reading a colour. Log size axis. A "
        f"three-day average is only meaningful if these are roughly flat.")
    fig.suptitle(f"Hourly average displayed size by level - {ds.label}",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


EVENT_COLOUR = "#6B7280"


def shape_clock_figure(ds: C.Dataset, t_tab: pd.DataFrame,
                       e_tab: pd.DataFrame, n: int, path):
    """The same book averaged two ways: over the clock, and over events."""
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.2, height=4.4)

    ax = axes[0]
    for tab, colour, style, marker, lab in (
            (t_tab, ds.colour, "-", "o", "time clock (1 s)"),
            (e_tab, EVENT_COLOUR, "--", "^", "event clock")):
        b = tab[tab.side == "bid"].sort_values("level")
        a = tab[tab.side == "ask"].sort_values("level")
        ax.plot(-b.level[:n], b.mean_size[:n], marker + style, ms=4.5, lw=1.8,
                color=colour, label=lab)
        ax.plot(a.level[:n], a.mean_size[:n], marker + style, ms=4.5, lw=1.8,
                color=colour, markerfacecolor="white")
    _levels_axis(ax, n)
    ax.set_ylim(bottom=0)
    hi = ax.get_ylim()[1]
    ax.text(-n * 0.5, hi * 0.97, "BID", ha="center", va="top", fontsize=9,
            color="#374151", fontweight="semibold")
    ax.text(n * 0.5, hi * 0.97, "ASK", ha="center", va="top", fontsize=9,
            color="#374151", fontweight="semibold")
    pl.finish(ax, title="Mean displayed size, both clocks",
              xlabel="price-level rank away from the touch",
              ylabel=f"displayed size ({ds.unit})", legend=True,
              note=(f"Filled markers bid, open markers ask. Time clock: "
                    f"{int(t_tab.n_states.max()):,} states sampled every "
                    f"{C.SHAPE_SAMPLE_S:g} s, so each counts for an equal slice "
                    f"of wall-clock time. Event clock: "
                    f"{int(e_tab.n_states.max()):,} states sampled every N-th "
                    f"book update, so each counts once however briefly it "
                    f"held."))

    ax = axes[1]
    for side, marker, face in (("bid", "o", None), ("ask", "^", "white")):
        t = t_tab[t_tab.side == side].sort_values("level")
        e = e_tab[e_tab.side == side].sort_values("level")
        r = (e.mean_size.to_numpy()[:n] / t.mean_size.to_numpy()[:n])
        ax.plot(np.arange(1, n + 1), r, marker + "-", ms=5, lw=1.7,
                color=ds.colour, markerfacecolor=face, label=side)
    ax.axhline(1.0, **pl.REFERENCE_KW)
    ax.set_xticks(range(1, n + 1))
    lo = M.ladder_ratio(t_tab, n)
    hi_ = M.ladder_ratio(e_tab, n)
    pl.finish(ax, title="Event clock ÷ time clock",
              xlabel="price-level rank away from the touch",
              ylabel="event-clock mean / time-clock mean", legend=True,
              note=(f"Above 1 means the event clock sees more size at that "
                    f"level than the time clock does - states with a fat level "
                    f"there attract disproportionately many book updates. The "
                    f"level-{n} / level-1 ratio, which is the headline shape "
                    f"number, is {lo:.2f} on the time clock and {hi_:.2f} on "
                    f"the event clock ({hi_ / lo - 1:+.0%})."))

    fig.suptitle(f"Book shape: time clock vs event clock - {ds.label}", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def shape_clock_compare_figure(t_tabs: dict, e_tabs: dict, n: int, path):
    """All four markets: how much the choice of clock moves the shape."""
    pl.apply_style()
    keys = [k for k in C.BY_KEY if k in t_tabs and k in e_tabs]
    fig, axes = pl.new_figure(1, 2, width=5.4, height=4.4)

    ax = axes[0]
    for key in keys:
        ds = C.BY_KEY[key]
        t = t_tabs[key][t_tabs[key].level <= n].groupby("level").mean_size.mean()
        e = e_tabs[key][e_tabs[key].level <= n].groupby("level").mean_size.mean()
        ax.plot(t.index, (e / t).to_numpy(), "o-", ms=4.5, lw=1.8,
                color=ds.colour, label=ds.label)
    ax.axhline(1.0, **pl.REFERENCE_KW)
    ax.set_xticks(range(1, n + 1))
    pl.finish(ax, title="Event clock ÷ time clock, by level",
              xlabel="price-level rank away from the touch",
              ylabel="event-clock mean / time-clock mean", legend=True,
              note="Both sides pooled. A flat line at 1 would mean the choice "
                   "of clock does not matter. It does, and not in the same "
                   "direction on every feed: on Kraken an event is a book "
                   "update, on Coinbase most events are trades.")

    ax = axes[1]
    x = np.arange(len(keys))
    w = 0.38
    moves = [abs(M.ladder_ratio(e_tabs[k], n) / M.ladder_ratio(t_tabs[k], n) - 1)
             for k in keys]
    for i, (lab, tabs, colour) in enumerate(
            (("time clock", t_tabs, None), ("event clock", e_tabs, EVENT_COLOUR))):
        vals = [M.ladder_ratio(tabs[k], n) for k in keys]
        cols = [C.BY_KEY[k].colour for k in keys] if colour is None else colour
        ax.bar(x + (i - 0.5) * w, vals, width=w * 0.9, color=cols,
               label=lab, alpha=1.0 if colour is None else 0.9)
        for xi, v in zip(x + (i - 0.5) * w, vals):
            ax.annotate(f"{v:.2f}", (xi, v), xytext=(0, 3),
                        textcoords="offset points", ha="center", fontsize=7.5,
                        color="#374151")
    ax.axhline(1.0, **pl.REFERENCE_KW)
    ax.set_yscale("log")
    ax.set_xticks(x)
    ax.set_xticklabels([C.BY_KEY[k].label.replace(" (", "\n(") for k in keys],
                       fontsize=8)
    pl.finish(ax, title=f"Headline shape ratio: level {n} / level 1",
              xlabel="", ylabel=f"mean size at level {n} / at level 1 (log)",
              legend=True,
              note=(f"Coloured bars are the time clock, grey the event clock. "
                    f"Dashed line at 1 separates a book that thins away from "
                    f"the touch from one that thickens. The clock does not "
                    f"flip that verdict on any of the four, but it moves the "
                    f"magnitude by up to {max(moves):.0%}."))

    fig.suptitle(f"Does the sampling clock change the book shape? Levels 1-{n}",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def shape_compare_figure(tabs: dict, n: int, path):
    """Four datasets: native units as small multiples, plus a shared-scale view."""
    pl.apply_style()
    keys = [k for k in C.BY_KEY if k in tabs]
    fig = matplotlib.pyplot.figure(figsize=(3.6 * len(keys), 7.6))
    gs = fig.add_gridspec(2, len(keys), height_ratios=[1.0, 1.15])

    for i, key in enumerate(keys):
        ds, tab = C.BY_KEY[key], tabs[key]
        ax = fig.add_subplot(gs[0, i])
        b = tab[tab.side == "bid"].sort_values("level")
        a = tab[tab.side == "ask"].sort_values("level")
        ax.plot(-b.level, b.mean_size, "o-", ms=3.4, lw=1.5, color=ds.colour)
        ax.plot(a.level, a.mean_size, "s--", ms=3.0, lw=1.5, color=ds.colour,
                alpha=ASK_ALPHA, markerfacecolor="white")
        _levels_axis(ax, n)
        ax.set_ylim(bottom=0)
        pl.finish(ax, title=ds.label, xlabel="price-level rank",
                  ylabel=f"mean size ({ds.unit})")

    ax = fig.add_subplot(gs[1, :])
    for key in keys:
        ds, tab = C.BY_KEY[key], tabs[key]
        b = tab[tab.side == "bid"].sort_values("level")
        a = tab[tab.side == "ask"].sort_values("level")
        ax.plot(-b.level, b.size_over_mean_level1, "o-", ms=4.5, lw=1.8,
                color=ds.colour, label=ds.label)
        ax.plot(a.level, a.size_over_mean_level1, "s--", ms=4.0, lw=1.8,
                color=ds.colour, alpha=ASK_ALPHA, markerfacecolor="white")
    _levels_axis(ax, n)
    ax.axhline(1.0, **pl.REFERENCE_KW)
    # Log: the four ratios span 0.3x to 12x, which a linear axis would crush.
    ax.set_yscale("log")
    pl.finish(ax, title="Shape only - each book scaled by its own level-1 size",
              xlabel="price-level rank away from the touch (1 = best quote)",
              ylabel="size / mean level-1 size (log)", legend=True,
              note="This is the only panel on which the four books may be "
                   "compared directly: dividing by each book's own level-1 size "
                   "removes the units, so a BTC ladder and a SOL ladder become "
                   "comparable shapes. Dashed line is the level-1 reference; "
                   "above it means the level carries more than the touch. "
                   "Circles bid, open squares ask. Time clock throughout - see "
                   "compare_book_shape_clocks.png for what the event clock "
                   "does to these shapes.")

    fig.suptitle(f"Average book shape across the four datasets, levels 1-{n}",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.95))
    return pl.save(fig, path)


# ---------------------------------------------------------------------------
# Test 2 - volatility
# ---------------------------------------------------------------------------

EST = (("sigma_price_change", r"2A  $\sigma_{\Delta P}(\tau)$", "o-"),
       ("sigma_return_second_moment", r"2B  $\sigma_{R^2}(\tau)$", "s--"),
       ("sigma_return_demeaned", r"2C  $\sigma_{demeaned}(\tau)$", "^:"))
EST_COLS = [e[0] for e in EST]


def _spread_pct(tab: pd.DataFrame) -> np.ndarray:
    """Widest relative difference between the three estimators, at each tau.

    Read from the column ``measures`` stored, not recomputed, so the figure and
    ``volatility_by_tau.csv`` cannot drift apart.
    """
    if "estimator_spread_pct" in tab:
        return tab["estimator_spread_pct"].to_numpy()
    v = tab[EST_COLS].to_numpy()
    return 100.0 * (v.max(1) - v.min(1)) / v.mean(1)


def _shade_short(ax, tab, gap_s):
    """Mark horizons below the feed's own median message gap, inside the axes."""
    if not gap_s or not np.isfinite(gap_s):
        return
    lo = float(tab.tau_seconds.min())
    if gap_s <= lo:
        return
    ax.set_xlim(lo * 0.75, float(tab.tau_seconds.max()) * 1.35)
    ax.axvspan(lo * 0.75, min(gap_s, float(tab.tau_seconds.max())),
               color="#9CA3AF", alpha=0.16, lw=0, zorder=0)


def volatility_figure(ds: C.Dataset, tab: pd.DataFrame, path, obs_gap_s=None):
    pl.apply_style()
    fig, axes = pl.new_figure(2, 2, width=4.5, height=3.6)
    axes = axes.ravel()

    for ax, (col, name, style) in zip(axes[:3], EST):
        ax.plot(tab.tau_seconds, tab[col], style, ms=5, lw=1.8, color=ds.colour)
        ax.set_xscale("log")
        _shade_short(ax, tab, obs_gap_s)
        pl.finish(ax, title=name, xlabel=r"$\tau$ (seconds, log)",
                  ylabel=r"volatility per $\sqrt{s}$")

    ax = axes[3]
    ax.plot(tab.tau_seconds, _spread_pct(tab), "o-", ms=5, lw=1.8,
            color=ds.colour)
    ax.set_xscale("log")
    _shade_short(ax, tab, obs_gap_s)
    ax.set_ylim(bottom=0)
    pl.finish(ax, title="Do the three agree?",
              xlabel=r"$\tau$ (seconds, log)",
              ylabel="widest gap between the three, %",
              note="The three curves above are plotted separately because "
                   "overlaying them shows one line: this panel is that "
                   "agreement made visible. 2B and 2C differ only by the "
                   "squared mean return, which is negligible here; 2A differs "
                   "from both only by simple-vs-log returns at a price level "
                   "that barely moves over three days.")

    lo = float(tab.sigma_return_demeaned.iloc[0])
    hi = float(tab.sigma_return_demeaned.iloc[-1])
    fig.suptitle(f"Mid-price volatility vs horizon - {ds.label}", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    fig.text(0.01, 0.955,
             f"Flat means diffusive: one volatility number serves every "
             f"horizon. Here σ goes {lo:.3g} → {hi:.3g} per √s "
             f"from τ = {tab.tau_seconds.iloc[0]:g}s to "
             f"{tab.tau_seconds.iloc[-1]:g}s, a factor of {hi / lo:.2f}."
             + (f" Shaded: horizons below this feed's median message gap "
                f"({obs_gap_s:.3g} s), where the grid resolves the sampling "
                f"rate as much as the price."
                if obs_gap_s and obs_gap_s > float(tab.tau_seconds.min())
                else f" This feed's median message gap is {obs_gap_s:.3g} s, "
                     f"below every horizon shown, so no point on these curves "
                     f"is limited by the sampling rate."
                if obs_gap_s else ""),
             fontsize=8, color="#4B5563", va="top", ha="left")
    pl.layout(fig, rect=(0, 0, 1, 0.93))
    return pl.save(fig, path)


def sigma_tau_figure(ds: C.Dataset, tab: pd.DataFrame, path, obs_gap_s=None):
    """Headline: the 2A volatility against horizon, one panel, one line."""
    pl.apply_style()
    fig, ax = pl.new_figure(1, 1, width=7.6, height=4.6)
    col = M.HEADLINE_SIGMA
    y = tab[col].to_numpy()
    x = tab.tau_seconds.to_numpy()

    ax.plot(x, y, "o-", ms=6, lw=2.0, color=ds.colour)
    ax.set_xscale("log")
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{t:g}" for t in x])
    ax.minorticks_off()
    _shade_short(ax, tab, obs_gap_s)
    for i in (0, len(x) - 1):
        ax.annotate(f"{y[i]:.3g}", (x[i], y[i]), xytext=(0, 9),
                    textcoords="offset points", ha="center", fontsize=8.5,
                    color=ds.colour, fontweight="semibold")
    ax.axhline(y[-1], **pl.REFERENCE_KW)

    pl.finish(ax, title=f"Mid-price volatility vs horizon - {ds.label}",
              xlabel=r"$\tau$ (seconds, log scale)",
              ylabel=r"$\sigma_{\Delta P}(\tau)$, return per $\sqrt{s}$",
              note=(f"Estimator 2A, the price-change second moment: "
                    f"sqrt( E[(m(t+tau) - m(t))^2] / (tau * mean(m)^2) ). All "
                    f"three estimators were measured and agree to within "
                    f"{tab['estimator_spread_pct'].max():.2g}% at every "
                    f"horizon here, so one line carries all of them; 2B and 2C "
                    f"remain in volatility_by_tau.csv and in "
                    f"volatility_tau_{ds.key}.png. A flat line would mean a "
                    f"pure random walk, one volatility for every horizon. This "
                    f"one goes {y[0]:.3g} to {y[-1]:.3g}, a factor of "
                    f"{y[-1] / y[0]:.2f}. Dashed line marks the longest "
                    f"horizon. Nothing is annualised."
                    + (f" Shaded: horizons below this feed's median message "
                       f"gap ({obs_gap_s:.3g} s)."
                       if obs_gap_s and obs_gap_s > float(x.min()) else "")))
    pl.layout(fig)
    return pl.save(fig, path)


def sigma_hourly_figure(ds: C.Dataset, hourly: pd.DataFrame,
                        daily: pd.DataFrame, full: pd.DataFrame, path):
    """Headline: the 2A volatility at tau = 1 s, hour by hour."""
    pl.apply_style()
    fig, ax = pl.new_figure(1, 1, width=8.6, height=4.6)
    col = M.HEADLINE_SIGMA
    t = pd.to_datetime(hourly.hour, format="ISO8601", utc=True)
    y = hourly[col].to_numpy()

    ax.plot(t, y, "o-", ms=3.6, lw=1.7, color=ds.colour, label="hourly")

    # Daily means drawn as flat segments across their own day, so the reader
    # can see how much of the hourly swing survives aggregation.
    for r in daily.itertuples():
        d0 = pd.Timestamp(r.date, tz="UTC")
        ax.plot([d0, d0 + pd.Timedelta(days=1)],
                [getattr(r, col)] * 2, "-", lw=3.0, color="#374151",
                alpha=0.75, solid_capstyle="butt",
                label="daily" if r.Index == daily.index[0] else None)

    row = full[full.tau_seconds == C.PRIMARY_TAU_S]
    if len(row):
        v = float(row[col].iloc[0])
        ax.axhline(v, **pl.REFERENCE_KW)
        ax.annotate(f"three-day = {v:.3g}", (t.iloc[-1], v), xytext=(-4, 7),
                    textcoords="offset points", fontsize=8.5, color="#4B5563",
                    ha="right")
    ax.set_ylim(bottom=0)
    pl.finish(ax,
              title=(r"Volatility over time at $\tau$ = "
                     f"{C.PRIMARY_TAU_S:g} s - {ds.label}"),
              xlabel="UTC hour", ylabel=r"$\sigma_{\Delta P}$, return per $\sqrt{s}$",
              legend=True,
              note=(f"Estimator 2A, recomputed inside each window rather than "
                    f"scaled from the three-day figure. Hourly values run "
                    f"{y.min():.3g} to {y.max():.3g}, a factor of "
                    f"{y.max() / y.min():.1f}; the daily bars span "
                    f"{daily[col].min():.3g} to {daily[col].max():.3g}, a "
                    f"factor of {daily[col].max() / daily[col].min():.2f}. The "
                    f"gap between those two numbers is how much of the "
                    f"variation a daily average hides."))
    pl.layout(fig)
    return pl.save(fig, path)


def volatility_hourly_figure(ds: C.Dataset, hourly: pd.DataFrame,
                             full: pd.DataFrame, path):
    pl.apply_style()
    fig, ax = pl.new_figure(1, 1, width=8.4, height=4.2)
    t = pd.to_datetime(hourly.hour, format="ISO8601", utc=True)
    # Decreasing weight so three near-identical curves read as three curves.
    for (col, name, _), gc, lw in zip(EST, GREYS, (3.4, 1.9, 1.0)):
        ax.plot(t, hourly[col], "-", lw=lw, color=gc, label=name, alpha=0.95)
    row = full[full.tau_seconds == C.PRIMARY_TAU_S]
    if len(row):
        v = float(row.sigma_return_demeaned.iloc[0])
        ax.axhline(v, **pl.REFERENCE_KW)
        ax.annotate(f"full-sample = {v:.3g}", (t.iloc[0], v), xytext=(4, 5),
                    textcoords="offset points", fontsize=8, color="#4B5563")
    ax.set_ylim(bottom=0)
    d = hourly.sigma_return_demeaned
    pl.finish(ax, title=f"Hourly volatility at $\\tau$ = {C.PRIMARY_TAU_S:g} s - {ds.label}",
              xlabel="UTC hour", ylabel=r"volatility per $\sqrt{s}$", legend=True,
              note=(f"The three estimators are drawn at decreasing line weight; "
                    f"they coincide to well under a percent, so the thick line "
                    f"is all three. Dashed: the full-sample estimate the "
                    f"three-day table reports. Hourly values run "
                    f"{d.min():.3g} to {d.max():.3g}, a factor of "
                    f"{d.max() / d.min():.1f} — the wider that is, the "
                    f"less the single number means."))
    pl.layout(fig)
    return pl.save(fig, path)


def volatility_compare_figure(tabs: dict, path, gaps: dict):
    """Levels, shape and estimator agreement, all four datasets on one page."""
    pl.apply_style()
    keys = [k for k in C.BY_KEY if k in tabs]
    fig, axes = pl.new_figure(1, 3, width=4.6, height=4.3)

    ax = axes[0]
    for key in keys:
        ds, tab = C.BY_KEY[key], tabs[key]
        ax.plot(tab.tau_seconds, tab.sigma_return_demeaned, "o-", ms=4, lw=1.7,
                color=ds.colour, label=ds.label)
    ax.set_xscale("log")
    ax.set_yscale("log")
    pl.finish(ax, title="Level: $\\sigma(\\tau)$, same units",
              xlabel=r"$\tau$ (seconds, log)",
              ylabel=r"volatility per $\sqrt{s}$ (log)", legend=True,
              note="Estimator 2C. All four share these units, so they may be "
                   "overlaid; the log axis holds a 5x range between the "
                   "quietest and busiest market. The two exchanges were "
                   "sampled three weeks apart, so a level difference mixes "
                   "venue and period.")

    ax = axes[1]
    for key in keys:
        ds, tab = C.BY_KEY[key], tabs[key]
        ax.plot(tab.tau_seconds, tab.sigma_over_sigma_longest_tau, "o-", ms=4,
                lw=1.7, color=ds.colour, label=ds.label)
    ax.axhline(1.0, **pl.REFERENCE_KW)
    ax.set_xscale("log")
    pl.finish(ax, title="Shape: $\\sigma(\\tau)$ / $\\sigma(30\\,s)$",
              xlabel=r"$\tau$ (seconds, log)",
              ylabel=r"$\sigma(\tau)\,/\,\sigma(30\,s)$",
              note="Each market divided by its own longest-horizon value, so "
                   "only the horizon dependence is left. A flat line at 1 is a "
                   "pure random walk. All four rise toward the long horizon, "
                   "which is mild trending, not the falling curve that "
                   "bid-ask bounce would produce on a coarse tick.")

    ax = axes[2]
    for key in keys:
        ds, tab = C.BY_KEY[key], tabs[key]
        ax.plot(tab.tau_seconds, _spread_pct(tab), "o-", ms=4, lw=1.7,
                color=ds.colour, label=ds.label)
    ax.set_xscale("log")
    ax.set_ylim(bottom=0)
    pl.finish(ax, title="Robustness: spread between the three estimators",
              xlabel=r"$\tau$ (seconds, log)",
              ylabel="widest gap between 2A, 2B, 2C (%)",
              note="Zero would mean the three definitions are the same "
                   "measurement. They are within a percent everywhere, so the "
                   "choice of estimator is not what drives any difference "
                   "between these markets.")

    fig.suptitle("Mid-price volatility across the four datasets", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.93))
    return pl.save(fig, path)


# ---------------------------------------------------------------------------
# Test 3 - trade volume
# ---------------------------------------------------------------------------


def volume_distribution_figure(ds: C.Dataset, vol: np.ndarray,
                               summary: pd.DataFrame, path):
    """Histogram plus survival curve: heavy tails without deleting outliers."""
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=4.9, height=4.3)
    s = summary.iloc[0]
    pos = vol[vol > 0]
    zero_share = float((vol == 0).mean())

    ax = axes[0]
    if pos.size:
        edges = np.logspace(np.log10(pos.min()), np.log10(pos.max()), 61)
        ax.hist(pos, bins=edges, color=ds.colour, alpha=0.85, lw=0)
        ax.set_xscale("log")
        ax.set_yscale("log")
        marks = [(s["median"], "median"), (s["mean"], "mean"),
                 (s["p99"], "p99"), (s["max"], "max")]
        top = ax.get_ylim()[1]
        for i, (v, lab) in enumerate(marks):
            if v <= 0:
                continue
            ax.axvline(v, color="#111827", ls="--", lw=1.0, alpha=0.75)
            ax.annotate(f"{lab}\n{v:,.3g}", (v, top * (0.55 ** (1 + i % 2))),
                        xytext=(3, 0), textcoords="offset points", fontsize=7,
                        color="#111827", va="top", ha="left")
    pl.finish(ax, title="1-second volume, seconds that traded",
              xlabel=f"volume per second ({ds.unit}/s, log)",
              ylabel="valid seconds (log)",
              note=(f"Both axes log, and the x range is the full observed "
                    f"range — nothing is truncated and no outlier is "
                    f"dropped. The {zero_share:.1%} of valid seconds with no "
                    f"trade at all cannot be drawn on a log axis and are "
                    f"stated here instead; they are included in every "
                    f"statistic, which is why the median can sit below the "
                    f"smallest bar."
                    + (f" Median is 0, so its marker is off this axis."
                       if s["median"] <= 0 else "")))

    ax = axes[1]
    v = np.sort(pos)
    if v.size:
        surv = (1.0 - np.arange(v.size) / v.size) * (1.0 - zero_share)
        ax.plot(v, surv, "-", lw=1.9, color=ds.colour)
    ax.set_xscale("log")
    ax.set_yscale("log")
    for q, lab in ((s["p95"], "p95"), (s["p99"], "p99")):
        if q > 0:
            ax.axvline(q, color="#9CA3AF", ls=":", lw=1.0)
            ax.annotate(lab, (q, ax.get_ylim()[0] * 2), fontsize=7,
                        color="#6B7280", xytext=(2, 0),
                        textcoords="offset points")
    pl.finish(ax, title="Survival, P(volume per second > x)",
              xlabel=f"x ({ds.unit}/s, log)", ylabel="P(V > x), log",
              note=(f"Both axes log, so a power-law tail is a straight line "
                    f"and a thinner one bends down. Coefficient of variation "
                    f"{s['coefficient_of_variation']:.1f}; p99 is "
                    f"{s['p99'] / s['mean']:.0f}x the mean and the largest "
                    f"second is {s['max'] / s['mean']:,.0f}x the mean."))

    fig.suptitle(f"Trade volume per second - {ds.label}", x=0.01, ha="left",
                 fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def volume_hourly_figure(ds: C.Dataset, hourly: pd.DataFrame,
                         summary: pd.DataFrame, path):
    pl.apply_style()
    fig, ax = pl.new_figure(1, 1, width=8.4, height=4.2)
    t = pd.to_datetime(hourly.hour, format="ISO8601", utc=True)
    ax.plot(t, hourly.mean_volume_per_s, "o-", ms=3.4, lw=1.6, color=ds.colour,
            label="hourly mean")
    ax.plot(t, hourly.median_volume_per_s, "-", lw=1.2, color="#4B5563",
            label="hourly median")
    m = float(summary["mean"].iloc[0])
    ax.axhline(m, **pl.REFERENCE_KW)
    ax.annotate(f"3-day mean {m:,.4g}", (t.iloc[0], m), xytext=(4, 5),
                textcoords="offset points", fontsize=8, color="#4B5563")
    ax.set_ylim(bottom=0)
    h = hourly.mean_volume_per_s
    pl.finish(ax, title=f"Hourly mean trade volume - {ds.label}",
              xlabel="UTC hour", ylabel=f"volume per second ({ds.unit}/s)",
              legend=True,
              note=(f"Hourly mean runs {h.min():,.4g} to {h.max():,.4g} "
                    f"{ds.unit}/s, a factor of {h.max() / max(h.min(), 1e-12):.1f}. "
                    f"The gap between the mean and the median line is the "
                    f"skewness: the mean sits well above the typical second "
                    f"whenever a few seconds carry most of the volume."))
    pl.layout(fig)
    return pl.save(fig, path)


def volume_compare_figure(hourlies: dict, summaries: dict, path):
    """BTC/s and SOL/s kept on separate axes - they are different units."""
    pl.apply_style()
    fig, axes = pl.new_figure(2, 2, width=4.8, height=3.6)

    for row, unit in enumerate(("BTC", "SOL")):
        keys = [k for k in C.BY_KEY if k in hourlies and C.BY_KEY[k].unit == unit]
        ax = axes[row, 0]
        for key in keys:
            ds = C.BY_KEY[key]
            h = hourlies[key].copy()
            h["t"] = pd.to_datetime(h.hour, format="ISO8601", utc=True)
            hrs = (h.t - h.t.iloc[0]).dt.total_seconds() / 3600.0
            ax.plot(hrs, h.mean_volume_per_s, "-", lw=1.7, color=ds.colour,
                    label=f"{ds.exchange}  {ds.dates[0]}..{ds.dates[-1][-2:]}")
        ax.set_ylim(bottom=0)
        pl.finish(ax, title=f"{unit}: hourly mean volume rate",
                  xlabel="hours from the start of each sample",
                  ylabel=f"{unit}/s", legend=True,
                  note=("The two exchanges were sampled in different weeks, so "
                        "the x-axis is hours into each sample rather than a "
                        "shared wall clock. Levels are comparable; the "
                        "alignment of individual peaks is not."))

        ax = axes[row, 1]
        stats = ["median", "mean", "p95", "p99", "max"]
        x = np.arange(len(stats))
        w = 0.8 / max(len(keys), 1)
        zeros = []
        for i, key in enumerate(keys):
            ds = C.BY_KEY[key]
            s = summaries[key].iloc[0]
            vals = [float(s[k]) for k in stats]
            ax.bar(x + i * w - 0.4 + w / 2, vals, width=w * 0.88,
                   color=ds.colour, label=ds.exchange)
            for j, v in enumerate(vals):
                if v <= 0:
                    zeros.append(f"{ds.exchange} {stats[j]} = 0")
        ax.set_yscale("log")
        ax.set_xticks(x)
        ax.set_xticklabels(stats)
        pl.finish(ax, title=f"{unit}: distribution summary",
                  xlabel="statistic of 1-second volume",
                  ylabel=f"{unit}/s (log)", legend=True,
                  note=("Log axis: median to maximum spans several decades on "
                        "every one of these markets."
                        + (f" No bar where the statistic is zero ({', '.join(zeros)})."
                           if zeros else "")))

    fig.suptitle("Trade volume across the four datasets", x=0.01, ha="left",
                 fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)
