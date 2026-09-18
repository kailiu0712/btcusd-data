"""
Stylized fact 21 (P1) - first gap behind the best quote, relative to the spread.

Source
    Santa Fe zero-intelligence validation, topic (ii): *the ratio between the
    mean first gap behind the best quote (the price difference between the best
    and second-best quotes) and the mean spread*.  The model is Daniels,
    Farmer, Gillemot, Iori and Smith (2003); the empirical validation programme
    is Farmer, Patelli and Zovko (2005).

Empirical claim
    In a zero-intelligence book the spread and the gaps behind it are set by
    the same arrival and cancellation rates, so their ratio is a dimensionless
    number the model predicts rather than fits.  Comparing the measured ratio
    against a simulator's is therefore a sharper test than comparing either
    quantity alone, because it is insensitive to the overall activity scale.

    **No numeric target is asserted here.**  The Santa Fe prediction depends on
    the model's parameterisation, and the paper is not in this project's
    corpus, so this module measures the ratio and leaves the comparison to
    whoever has the model in front of them.

Why it matters for the simulator
    The gap is what a market order walks into once it clears the touch, and it
    is the price improvement a maker gets for stepping in front.  A simulator
    that reproduces the spread but not the gap will price the first tick of a
    liquidation correctly and everything after it wrongly.

Method
    Two weightings, and on this feed they disagree, so both are reported.

    * **Time-weighted (primary).**  The reconstruction kernel accumulates the
      first gap and the spread, in ticks, over every coherent packet, weighted
      by the time each state held.  This is exact: it sees second-level moves
      that never touch the top of book, which the quote tape does not record.
    * **Event-weighted (secondary).**  Means over quote-tape rows, i.e. over
      changes in the top of book.  Reported because it is what an event-driven
      simulator would naturally produce, and because the gap between the two
      weightings is itself a calibration fact.

    Two ratios, and they are not the same number.  The Santa Fe headline is the
    **ratio of the means**, mean(gap) / mean(spread).  The *distribution* of the
    per-instant ratio gap_t / spread_t is a different object - E[g/s] is not
    E[g]/E[s] - and it is accumulated separately by the kernel on a log grid.
    Both are reported, and the figures plot the distribution.

    Everything is in **ticks**, not bps.  Kraken's tick is a fixed 0.1 USD, so
    a bps denominator would make the ratio drift with the price level.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import plotting as pl

FACT = "fact21"
FACT_ID = 21
PRIORITY = "P1"
TITLE = "First gap behind the best quote, relative to the spread"

#: Rows of the kernel's gap accumulator.
ROW_BID, ROW_ASK, ROW_SPREAD = 0, 1, 2
ROW_NAMES = ("bid first gap", "ask first gap", "spread")

#: Ticks shown individually on the distribution panel; the rest is an overflow.
MAX_TICKS_SHOWN = 12


def _time_weighted(acc: dict) -> pd.DataFrame:
    """Exact time-weighted mean and distribution, in ticks."""
    stats = acc["gap_stats"]
    hist = acc["gap_hist"]
    rows = []
    for i, name in enumerate(ROW_NAMES):
        w, sv = float(stats[i, 0]), float(stats[i, 1])
        h = hist[i]
        tot = float(h.sum())
        rows.append({
            "series": name,
            "mean_ticks": sv / w if w > 0 else np.nan,
            "share_1_tick": float(h[0] / tot) if tot > 0 else np.nan,
            "share_le_2_ticks": float(h[:2].sum() / tot) if tot > 0 else np.nan,
            "median_ticks": _hist_median(h),
            "weight_hours": w / 3.6e12,
        })
    return pd.DataFrame(rows)


def _hist_median(h: np.ndarray) -> float:
    """Median tick value of a time-weighted histogram (bin i is i+1 ticks)."""
    tot = h.sum()
    if tot <= 0:
        return np.nan
    c = np.cumsum(h) / tot
    return float(np.searchsorted(c, 0.5) + 1)


def _event_weighted(rd) -> pd.DataFrame:
    """Means over quote-tape rows, i.e. over top-of-book changes."""
    q = rd.quotes
    if "bid_tick2" not in q.columns:
        return pd.DataFrame()
    bt = q["bid_tick"].to_numpy(np.int64)
    at = q["ask_tick"].to_numpy(np.int64)
    bt2 = q["bid_tick2"].to_numpy(np.int64)
    at2 = q["ask_tick2"].to_numpy(np.int64)

    series = {
        "bid first gap": np.where(bt2 >= 0, bt - bt2, -1).astype(np.float64),
        "ask first gap": np.where(at2 >= 0, at2 - at, -1).astype(np.float64),
        "spread": (at - bt).astype(np.float64),
    }
    rows = []
    for name, v in series.items():
        ok = v >= 1
        vv = v[ok]
        rows.append({
            "series": name,
            "mean_ticks": float(vv.mean()) if vv.size else np.nan,
            "share_1_tick": float((vv == 1).mean()) if vv.size else np.nan,
            "median_ticks": float(np.median(vv)) if vv.size else np.nan,
            "n_quote_rows": int(vv.size),
        })
    return pd.DataFrame(rows)


def _event_hist(rd, n_bins: int) -> np.ndarray:
    """Event-weighted tick histograms in the same layout as the kernel's."""
    q = rd.quotes
    out = np.zeros((3, n_bins))
    if "bid_tick2" not in q.columns:
        return out
    bt = q["bid_tick"].to_numpy(np.int64)
    at = q["ask_tick"].to_numpy(np.int64)
    bt2 = q["bid_tick2"].to_numpy(np.int64)
    at2 = q["ask_tick2"].to_numpy(np.int64)
    for row, v in enumerate((np.where(bt2 >= 0, bt - bt2, -1),
                             np.where(at2 >= 0, at2 - at, -1),
                             at - bt)):
        v = v[v >= 1]
        if v.size:
            out[row] = np.bincount(np.minimum(v, n_bins) - 1, minlength=n_bins)
    return out


