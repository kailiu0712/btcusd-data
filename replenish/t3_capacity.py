"""
Test 3 - liquidation capacity after a shock.

The desk-facing question is not "has the book recovered" but "how much can I
sell right now without leaving the band".  For a shock, a target size Q, a
price band c and an elapsed time tau,

    F(Q, c, tau) = min(1, D_c(t + tau) / Q)

is the fraction of Q that the visible bid depth inside c bps could absorb.  Two
aggregations of it are reported and they answer different questions:

* the **mean** of F across shocks - the expected fill fraction, which is what a
  cost model needs;
* the **share of shocks with F = 1** - the probability of getting the whole
  order away inside the band, which is what a risk limit needs.

From the mean curve,

    Q*_90(c, tau) = max { Q : mean F(Q, c, tau) >= 0.9 }

is the largest order that, on average, is 90% absorbable.  Mean F is monotone
in Q and has a closed form given the sorted depths, so Q* is solved for by
bisection rather than picked off the five sizes in the table.

Obizhaeva and Wang (2013) and Alfonsi, Fruth and Schied (2010) both build
optimal-execution results on exactly this object - a block that consumes the
book and a replenishment process that decides when the next block can go.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import plotting as pl

from . import pass2_windows as p2
from . import rpconfig as rc
from . import rpevents as ev
from . import rpstats as rs
from . import shocks as sk

TEST = "test3"
TITLE = "Liquidation capacity F(Q, c, tau) and Q*_90"

#: Bounds of the search for Q*.  Wide enough that hitting either end is itself
#: informative and is reported as such.
Q_MIN, Q_MAX = 0.02, 400.0


def _mean_fill(depth: np.ndarray, q: float) -> float:
    d = depth[np.isfinite(depth)]
    if d.size == 0:
        return np.nan
    return float(np.mean(np.minimum(1.0, d / q)))


def _mean_fill_sorted(d_sorted: np.ndarray, prefix: np.ndarray, q: float) -> float:
    """mean_i min(1, d_i / q), in O(log n) from a sorted array and its prefix sum.

    Splitting at q: every d_i >= q contributes exactly 1, and the rest
    contribute d_i / q, so only the count and the partial sum below q are
    needed.  Written this way because the bootstrap evaluates it tens of
    thousands of times.
    """
    n = d_sorted.size
    k = int(np.searchsorted(d_sorted, q, side="left"))   # d_i < q for i < k
    return (prefix[k] / q + (n - k)) / n


def _q_star(depth: np.ndarray, target: float) -> float:
    """Largest Q whose mean fill fraction is still at or above ``target``."""
    d = depth[np.isfinite(depth)]
    if d.size < 10:
        return np.nan
    d = np.sort(d)
    prefix = np.concatenate([[0.0], np.cumsum(d)])
    if _mean_fill_sorted(d, prefix, Q_MAX) >= target:
        return Q_MAX
    if _mean_fill_sorted(d, prefix, Q_MIN) < target:
        return Q_MIN
    lo, hi = Q_MIN, Q_MAX
    for _ in range(60):                      # mean fill is monotone in Q
        mid = np.sqrt(lo * hi)
        if _mean_fill_sorted(d, prefix, mid) >= target:
            lo = mid
        else:
            hi = mid
    return float(lo)


def capacity_table(es_by_band: dict[float, ev.EventSet], definition: str,
                   grouping: str, bootstrap: bool) -> pd.DataFrame:
    """F at the prompt's grid and Q*_90, by band, horizon and group."""
    rows: list[dict] = []
    report_h = set(np.round(rc.TEST1_HORIZONS_S, 6))
    for band, es in es_by_band.items():
        masks = es.group_masks(grouping)
        days = es.days
        depth_all = es.depth  # (n, n_hz) already censored
        for gname, m in masks.items():
            if m.sum() < 20:
                continue
            for k, tau in enumerate(es.horizons_s):
                col = depth_all[m, k]
                n = int(np.isfinite(col).sum())
                if n < 10:
                    continue
                base = {"definition": definition, "band_bps": band,
                        "grouping": grouping, "group": gname,
                        "horizon_s": float(tau), "n_observed": n,
                        "median_depth_btc": float(np.nanmedian(col))}
                qs = _q_star(col, rc.CAPACITY_TARGET)
                base["q_star_90_btc"] = qs
                if (bootstrap and round(float(tau), 6) in report_h
                        and band == rc.PRIMARY_BAND_BPS):
                    sub_days = days[m]
                    fin = np.isfinite(col)
                    _, lo, hi = rs.day_cluster_bootstrap(
                        lambda ix, c=col[fin]: _q_star(c[ix], rc.CAPACITY_TARGET),
                        sub_days[fin], rc.BOOTSTRAP_REPLICATES,
                        rc.BOOTSTRAP_SEED + k, rc.CI_LEVEL)
                    base["q_star_ci_lo"] = lo
                    base["q_star_ci_hi"] = hi
                for q in rc.CAPACITY_SIZES_BTC:
                    base[f"meanF_Q{q:g}"] = _mean_fill(col, q)
                    fin = col[np.isfinite(col)]
                    base[f"pFull_Q{q:g}"] = float(np.mean(fin >= q)) if fin.size else np.nan
                rows.append(base)
    return pd.DataFrame(rows)


