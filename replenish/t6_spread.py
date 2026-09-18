"""
Test 6 - spread recovery, as a replication of Schnaubelt, Rende and Krauss (2019).

They study Coinbase BTC/USD, take large trades as events, average the quoted
spread around them and fit an exponential relaxation, reporting a time constant
of roughly 6.3 seconds.  This test does the same on Kraken and puts the two
numbers side by side.  It does not try to land on 6.3 s: the fit is a grid
search over the time constant with an exact least-squares solve for the level
and amplitude at each candidate, so there is no starting value to nudge and no
optimiser to stop early.

Two resolutions are reported, and the difference between them is itself a
result:

*The paper's resolution.*  Time-weighted quoted spread on a one-second grid over
[-300 s, +300 s].  This is the direct replication.

*The feed's resolution.*  The same event study on the module's own sampling
grid, which starts at 5 ms.  On this market the spread is one 0.1 USD tick -
about 0.015 bps - for 89% of candidate aggressive sells, and a widened spread
lasts tens of milliseconds, so a one-second average dilutes most of the event.

Pre-event dynamics are left in.  The curves are plotted as spread *levels* in
bps, not as an excess over a baseline, so any run-up before the trade is
visible rather than differenced away.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import plotting as pl

from . import pass2_windows as p2
from . import rpconfig as rc
from . import rpstats as rs
from . import secgrid as sg
from . import shocks as sk

TEST = "test6"
TITLE = "Spread recovery after a large trade"

#: Pre-event window used as the baseline the spread has to return to.
BASELINE_FROM_S = -300.0
BASELINE_TO_S = -60.0


# ---------------------------------------------------------------------------


def event_matrix(grid: dict, exch: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-second time-weighted spread around each event, NaN where uncovered."""
    spread, covered = sg.spread_series(grid)
    sec0 = int(grid["sec0"])
    n_sec = len(spread)
    pre = int(rc.SPREAD_EVENT_PRE_S)
    post = int(rc.SPREAD_EVENT_POST_S)
    taus = np.arange(-pre, post + 1)

    centre = (exch // 1_000_000_000) - sec0
    idx = centre[:, None] + taus[None, :]
    inside = (idx >= 0) & (idx < n_sec)
    out = np.full(idx.shape, np.nan)
    flat = idx[inside]
    vals = spread[flat]
    vals[~covered[flat]] = np.nan
    out[inside] = vals
    return taus.astype(np.float64), out


def subsecond_matrix(samples: p2.Samples, rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The same event study on the module's own sub-second sampling grid."""
    spread = samples.field("spread_bps")[rows]
    ts = samples.hs_ts[rows]
    return samples.horizons_s.astype(np.float64), np.where(ts > 0, spread, np.nan)


def summarise(taus: np.ndarray, mat: np.ndarray, label: str, definition: str,
              group: str, days: np.ndarray, resolution: str) -> tuple[pd.DataFrame, dict]:
    """Cross-event mean and median spread path, and the exponential fit."""
    with np.errstate(invalid="ignore"):
        mean = np.nanmean(mat, axis=0)
        med = np.nanmedian(mat, axis=0)
        n = np.sum(np.isfinite(mat), axis=0)

    pre = (taus >= BASELINE_FROM_S) & (taus < BASELINE_TO_S)
    baseline = float(np.nanmean(mean[pre])) if pre.any() else np.nan
    if not np.isfinite(baseline) and resolution == "subsecond":
        baseline = np.nan

    post = (taus >= 0) & (taus <= rc.SPREAD_FIT_MAX_S) & (n > 0)
    fit = rs.fit_exponential(taus[post], mean[post], weights=n[post].astype(float))

    curve = pd.DataFrame({
        "definition": definition, "group": group, "resolution": resolution,
        "tau_s": taus, "mean_spread_bps": mean, "median_spread_bps": med,
        "n_events_observed": n,
    })

    scored = np.where(post & np.isfinite(mean), mean, -np.inf)
    peak_i = int(np.argmax(scored)) if np.isfinite(scored).any() else -1
    summary = {
        "definition": definition, "group": group, "resolution": resolution,
        "n_events": int(mat.shape[0]), "n_days": int(len(np.unique(days))),
        "baseline_spread_bps": baseline,
        "peak_spread_bps": float(mean[peak_i]) if peak_i >= 0 else np.nan,
        "peak_tau_s": float(taus[peak_i]) if peak_i >= 0 else np.nan,
        "peak_over_baseline": (float(mean[peak_i] / baseline)
                               if peak_i >= 0 and baseline and np.isfinite(baseline)
                               else np.nan),
        "T_seconds": fit["T"], "half_life_seconds": fit["half_life"],
        "s_inf_bps": fit["y_inf"], "A_bps": fit["A"], "fit_r2": fit["r2"],
        "fit_rmse_bps": fit["rmse"], "fit_n_points": fit["n"],
        "T_at_grid_edge": fit.get("T_at_grid_edge", False),
        "s_inf_over_baseline": (fit["y_inf"] / baseline
                                if baseline and np.isfinite(baseline) else np.nan),
    }
    # Recovery is searched over the whole post-event window, not just the
    # window the exponential was fitted on: a spread that has not come back
    # within 60 s may still come back by 300 s, and reporting "not available"
    # for that would hide a real, slow return.
    full = (taus >= 0) & (n > 0)
    for tol in rc.SPREAD_RECOVERY_TOLERANCES:
        key = f"recovery_within_{int(tol*100)}pct_s"
        if np.isfinite(baseline) and full.any():
            target = baseline * (1.0 + tol)
            summary[key] = rs.first_crossing(taus[full], mean[full], target,
                                             rising=False)
        else:
            summary[key] = np.nan
    summary["end_of_window_spread_bps"] = (float(mean[full][-1])
                                           if full.any() else np.nan)
    summary["end_over_baseline"] = (
        float(mean[full][-1] / baseline)
        if full.any() and np.isfinite(baseline) and baseline else np.nan)
    return curve, summary


# ---------------------------------------------------------------------------


def figure(curves: pd.DataFrame, summaries: pd.DataFrame, definition: str) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(2, 2, width=5.4, height=3.4)
    sec = curves.loc[(curves["definition"] == definition)
                     & (curves["resolution"] == "one_second")]
    sub = curves.loc[(curves["definition"] == definition)
                     & (curves["resolution"] == "subsecond")]

    ax = axes[0, 0]
    for group in ("all", "normal", "stressed"):
        g = sec.loc[sec["group"] == group].sort_values("tau_s")
        if g.empty:
            continue
        ax.plot(g["tau_s"], g["mean_spread_bps"], "-", lw=1.5,
                color=rc.REGIME_COLOR.get(group, "#333"), label=group)
    ax.axvline(0.0, **pl.REFERENCE_KW)
    pl.finish(ax, title="Quoted spread around the event, one-second grid",
              xlabel="seconds relative to the trade", ylabel="mean spread (bps)",
              legend=True,
              note="Levels, not excess over a baseline: any pre-event run-up "
                   "stays visible. Time-weighted inside each second.")

    ax = axes[0, 1]
    for group in ("all", "normal", "stressed"):
        g = sec.loc[(sec["group"] == group) & (sec["tau_s"] >= -10)
                    & (sec["tau_s"] <= 60)].sort_values("tau_s")
        if g.empty:
            continue
        colour = rc.REGIME_COLOR.get(group, "#333")
        ax.plot(g["tau_s"], g["mean_spread_bps"], "o-", lw=1.5, ms=3, color=colour,
                label=group)
        s = summaries.loc[(summaries["definition"] == definition)
                          & (summaries["group"] == group)
                          & (summaries["resolution"] == "one_second")]
        if not s.empty and np.isfinite(s["T_seconds"].iloc[0]):
            t = np.linspace(0, rc.SPREAD_FIT_MAX_S, 200)
            y = s["s_inf_bps"].iloc[0] + s["A_bps"].iloc[0] * np.exp(-t / s["T_seconds"].iloc[0])
            ax.plot(t, y, "--", lw=1.3, color=colour)
    ax.axvline(0.0, **pl.REFERENCE_KW)
    pl.finish(ax, title="Fit window, 0-60 s",
              xlabel="seconds relative to the trade", ylabel="mean spread (bps)",
              legend=True,
              note="Dashed lines are s(tau) = s_inf + A exp(-tau/T), fitted by "
                   "grid search over T with exact least squares for s_inf and A.")

    ax = axes[1, 0]
    for group in ("all", "normal", "stressed"):
        g = sub.loc[sub["group"] == group].sort_values("tau_s")
        if g.empty:
            continue
        ax.plot(g["tau_s"], g["mean_spread_bps"], "o-", lw=1.5, ms=3,
                color=rc.REGIME_COLOR.get(group, "#333"), label=group)
    ax.set_xscale("log")
    pl.finish(ax, title="The same event on the feed's own resolution",
              xlabel="seconds after the trade (log)", ylabel="mean spread (bps)",
              legend=True,
              note="Sampling starts at 5 ms. A one-second average cannot see "
                   "an event that lasts tens of milliseconds.")

    ax = axes[1, 1]
    s = summaries.loc[summaries["definition"] == definition]
    labels, values, colours = [], [], []
    for _, r in s.iterrows():
        if not np.isfinite(r["T_seconds"]):
            continue
        labels.append(f"{r['group']}\n{r['resolution'].replace('_', ' ')}")
        values.append(r["T_seconds"])
        colours.append(rc.REGIME_COLOR.get(r["group"], "#333"))
    if values:
        ax.bar(np.arange(len(values)), values, color=colours, alpha=0.85)
        ax.set_xticks(np.arange(len(values)))
        ax.set_xticklabels([lab.replace(chr(10), " ") for lab in labels],
                           fontsize=7, rotation=35, ha="right")
        ax.set_yscale("log")
        ax.axhline(6.3, color="#0E7C66", lw=1.4, ls=":",
                   label="Schnaubelt et al. (2019), Coinbase: 6.3 s")
    pl.finish(ax, title="Fitted relaxation time constant T",
              ylabel="T (seconds, log)", legend=bool(values),
              note="The published constant is shown for comparison only; "
                   "nothing in the fit was aimed at it.")

    fig.suptitle(f"Test 6 - spread recovery, Shock {definition}", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, hspace=1.05)
    pl.save(fig, rc.FIG_DIR / f"t6_spread_recovery_{definition}.png", rc.FIG_DPI)


# ---------------------------------------------------------------------------


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    sh = sk.load()
    sm = p2.load_samples()
    grid = sg.load()

    curves, summaries = [], []
    for definition in ("A", "A_all"):
        flag = sh[f"is_shock_{definition}"].to_numpy()
        if flag.sum() < 50:
            continue
        base = sh.loc[flag]
        rows_all = np.flatnonzero(flag)
        taus_sec, mat_sec = event_matrix(grid, base["exch_ns"].to_numpy(np.int64))
        taus_sub, mat_sub = subsecond_matrix(sm, rows_all)

        groups = {"all": np.ones(len(base), dtype=bool)}
        for g in ("normal", "stressed"):
            groups[g] = (base["regime"] == g).to_numpy()
        groups["score_stress"] = (base["score_band"] == "score_stress").to_numpy()

        for gname, m in groups.items():
            if m.sum() < 50:
                continue
            days = base["date"].to_numpy()[m]
            c, s = summarise(taus_sec, mat_sec[m], gname, definition, gname,
                             days, "one_second")
            curves.append(c)
            summaries.append(s)
            c, s = summarise(taus_sub, mat_sub[m], gname, definition, gname,
                             days, "subsecond")
            curves.append(c)
            summaries.append(s)

    curve = pd.concat(curves, ignore_index=True)
    summary = pd.DataFrame(summaries)
    curve.to_csv(rc.TAB_DIR / "t6_spread_curves.csv", index=False)
    summary.to_csv(rc.TAB_DIR / "t6_spread_fits.csv", index=False)

    for definition in ("A", "A_all"):
        if (summary["definition"] == definition).any():
            figure(curve, summary, definition)
            r = summary.loc[(summary["definition"] == definition)
                            & (summary["group"] == "all")]
            for _, row in r.iterrows():
                print(f"  Shock {definition} ({row['resolution']}): "
                      f"T = {row['T_seconds']:.3g} s, half-life "
                      f"{row['half_life_seconds']:.3g} s, R2 = {row['fit_r2']:.3f}, "
                      f"baseline {row['baseline_spread_bps']:.4g} bps, "
                      f"peak {row['peak_spread_bps']:.4g} bps")
    return {"curves": curve, "fits": summary}