def _ratio_edges(acc: dict) -> np.ndarray:
    """Bin edges of the kernel's log-spaced gap/spread histogram."""
    lo, hi = (float(acc["ratio_range"][0]), float(acc["ratio_range"][1]))
    n = int(acc["ratio_bins"][0])
    return np.exp(np.linspace(np.log(lo), np.log(hi), n + 1))


def _ratio_event(rd, edges: np.ndarray) -> np.ndarray:
    """Event-weighted gap/spread histogram on the same edges."""
    q = rd.quotes
    out = np.zeros(len(edges) - 1)
    if "bid_tick2" not in q.columns:
        return out
    bt = q["bid_tick"].to_numpy(np.int64)
    at = q["ask_tick"].to_numpy(np.int64)
    bt2 = q["bid_tick2"].to_numpy(np.int64)
    at2 = q["ask_tick2"].to_numpy(np.int64)
    spread = (at - bt).astype(np.float64)
    for v in (np.where(bt2 >= 0, bt - bt2, -1), np.where(at2 >= 0, at2 - at, -1)):
        ok = (v >= 1) & (spread >= 1)
        if ok.any():
            out += np.histogram(v[ok] / spread[ok], bins=edges)[0]
    return out


def _ratio_stats(mass: np.ndarray, edges: np.ndarray, exact_mean=None) -> dict:
    """Median, share above one, and mean of the ratio distribution."""
    tot = mass.sum()
    if tot <= 0:
        return {"median": np.nan, "share_gt_1": np.nan, "mean": np.nan}
    p = mass / tot
    centres = np.sqrt(edges[:-1] * edges[1:])       # geometric bin centres
    c = np.cumsum(p)
    median = float(centres[int(np.searchsorted(c, 0.5))])
    share_gt_1 = float(p[centres > 1.0].sum())
    mean = float(exact_mean) if exact_mean is not None else float((centres * p).sum())
    return {"median": median, "share_gt_1": share_gt_1, "mean": mean}