def pre_shock_capacity(es: ev.EventSet, grouping: str) -> pd.DataFrame:
    """The same capacity measure at t-, as the benchmark the shock knocks it off."""
    masks = es.group_masks(grouping)
    rows = []
    for gname, m in masks.items():
        if m.sum() < 20:
            continue
        d_minus = es.d_minus[m]
        d_plus = es.d_plus[m]
        row = {"definition": es.definition, "band_bps": es.band_bps,
               "grouping": grouping, "group": gname, "n_shocks": int(m.sum())}
        for label, d in (("t_minus", d_minus), ("t_plus", d_plus)):
            row[f"q_star_90_{label}_btc"] = _q_star(d, rc.CAPACITY_TARGET)
            row[f"median_depth_{label}_btc"] = float(np.nanmedian(d))
            for q in rc.CAPACITY_SIZES_BTC:
                row[f"meanF_Q{q:g}_{label}"] = _mean_fill(d, q)
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------


def figure_qstar(tab: pd.DataFrame, pre: pd.DataFrame, definition: str) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.6, height=3.8)
    sub = tab.loc[(tab["definition"] == definition)
                  & (tab["band_bps"] == rc.PRIMARY_BAND_BPS)
                  & (tab["grouping"] == "regime")]
    for gname in rc.REGIME_ORDER:
        g = sub.loc[sub["group"] == gname].sort_values("horizon_s")
        if g.empty:
            continue
        colour = rc.REGIME_COLOR.get(gname, "#333")
        axes[0].plot(g["horizon_s"], g["q_star_90_btc"], "-", lw=1.9,
                     color=colour, label=f"{gname} (n={int(g['n_observed'].max()):,})")
        if "q_star_ci_lo" in g:
            band = g.dropna(subset=["q_star_ci_lo"])
            if not band.empty:
                axes[0].fill_between(band["horizon_s"], band["q_star_ci_lo"],
                                     band["q_star_ci_hi"], color=colour,
                                     alpha=0.15, lw=0)
        p = pre.loc[(pre["grouping"] == "regime") & (pre["group"] == gname)
                    & (pre["band_bps"] == rc.PRIMARY_BAND_BPS)
                    & (pre["definition"] == definition)]
        if not p.empty:
            axes[0].axhline(float(p["q_star_90_t_minus_btc"].iloc[0]),
                            color=colour, ls=":", lw=1.2)
    axes[0].set_xlim(0, rc.MAX_HORIZON_S)
    pl.finish(axes[0], title=f"Q*_90 within {rc.PRIMARY_BAND_BPS:g} bps, "
                             f"Shock {definition}",
              xlabel="seconds after the shock", ylabel="Q*_90 (BTC)",
              legend=True,
              note="Largest order that is 90% absorbable on average. Dotted "
                   "lines are the same quantity at t-, before the shock. "
                   "Shaded bands are day-cluster bootstrap intervals.")

    for gname in ("normal", "stressed"):
        g = sub.loc[sub["group"] == gname].sort_values("horizon_s")
        if g.empty:
            continue
        for q, style in ((1.0, "-"), (5.0, "--"), (20.0, ":")):
            axes[1].plot(g["horizon_s"], g[f"meanF_Q{q:g}"], style, lw=1.6,
                         color=rc.REGIME_COLOR.get(gname, "#333"),
                         label=f"{gname}, Q={q:g} BTC")
    axes[1].set_xscale("log")
    axes[1].set_ylim(0, 1.12)
    axes[1].axhline(rc.CAPACITY_TARGET, **pl.REFERENCE_KW)
    pl.finish(axes[1], title="Mean fill fraction F(Q, 5 bps, tau)",
              xlabel="seconds after the shock (log)", ylabel="mean F",
              note="Dashed grey line is the 90% target that defines Q*_90. "
                   "The intermediate regime is omitted here for legibility; it "
                   "is in the table.")
    axes[1].legend(loc="lower center", ncol=2, fontsize=7.5, frameon=False,
                   bbox_to_anchor=(0.5, 0.0))
    fig.suptitle(f"Test 3 - liquidation capacity after Shock {definition}",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig)
    pl.save(fig, rc.FIG_DIR / f"t3_capacity_{definition}.png", rc.FIG_DPI)


