"""
Test 1 - depletion and refill of visible bid-side depth.

For every shock, visible bid depth within the band is read at t-, at t+, and at
each horizon on the sampling grid.  The quantity of interest is the fraction of
what the shock removed that has come back:

    L      = D(t-) - D(t+)                       depletion, BTC
    G(tau) = (D(t+tau) - D(t+)) / L              refill fraction

``G`` is reported exactly as it comes out.  It is not clipped to [0, 1]: values
above one mean the book came back deeper than it started, values below zero mean
it kept draining, and both are real and frequent.  The median is shown with the
25-75% band across shocks, not a mean, because the cross-sectional distribution
of ``G`` is strongly skewed at short horizons.

Reference points in the literature: Large (2007) models the book as a
resilience process that decays back toward its pre-event level; Obizhaeva and
Wang (2013) make the same object the centre of an execution-cost model.  Both
are compared against in ``literature.py``, never fitted to.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import plotting as pl

from . import rpconfig as rc
from . import rpevents as ev
from . import rpstats as rs
from . import pass2_windows as p2
from . import shocks as sk

TEST = "test1"
TITLE = "Depletion and refill of visible bid depth"


# ---------------------------------------------------------------------------


def refill_curve(es: ev.EventSet, grouping: str, bootstrap: bool) -> pd.DataFrame:
    """Median refill fraction with the 25-75% band, by group and horizon."""
    G = es.refill_fraction()
    # G normalises by the depletion, which is exactly what the prompt asks for
    # and exactly what becomes unstable when the depletion is small: a stressed
    # band that lost 0.1 BTC and came back 3 BTC deeper scores G = 30.  The
    # level ratio D(t+tau) / D(t-) is carried alongside it for that reason: it
    # is bounded below by zero, reads as "how much of the original book is
    # there now", and does not explode.
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = es.depth / np.where(es.d_minus > 0, es.d_minus, np.nan)[:, None]
    masks = es.group_masks(grouping)
    days = es.days
    boot_at = set(np.round(rc.TEST1_HORIZONS_S, 6))
    rows: list[dict] = []

    for gname, m in masks.items():
        if m.sum() < 20:
            continue
        sub = G[m]
        sub_ratio = ratio[m]
        sub_days = days[m]
        for k, tau in enumerate(es.horizons_s):
            col = sub[:, k]
            ok = np.isfinite(col)
            n = int(ok.sum())
            row = {"definition": es.definition, "band_bps": es.band_bps,
                   "grouping": grouping, "group": gname, "horizon_s": float(tau),
                   "n_observed": n, "n_at_risk": int(m.sum()),
                   "survivor_share": n / max(int(m.sum()), 1)}
            if n >= 10:
                q25, q50, q75 = np.nanquantile(col, [0.25, 0.50, 0.75])
                r25, r50, r75 = np.nanquantile(sub_ratio[:, k], [0.25, 0.50, 0.75])
                row.update({"median_G": float(q50), "q25_G": float(q25),
                            "q75_G": float(q75),
                            "mean_G": float(np.nanmean(col)),
                            "share_G_ge_1": float(np.nanmean(col[ok] >= 1.0)),
                            "share_G_le_0": float(np.nanmean(col[ok] <= 0.0)),
                            "median_depth_ratio": float(r50),
                            "q25_depth_ratio": float(r25),
                            "q75_depth_ratio": float(r75),
                            "median_depth_btc": float(
                                np.nanmedian(es.depth[m][:, k]))})
                if bootstrap and round(float(tau), 6) in boot_at:
                    _, lo, hi, _ = rs.median_with_ci(
                        col, sub_days, rc.BOOTSTRAP_REPLICATES,
                        rc.BOOTSTRAP_SEED + k, rc.CI_LEVEL)
                    row["ci_lo"] = lo
                    row["ci_hi"] = hi
            rows.append(row)
    return pd.DataFrame(rows)


def depletion_summary(es: ev.EventSet, grouping: str) -> pd.DataFrame:
    """How much depth each shock actually removed, by group."""
    masks = es.group_masks(grouping)
    t = es.table
    rows: list[dict] = []
    for gname, m in masks.items():
        if m.sum() < 20:
            continue
        g = t.loc[m]
        rows.append({
            "definition": es.definition, "band_bps": es.band_bps,
            "grouping": grouping, "group": gname, "n_shocks": int(m.sum()),
            "n_days": int(g["date"].nunique()),
            "median_shock_btc": float(g["qty"].median()),
            "median_d_minus_btc": float(g["d_minus"].median()),
            "median_d_plus_btc": float(g["d_plus"].median()),
            "median_depletion_btc": float(g["depletion_btc"].median()),
            "median_depletion_frac": float(g["depletion_frac"].median()),
            "p90_depletion_frac": float(g["depletion_frac"].quantile(0.90)),
            "median_depletion_over_shock": float(
                (g["depletion_btc"] / g["qty"]).median()),
            "median_tplus_lag_ms": float(g["tplus_lag_ms"].median()),
            "median_observable_s": float(g["observable_s"].median()),
        })
    return pd.DataFrame(rows)


def band_reference(sh: pd.DataFrame, sm, definition: str) -> pd.DataFrame:
    """How much of the measured depletion is the band moving, not depth leaving.

    ``D_5bps`` is depth within 5 bps of the *contemporaneous* mid, which is the
    standard definition and the one the framework already computes - but it
    means the band travels with the price.  A sell that pushes the mid down
    drags the band onto cheaper levels that were previously outside it, so the
    band can refill without a single new order arriving.  This quantifies the
    effect instead of leaving it implicit.
    """
    flag = sh[f"is_shock_{definition}"].to_numpy()
    rows = np.flatnonzero(flag)
    col = f"depth_bid_{rc.PRIMARY_BAND_BPS:g}bps"
    mid_m = sh.loc[flag, "mid"].to_numpy(np.float64)
    mid_p = sm.at_plus("mid")[rows]
    move_bps = (mid_p - mid_m) / mid_m * 1e4
    L = sh.loc[flag, col].to_numpy(np.float64) - sm.at_plus(col)[rows]
    frac = L / sh.loc[flag, col].to_numpy(np.float64)
    no_dep = L <= 0

    # Reference levels the ratio has to be read against.  D(tau)/D(t-) above 1
    # does not mean "deeper than usual"; it means "deeper than a t- that the
    # stress filter selected to be unusually thin".  Carrying the
    # unconditional medians makes that checkable rather than assertable.
    from . import stress as _st
    cand = _st.load()
    cand = cand.loc[cand["candidate"] & (cand["sign"] < 0)]
    ref_all = float(cand[col].median())
    ref_norm = float(cand.loc[cand["regime"] == "normal", col].median())
    ref_stress = float(cand.loc[cand["regime"] == "stressed", col].median())

    return pd.DataFrame([{
        "unconditional_median_D_all_candidates": ref_all,
        "median_D_normal_candidates": ref_norm,
        "median_D_stressed_candidates": ref_stress,
        "definition": definition, "band_bps": rc.PRIMARY_BAND_BPS,
        "n_selected": int(flag.sum()),
        "share_no_depletion": float(no_dep.mean()),
        "median_mid_move_bps": float(np.median(move_bps)),
        "p10_mid_move_bps": float(np.percentile(move_bps, 10)),
        "share_mid_moved_down": float((move_bps < 0).mean()),
        "median_mid_move_bps_when_no_depletion": float(np.median(move_bps[no_dep]))
        if no_dep.any() else np.nan,
        "median_mid_move_bps_when_depleted": float(np.median(move_bps[~no_dep]))
        if (~no_dep).any() else np.nan,
        "corr_mid_move_vs_depletion_frac": float(
            np.corrcoef(move_bps, np.clip(frac, -2, 2))[0, 1]),
    }])


def matched_comparison(es: ev.EventSet, grouping: str) -> pd.DataFrame:
    """Normal vs stressed within bins of shock size and normalised size.

    Stressed periods are thin by construction, so a stressed shock of the same
    BTC size is mechanically a larger shock.  Comparing within size bins is the
    only way to tell a regime effect from a size effect.
    """
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = es.depth / np.where(es.d_minus > 0, es.d_minus, np.nan)[:, None]
    G = es.refill_fraction()
    masks = es.group_masks(grouping)
    keys = (["normal", "stressed"] if grouping == "regime"
            else ["score_normal", "score_stress"])
    if not all(k in masks for k in keys):
        return pd.DataFrame()

    rows: list[dict] = []
    horizons = [float(h) for h in (1.0, 5.0, 30.0)]
    kidx = [int(np.argmin(np.abs(es.horizons_s - h))) for h in horizons]

    # Bins are cut inside this event set rather than taken from the pooled
    # shock table: a Shock A sample occupies only the top of a pooled size
    # grid, which would leave four of the six bins empty and the comparison
    # resting on two.
    def _bins(col: str) -> np.ndarray:
        v = np.log(np.clip(es.table[col].to_numpy(np.float64), 1e-12, None))
        edges = np.nanquantile(v, np.linspace(0, 1, rc.MATCH_BINS + 1))
        edges[0] -= 1e-9
        return np.clip(np.searchsorted(edges, v, side="left") - 1,
                       0, rc.MATCH_BINS - 1)

    local = {"bin_qty": _bins("qty"), "bin_q_over_d5": _bins("q_over_d5")}
    for bin_col in ("bin_qty", "bin_q_over_d5"):
        b = local[bin_col]
        for bin_id in range(rc.MATCH_BINS):
            sel = b == bin_id
            if sel.sum() < 30:
                continue
            for h, k in zip(horizons, kidx):
                out = {"definition": es.definition, "band_bps": es.band_bps,
                       "grouping": grouping, "matched_on": bin_col,
                       "bin": bin_id, "horizon_s": h,
                       "median_qty_btc": float(es.table.loc[sel, "qty"].median()),
                       "median_q_over_d5": float(
                           es.table.loc[sel, "q_over_d5"].median())}
                for key in keys:
                    m2 = sel & masks[key]
                    col = G[m2, k]
                    rat = ratio[m2, k]
                    lev = es.depth[m2, k]
                    out[f"n_{key}"] = int(np.isfinite(col).sum())
                    enough = np.isfinite(col).sum() >= 10
                    out[f"median_G_{key}"] = float(np.nanmedian(col)) if enough else np.nan
                    out[f"median_depth_ratio_{key}"] = (
                        float(np.nanmedian(rat)) if enough else np.nan)
                    out[f"median_depth_btc_{key}"] = (
                        float(np.nanmedian(lev)) if enough else np.nan)
                out["difference"] = out[f"median_G_{keys[1]}"] - out[f"median_G_{keys[0]}"]
                # The ratio difference is the one to read: G is unbounded above
                # and its cross-bin average is dominated by a few tiny-L shocks.
                out["difference_depth_ratio"] = (
                    out[f"median_depth_ratio_{keys[1]}"]
                    - out[f"median_depth_ratio_{keys[0]}"])
                # The level is what a desk trades against, and within a bin of
                # absolute shock size it is the cleanest regime statement.
                out["ratio_depth_btc"] = (
                    out[f"median_depth_btc_{keys[1]}"]
                    / out[f"median_depth_btc_{keys[0]}"]
                    if out[f"median_depth_btc_{keys[0]}"] else np.nan)
                rows.append(out)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


#: The y axis of the G panels is limited for legibility.  The *data* are not
#: clipped anywhere - only the view is - and the note on each panel says so.
G_VIEW = (-1.0, 3.0)
RATIO_VIEW = (0.0, 3.0)
VIEW_NOTE = ("Axis limited to [-1, 3] for legibility; no value is clipped - "
             "the stressed median leaves the top of the panel, see the table.")


def _plot_curves(ax, curve: pd.DataFrame, groups, logx: bool, band: bool = True):
    for gname in groups:
        g = curve.loc[curve["group"] == gname].sort_values("horizon_s")
        if g.empty:
            continue
        colour = rc.REGIME_COLOR.get(gname, "#333333")
        ax.plot(g["horizon_s"], g["median_G"], "-", color=colour, lw=1.8,
                label=f"{gname} (n={int(g['n_at_risk'].iloc[0]):,})")
        if band:
            ax.fill_between(g["horizon_s"], g["q25_G"], g["q75_G"],
                            color=colour, alpha=0.14, lw=0)
    ax.axhline(1.0, **pl.REFERENCE_KW)
    ax.axhline(0.0, color="#9CA3AF", lw=0.8)
    ax.set_ylim(*G_VIEW)
    if logx:
        ax.set_xscale("log")


def figure_refill(curves: dict[str, pd.DataFrame], definition: str,
                  band_bps: float) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(2, 2, width=5.4, height=3.5)
    binary = [g for g in rc.REGIME_ORDER if g in set(curves["regime"]["group"])]
    score = [g for g in rc.SCORE_ORDER if g in set(curves["score_band"]["group"])]

    _plot_curves(axes[0, 0], curves["regime"], binary, logx=False)
    axes[0, 0].set_xlim(0, rc.MAX_HORIZON_S)
    pl.finish(axes[0, 0], title="Refill fraction, linear time",
              xlabel="seconds after the shock", ylabel="G(tau)", legend=True,
              note="Median across shocks; shaded band is the 25-75% range. "
                   "G>1 is a deeper book than before. " + VIEW_NOTE)

    _plot_curves(axes[0, 1], curves["regime"], binary, logx=True)
    pl.finish(axes[0, 1], title="Refill fraction, log time",
              xlabel="seconds after the shock (log)", ylabel="G(tau)",
              legend=True,
              note="Same curves on the log axis the sampling grid actually "
                   "uses, so the sub-second behaviour is visible. " + VIEW_NOTE)

    _plot_curves(axes[1, 0], curves["score_band"], score, logx=True)
    pl.finish(axes[1, 0], title="By continuous stress score",
              xlabel="seconds after the shock (log)", ylabel="G(tau)",
              legend=True,
              note="Bottom half of the score is normal, top 20% stress, "
                   "top 10% extreme (a subset of stress). " + VIEW_NOTE)

    reg = curves["regime"]
    for gname in binary:
        g = reg.loc[reg["group"] == gname].sort_values("horizon_s")
        colour = rc.REGIME_COLOR.get(gname, "#333")
        axes[1, 1].plot(g["horizon_s"], g["median_depth_ratio"], "-",
                        color=colour, lw=1.8, label=gname)
        axes[1, 1].fill_between(g["horizon_s"], g["q25_depth_ratio"],
                                g["q75_depth_ratio"], color=colour, alpha=0.14,
                                lw=0)
    axes[1, 1].axhline(1.0, **pl.REFERENCE_KW)
    axes[1, 1].set_xscale("log")
    axes[1, 1].set_ylim(*RATIO_VIEW)
    pl.finish(axes[1, 1], title="Depth level relative to before the shock",
              xlabel="seconds after the shock (log)", ylabel="D(tau) / D(t-)",
              legend=True,
              note="The bounded companion to G. One means the band holds what "
                   "it held before the shock; G can exceed that by a wide "
                   "margin when the depletion it divides by is small.")

    fig.suptitle(f"Test 1 - visible bid depth within {band_bps:g} bps, "
                 f"Shock {definition}", x=0.01, ha="left", fontsize=12,
                 fontweight="semibold")
    pl.layout(fig, hspace=1.05)
    pl.save(fig, rc.FIG_DIR / f"t1_refill_{definition}_{band_bps:g}bps.png",
            rc.FIG_DPI)


def figure_depletion(es_a: ev.EventSet, es_b: ev.EventSet) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(1, 3, width=4.4, height=3.5)
    for ax, (es, what, lab) in zip(axes, [
            (es_a, "depletion_btc", "Depletion L (BTC), Shock A"),
            (es_a, "depletion_frac", "Depletion as a share of D(t-), Shock A"),
            (es_b, "depletion_frac", "Depletion as a share of D(t-), Shock B")]):
        for gname in ("normal", "stressed"):
            m = (es.table["regime"] == gname).to_numpy()
            x = es.table.loc[m, what].to_numpy(np.float64)
            x = x[np.isfinite(x) & (x > 0)]
            if x.size < 30:
                continue
            edges = np.exp(np.linspace(np.log(np.quantile(x, 0.01)),
                                       np.log(np.quantile(x, 0.99)), 50))
            ax.hist(x, bins=edges, density=True, histtype="step", lw=1.7,
                    color=rc.REGIME_COLOR[gname], label=gname)
            ax.axvline(np.median(x), color=rc.REGIME_COLOR[gname], ls=":", lw=1.1)
        ax.set_xscale("log")
        pl.finish(ax, title=lab, xlabel=lab, ylabel="density", legend=True,
                  note="Dotted lines are medians. Log axis: the distribution "
                       "spans decades.")
    fig.suptitle("Test 1 - how much depth a shock actually removes", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, hspace=1.05)
    pl.save(fig, rc.FIG_DIR / "t1_depletion.png", rc.FIG_DPI)


def figure_matched(matched: pd.DataFrame, grouping: str) -> None:
    if matched.empty:
        return
    keys = (["normal", "stressed"] if grouping == "regime"
            else ["score_normal", "score_stress"])
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.4, height=3.6)
    for ax, bin_col, xlab in zip(
            axes, ("bin_qty", "bin_q_over_d5"),
            ("median shock size in bin (BTC)",
             "median Q / D(t-) in bin")):
        sub = matched.loc[(matched["matched_on"] == bin_col)
                          & (matched["horizon_s"] == 5.0)
                          & (matched["grouping"] == grouping)
                          & (matched["definition"] == "A")
                          & (matched["band_bps"] == rc.PRIMARY_BAND_BPS)]
        if sub.empty:
            continue
        x = sub["median_qty_btc"] if bin_col == "bin_qty" else sub["median_q_over_d5"]
        for key in keys:
            ax.plot(x, sub[f"median_depth_ratio_{key}"], "o-", lw=1.6, ms=5,
                    color=rc.REGIME_COLOR.get(key, "#333"), label=key)
        ax.axhline(1.0, **pl.REFERENCE_KW)
        ax.set_xscale("log")
        pl.finish(ax, title=f"D(5 s)/D(t-), matched on {bin_col.replace('bin_', '')}",
                  xlabel=xlab, ylabel="median D(5 s) / D(t-)", legend=True,
                  note="Within a size bin the two regimes hold comparable "
                       "shocks, so any remaining gap is a regime effect.")
    fig.suptitle("Test 1 - shock-size-matched refill comparison", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, hspace=1.05)
    pl.save(fig, rc.FIG_DIR / f"t1_matched_{grouping}.png", rc.FIG_DPI)


# ---------------------------------------------------------------------------


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    sh = sk.load()
    sm = p2.load_samples()

    curves, depl, matched, selection, bandref = [], [], [], [], []
    main_curves = None
    es_a = es_b = None

    for definition in ("A", "B"):
        bandref.append(band_reference(sh, sm, definition))
        for band in (rc.PRIMARY_BAND_BPS, rc.ROBUST_BAND_BPS):
            selection += ev.selection_rows(definition, band, sh, sm)
            es = ev.build(definition, band, shock_table=sh, samples=sm)
            if es.n < 50:
                print(f"  {definition}@{band:g}bps: only {es.n} shocks, skipped")
                continue
            primary = (definition == "A" and band == rc.PRIMARY_BAND_BPS)
            per_grouping = {}
            for grouping in ("regime", "score_band"):
                c = refill_curve(es, grouping, bootstrap=primary)
                per_grouping[grouping] = c
                curves.append(c)
                depl.append(depletion_summary(es, grouping))
                matched.append(matched_comparison(es, grouping))
            figure_refill(per_grouping, definition, band)
            if primary:
                main_curves = per_grouping
                es_a = es
            if definition == "B" and band == rc.PRIMARY_BAND_BPS:
                es_b = es
            print(f"  {definition}@{band:g}bps: {es.n:,} shocks, "
                  f"median L = {es.table['depletion_btc'].median():.3f} BTC "
                  f"({es.table['depletion_frac'].median():.1%} of D(t-))")

    curve_df = pd.concat(curves, ignore_index=True)
    depl_df = pd.concat(depl, ignore_index=True)
    matched_df = pd.concat([m for m in matched if not m.empty], ignore_index=True) \
        if any(not m.empty for m in matched) else pd.DataFrame()

    curve_df.to_csv(rc.TAB_DIR / "t1_refill_curve.csv", index=False)
    depl_df.to_csv(rc.TAB_DIR / "t1_depletion_summary.csv", index=False)
    pd.DataFrame(selection).to_csv(rc.TAB_DIR / "t1_event_selection.csv", index=False)
    pd.concat(bandref, ignore_index=True).to_csv(
        rc.TAB_DIR / "t1_band_reference.csv", index=False)
    if not matched_df.empty:
        matched_df.to_csv(rc.TAB_DIR / "t1_size_matched.csv", index=False)
        for grouping in ("regime", "score_band"):
            figure_matched(matched_df, grouping)
    if es_a is not None and es_b is not None:
        figure_depletion(es_a, es_b)

    return {"curves": curve_df, "depletion": depl_df, "matched": matched_df}