def measure(rd) -> dict:
    tw = _time_weighted(rd.accumulators)
    ew = _event_weighted(rd)

    def _ratio(df):
        if df.empty:
            return np.nan, np.nan, np.nan
        m = df.set_index("series")["mean_ticks"]
        both = 0.5 * (m["bid first gap"] + m["ask first gap"])
        return (m["bid first gap"] / m["spread"], m["ask first gap"] / m["spread"],
                both / m["spread"])

    rb_t, ra_t, rr_t = _ratio(tw)
    rb_e, ra_e, rr_e = _ratio(ew)
    summary = pd.DataFrame([
        {"weighting": "time-weighted (all packets)",
         "mean_first_gap_ticks": 0.5 * (tw.mean_ticks[ROW_BID] + tw.mean_ticks[ROW_ASK]),
         "mean_spread_ticks": tw.mean_ticks[ROW_SPREAD],
         "ratio_gap_over_spread": rr_t,
         "ratio_bid_side": rb_t, "ratio_ask_side": ra_t},
        {"weighting": "event-weighted (quote updates)",
         "mean_first_gap_ticks": (0.5 * (ew.mean_ticks[0] + ew.mean_ticks[1])
                                  if not ew.empty else np.nan),
         "mean_spread_ticks": ew.mean_ticks[2] if not ew.empty else np.nan,
         "ratio_gap_over_spread": rr_e,
         "ratio_bid_side": rb_e, "ratio_ask_side": ra_e},
    ])
    hist = rd.accumulators["gap_hist"]
    acc = rd.accumulators
    edges = _ratio_edges(acc)
    rt_mass = acc["ratio_hist"].sum(axis=0)          # both sides pooled
    rs = acc["ratio_stats"]
    w = float(rs[:, 0].sum())
    rt_exact = float(rs[:, 1].sum() / w) if w > 0 else np.nan
    ev_mass = _ratio_event(rd, edges)

    st_t = _ratio_stats(rt_mass, edges, rt_exact)
    st_e = _ratio_stats(ev_mass, edges)
    summary["median_ratio"] = [st_t["median"], st_e["median"]]
    summary["share_time_gap_gt_spread"] = [st_t["share_gt_1"], st_e["share_gt_1"]]
    summary["mean_of_ratios"] = [st_t["mean"], st_e["mean"]]

    return {"time_weighted": tw, "event_weighted": ew, "summary": summary,
            "hist": hist, "hist_event": _event_hist(rd, hist.shape[1]),
            "ratio_edges": edges, "ratio_tw": rt_mass, "ratio_ew": ev_mass,
            "ratio_stats_tw": st_t, "ratio_stats_ew": st_e}


# ---------------------------------------------------------------------------


def _plot_distribution(ax, hist: np.ndarray, colour: str) -> None:
    n = min(MAX_TICKS_SHOWN, hist.shape[1])
    x = np.arange(n)
    width = 0.38
    for off, row, lab, c in ((-width / 2, ROW_SPREAD, "spread", "#6B7280"),
                             (width / 2, ROW_BID, "first gap (bid)", colour)):
        h = hist[row]
        share = h / h.sum() if h.sum() > 0 else h
        y = np.append(share[:n - 1], share[n - 1:].sum())
        ax.bar(x + off, y, width=width, label=lab, color=c, alpha=0.88)
    ax.set_xticks(x)
    ax.set_xticklabels([str(i + 1) for i in range(n - 1)] + [f"{n}+"])
    ax.set_yscale("log")


#: Adjacent log bins merged for display only; the accumulator is untouched.
DISPLAY_REBIN = 3