def figure_bands(tab: pd.DataFrame, definition: str) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.6, height=3.6)
    for ax, group in zip(axes, ("normal", "stressed")):
        sub = tab.loc[(tab["definition"] == definition)
                      & (tab["grouping"] == "regime") & (tab["group"] == group)]
        for band in rc.CAPACITY_BANDS_BPS:
            g = sub.loc[sub["band_bps"] == band].sort_values("horizon_s")
            if g.empty:
                continue
            ax.plot(g["horizon_s"], g["q_star_90_btc"], "-", lw=1.7,
                    label=f"{band:g} bps")
        ax.set_xscale("log")
        pl.finish(ax, title=f"Q*_90 by price band - {group}",
                  xlabel="seconds after the shock (log)",
                  ylabel="Q*_90 (BTC)", legend=True,
                  note="Wider bands hold more, but on this feed the 100-level "
                       "publication window closes between 10 and 20 bps, so "
                       "nothing above 10 bps is used as a primary number.")
    fig.suptitle(f"Test 3 - capacity by price band, Shock {definition}", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig)
    pl.save(fig, rc.FIG_DIR / f"t3_capacity_bands_{definition}.png", rc.FIG_DPI)


# ---------------------------------------------------------------------------


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    sh = sk.load()
    sm = p2.load_samples()
    tabs, pres = [], []

    for definition in ("A", "B"):
        es_by_band: dict[float, ev.EventSet] = {}
        for band in rc.CAPACITY_BANDS_BPS:
            es = ev.build(definition, band, shock_table=sh, samples=sm)
            if es.n >= 50:
                es_by_band[band] = es
        if not es_by_band:
            continue
        for grouping in ("regime", "score_band"):
            tabs.append(capacity_table(
                es_by_band, definition, grouping,
                bootstrap=(grouping == "regime" and definition == "A")))
            for band, es in es_by_band.items():
                pres.append(pre_shock_capacity(es, grouping))

    tab = pd.concat(tabs, ignore_index=True)
    pre = pd.concat(pres, ignore_index=True)
    tab.to_csv(rc.TAB_DIR / "t3_capacity.csv", index=False)
    pre.to_csv(rc.TAB_DIR / "t3_capacity_pre_shock.csv", index=False)

    for definition in ("A", "B"):
        if (tab["definition"] == definition).any():
            figure_qstar(tab, pre, definition)
            figure_bands(tab, definition)
            row = tab.loc[(tab["definition"] == definition)
                          & (tab["band_bps"] == rc.PRIMARY_BAND_BPS)
                          & (tab["grouping"] == "regime")
                          & (tab["group"] == "all")]
            if not row.empty:
                k = (row["horizon_s"] - 1.0).abs().idxmin()
                print(f"  Shock {definition}: Q*_90 at 1 s = "
                      f"{row.loc[k, 'q_star_90_btc']:.2f} BTC "
                      f"({int(row.loc[k, 'n_observed']):,} shocks)")
    return {"capacity": tab, "pre_shock": pre}