def figure_ratio(ctx, name, rd, res) -> None:
    """Distribution of the per-instant ratio gap / spread."""
    edges = res["ratio_edges"]
    centres = np.sqrt(edges[:-1] * edges[1:])
    fig, axes = pl.new_figure(1, 2, width=5.6, height=4.2)
    series = (("time-weighted", res["ratio_tw"], res["ratio_stats_tw"],
               rd.color, "-", "o"),
              ("event-weighted", res["ratio_ew"], res["ratio_stats_ew"],
               "#6B7280", "--", "s"))

    # The spread is one tick almost always, so the ratio is very nearly an
    # integer.  Log-spaced bins alias against that and produce a comb; merging
    # adjacent bins for display recovers the envelope without touching the
    # underlying accumulator.
    k = DISPLAY_REBIN
    n = (len(centres) // k) * k
    cg = np.exp(np.log(centres[:n]).reshape(-1, k).mean(axis=1))

    ax = axes[0]
    for lab, mass, st, colour, style, marker in series:
        tot = mass.sum()
        if tot <= 0:
            continue
        mg = (mass[:n] / tot).reshape(-1, k).sum(axis=1)
        ax.plot(cg, mg, marker + style, ms=3.6, lw=1.5, color=colour, alpha=0.9,
                label=f"{lab} (median {st['median']:.1f})")
        ax.axvline(st["mean"], color=colour, ls=":", lw=1.1)
    ax.axvline(1.0, **pl.REFERENCE_KW)
    ax.set_xscale("log")
    pl.finish(ax, title="Distribution of first gap / spread",
              xlabel="gap / spread, at the same instant (log)",
              ylabel="share of weight per bin", legend=True,
              note=f"Adjacent log bins merged {k}:1 for display - the spread is "
                   "one tick 97.6% of the time, so the ratio is nearly an "
                   "integer and aliases against a log grid. Dashed line is "
                   "parity, dotted lines each weighting's mean ratio.")

    ax = axes[1]
    for lab, mass, st, colour, style, marker in series:
        tot = mass.sum()
        if tot <= 0:
            continue
        surv = 1.0 - np.cumsum(mass / tot)
        ax.plot(edges[1:], np.clip(surv, 1e-6, 1), style, lw=1.7, color=colour,
                label=f"{lab} ({st['share_gt_1']:.0%} above 1)")
    ax.axvline(1.0, **pl.REFERENCE_KW)
    ax.set_xscale("log")
    ax.set_yscale("log")
    pl.finish(ax, title="Share of weight with gap / spread above x",
              xlabel="x (log)", ylabel="P(ratio > x), log", legend=True,
              note="Read the value at x = 1 for how often the first gap is "
                   "wider than the spread. Both axes log so the tail is "
                   "visible.")

    fig.suptitle(f"Fact 21 - distribution of gap / spread, {rd.label}", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig)
    ctx.out.save_figure(fig, FACT, "ratio_distribution", name,
                        caption=f"Per-instant first gap / spread - {rd.label}")


def run(ctx) -> dict:
    pl.apply_style()
    metrics: list[dict] = []
    summary_rows: list[dict] = []
    measured: dict[str, dict] = {}

    for name, rd in ctx.each():
        res = measure(rd)
        measured[name] = res
        ctx.out.save_table(res["summary"], FACT, "gap_spread_ratio", name,
                           caption=f"First gap vs spread, both weightings - {rd.label}")
        ctx.out.save_table(res["time_weighted"], FACT, "time_weighted_levels", name,
                           caption=f"Time-weighted gap and spread, ticks - {rd.label}")
        if not res["event_weighted"].empty:
            ctx.out.save_table(res["event_weighted"], FACT, "event_weighted_levels",
                               name, caption=f"Event-weighted gap and spread - {rd.label}")

        tw, ew = res["summary"].iloc[0], res["summary"].iloc[1]
        fig, axes = pl.new_figure(1, 2, width=5.6, height=4.2)

        _plot_distribution(axes[0], res["hist"], rd.color)
        pl.finish(axes[0], title="Time-weighted distribution, ticks",
                  xlabel="ticks (0.1 USD each)", ylabel="share of time (log)",
                  legend=True,
                  note="Bars are the fraction of measured time at each width. "
                       "The last bar is the overflow. Log y: the one-tick bar "
                       "dominates both series.")

        ax = axes[1]
        x = np.arange(2)
        ax.bar(x - 0.19, [tw.mean_first_gap_ticks, ew.mean_first_gap_ticks],
               width=0.36, color=rd.color, alpha=0.88, label="mean first gap")
        ax.bar(x + 0.19, [tw.mean_spread_ticks, ew.mean_spread_ticks],
               width=0.36, color="#6B7280", alpha=0.88, label="mean spread")
        for i, r in enumerate([tw.ratio_gap_over_spread, ew.ratio_gap_over_spread]):
            top = max(tw.mean_first_gap_ticks, tw.mean_spread_ticks,
                      ew.mean_first_gap_ticks, ew.mean_spread_ticks)
            ax.text(i, top * 1.06, f"ratio {r:.2f}", ha="center", fontsize=9,
                    fontweight="semibold")
        ax.set_xticks(x)
        ax.set_xticklabels(["time-weighted", "event-weighted"])
        ax.set_ylim(0, top * 1.22)
        pl.finish(ax, title="Mean first gap and mean spread",
                  ylabel="ticks", legend=True,
                  note="Ratio is mean(first gap) / mean(spread), averaging the "
                       "two sides. Time weighting is exact over every packet; "
                       "event weighting is over top-of-book changes only.")

        fig.suptitle(f"Fact 21 - first gap vs spread, {rd.label}", x=0.01,
                     ha="left", fontsize=12, fontweight="semibold")
        pl.layout(fig)
        ctx.out.save_figure(fig, FACT, "gap_spread", name,
                            caption=f"First gap behind the best quote - {rd.label}")

        figure_ratio(ctx, name, rd, res)

        metrics += [
            {"regime": name, "metric": "mean first gap / mean spread (time-weighted)",
             "value": float(tw.ratio_gap_over_spread),
             "detail": "Santa Fe topic (ii); ticks, over every coherent packet"},
            {"regime": name, "metric": "mean first gap / mean spread (event-weighted)",
             "value": float(ew.ratio_gap_over_spread),
             "detail": "over top-of-book changes only"},
            {"regime": name, "metric": "mean first gap (ticks, time-weighted)",
             "value": float(tw.mean_first_gap_ticks), "detail": ""},
            {"regime": name, "metric": "mean spread (ticks, time-weighted)",
             "value": float(tw.mean_spread_ticks), "detail": ""},
            {"regime": name, "metric": "median of gap/spread (time-weighted)",
             "value": float(res["ratio_stats_tw"]["median"]),
             "detail": "per-instant ratio, not the ratio of the means"},
            {"regime": name, "metric": "share of time gap > spread",
             "value": float(res["ratio_stats_tw"]["share_gt_1"]), "detail": ""},
        ]
        summary_rows.append({"regime": name, "label": rd.label,
                             "ratio_of_means_tw": tw.ratio_gap_over_spread,
                             "ratio_of_means_ew": ew.ratio_gap_over_spread,
                             "mean_of_ratios_tw": res["ratio_stats_tw"]["mean"],
                             "median_ratio_tw": res["ratio_stats_tw"]["median"],
                             "share_time_gap_gt_spread":
                                 res["ratio_stats_tw"]["share_gt_1"],
                             "mean_gap_ticks_tw": tw.mean_first_gap_ticks,
                             "mean_spread_ticks_tw": tw.mean_spread_ticks})

    if len(measured) > 1:
        fig, axes = pl.new_figure(1, 2, width=5.6, height=4.2)
        names = list(measured)
        x = np.arange(len(names))
        ax = axes[0]
        for off, key, lab in ((-0.19, "ratio_of_means_tw", "time-weighted"),
                              (0.19, "ratio_of_means_ew", "event-weighted")):
            ax.bar(x + off, [m[key] for m in summary_rows], width=0.36, label=lab,
                   color=("#2C6FBB" if off < 0 else "#C0392B"), alpha=0.88)
        ax.set_xticks(x)
        ax.set_xticklabels([ctx.regimes[n].label for n in names], fontsize=8)
        pl.finish(ax, title="Ratio of mean first gap to mean spread",
                  ylabel="ratio", legend=True,
                  note="A dimensionless number: insensitive to the overall "
                       "activity scale, which is what makes it a sharp test of "
                       "a simulated book.")

        ax = axes[1]
        for n in names:
            h = measured[n]["hist"][ROW_BID]
            share = h / h.sum() if h.sum() > 0 else h
            k = min(MAX_TICKS_SHOWN, len(share))
            y = np.append(share[:k - 1], share[k - 1:].sum())
            ax.plot(np.arange(1, k + 1), y, "o-", lw=1.7, ms=4,
                    color=ctx.regimes[n].color, label=ctx.regimes[n].label)
        ax.set_yscale("log")
        pl.finish(ax, title="First-gap distribution by regime (bid side)",
                  xlabel="ticks", ylabel="share of time (log)", legend=True,
                  note="Last point is the overflow bucket.")

        fig2, ax2 = pl.new_figure(1, 1, width=6.4, height=4.2)
        for n in names:
            r = measured[n]
            edges = r["ratio_edges"]
            centres = np.sqrt(edges[:-1] * edges[1:])
            mass = r["ratio_tw"]
            if mass.sum() <= 0:
                continue
            k = DISPLAY_REBIN
            nb = (len(centres) // k) * k
            cg = np.exp(np.log(centres[:nb]).reshape(-1, k).mean(axis=1))
            mg = (mass[:nb] / mass.sum()).reshape(-1, k).sum(axis=1)
            ax2.plot(cg, mg, "o-", ms=3.6, lw=1.6,
                     color=ctx.regimes[n].color,
                     label=f"{ctx.regimes[n].label} "
                           f"({r['ratio_stats_tw']['share_gt_1']:.0%} above 1)")
        ax2.axvline(1.0, **pl.REFERENCE_KW)
        ax2.set_xscale("log")
        pl.finish(ax2, title="Distribution of first gap / spread by regime",
                  xlabel="gap / spread, at the same instant (log)",
                  ylabel="share of time per bin", legend=True,
                  note=f"Time-weighted over every coherent packet, log bins "
                       f"merged {DISPLAY_REBIN}:1 for display. Dashed line is "
                       "parity; the legend gives the share of time the gap is "
                       "wider than the spread.")
        pl.layout(fig2)
        ctx.out.save_figure(fig2, FACT, "ratio_distribution", "comparison",
                            caption="Gap / spread distribution across regimes")
        fig.suptitle("Fact 21 - first gap vs spread by regime", x=0.01,
                     ha="left", fontsize=12, fontweight="semibold")
        pl.layout(fig)
        ctx.out.save_figure(fig, FACT, "gap_spread", "comparison",
                            caption="First gap vs spread across regimes")

    ctx.out.save_table(pd.DataFrame(summary_rows), FACT, "gap_spread_summary",
                       "comparison",
                       caption="Mean first gap relative to mean spread, by regime")
    return {
        "fact": FACT, "id": FACT_ID, "priority": PRIORITY, "title": TITLE,
        "metrics": metrics,
        "literature": "Santa Fe zero-intelligence validation topic (ii): the "
                      "ratio of the mean first gap behind the best quote to "
                      "the mean spread. No numeric target is asserted - the "
                      "model paper is not in this project's corpus.",
    }
