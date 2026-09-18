"""
Driver for v2 - the Extended Santa Fe estimation.

    python src/run_v2.py            # cached
    python src/run_v2.py --fresh    # recompute

Everything lands in ``figures/v2/``: plots, tables and ``santafe_v2.md``, so the
folder is a self-contained hand-off to whoever is calibrating the simulator.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import measures as M          # noqa: E402
import v2_santafe as V2       # noqa: E402
import vsconfig as C          # noqa: E402
from sfcore import plotting as pl   # noqa: E402

OUT = C.ROOT / "figures" / "v2"
#: Sampling intervals for the variance signature plot, seconds.
SIG_TAUS = (0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 300)
ACF_LAGS = 20
ACF_TAU_S = 1.0


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _save(df: pd.DataFrame, name: str):
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        df.to_csv(OUT / name, index=False)
    except PermissionError:
        log(f"  ! {name} is open in another program - kept the old copy")


def load(ds: C.Dataset, use_cache=True):
    tp = C.CACHE_DIR / f"{ds.key}__v2.parquet"
    dp = C.CACHE_DIR / f"{ds.key}__v2_diag.json"
    if use_cache and tp.exists() and dp.exists():
        log(f"{ds.key}: cache hit")
        return pd.read_parquet(tp), json.loads(dp.read_text(encoding="utf-8"))
    log(f"{ds.key}: estimating Santa Fe parameters ({ds.feed})")
    tab, diag = V2.run(ds)
    log(f"{ds.key}: {diag['states']:,} states in {diag['wall_seconds']:.0f}s, "
        f"q0 = {diag['q0']:.6g} {ds.unit}, mu_total = "
        f"{diag['mu_total_per_sec']:.4g}/s")
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tab.to_parquet(tp, index=False)
    dp.write_text(json.dumps(diag, indent=2, default=str), encoding="utf-8")
    return tab, diag


# ---------------------------------------------------------------------------
# Fact 2: diffusivity, the note's own target
# ---------------------------------------------------------------------------


def volatility_targets(ds: C.Dataset) -> tuple[pd.DataFrame, dict]:
    q = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__quotes.parquet")
    g = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__gaps.parquet")
    lo, hi = C.day_bounds_ns(ds.dates)
    step = int(round(C.MID_GRID_S * 1e9))
    grid, mid, valid = M.asof_grid(q["exch_ns"].to_numpy(), q["mid"].to_numpy(),
                                   lo, hi, step, g[["start_ns", "end_ns"]]
                                   .to_numpy(np.int64))
    seg = M.segment_ids(valid)
    log_mid = np.where(valid, np.log(np.where(valid, mid, 1.0)), np.nan)

    rows = []
    for tau in SIG_TAUS:
        k = int(round(tau * 1e9 / step))
        if k < 1 or k >= mid.size:
            continue
        r, ok = M.overlapping_returns(log_mid, valid, seg, k)
        r = r[ok]
        if r.size < 2:
            continue
        rows.append({"exchange": ds.exchange, "asset": ds.asset,
                     "tau_seconds": tau,
                     "sigma_per_sqrt_s": float(np.std(r, ddof=1) / np.sqrt(tau)),
                     "realized_var_per_s": float(np.mean(r ** 2) / tau),
                     "n_returns": int(r.size)})
    sig = pd.DataFrame(rows)

    # ACF of non-overlapping returns: the note wants "ACF of returns almost 0".
    k = int(round(ACF_TAU_S * 1e9 / step))
    a = np.arange(0, mid.size - k, k)
    b = a + k
    ok = valid[a] & valid[b] & (seg[a] == seg[b])
    r = (log_mid[b] - log_mid[a])[ok]
    r = r - r.mean()
    denom = float(np.dot(r, r))
    acf = [float(np.dot(r[:-h], r[h:]) / denom) if denom > 0 else np.nan
           for h in range(1, ACF_LAGS + 1)]
    diag = {"acf_lag1": acf[0], "acf_abs_max_lags_1_20": float(np.max(np.abs(acf))),
            "acf_n_returns": int(r.size),
            "acf_tau_s": ACF_TAU_S,
            # +-2/sqrt(n) is the usual white-noise band.
            "acf_white_noise_band": float(2.0 / np.sqrt(max(r.size, 1)))}
    return sig, {"acf": acf, **diag}


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def shape_points(tab, diag):
    """Classify the depth profile, rather than assume it has one shape.

    Bounded by the measured depth of the published window - censoring is a
    property of the window edge, so thresholding per level would also discard
    level 1, where a little flow is always unattributable because the spread
    moves under it.

    Three shapes occur across these four books and the wording has to follow
    the data:

    ``hump``          rises from the touch to a peak away from it, then falls
    ``touch_hump``    peaks at the touch, dips, then rebuilds to a far hump
    ``touch_decay``   peaks at the touch and never rebuilds
    """
    lmax = min(int(tab.level.max()),
               max(int(diag["published_window_depth_ticks"]), 1))
    t = tab[tab.level <= lmax].sort_values("level")
    v = t.Vbar_l.to_numpy()
    lv = t.level.to_numpy()
    peak_i = int(np.argmax(v))
    out = {"l_max_used": lmax, "peak_level": int(lv[peak_i]),
           "peak_Vbar": float(v[peak_i]),
           "end_level": int(lv[-1]), "end_Vbar": float(v[-1])}

    if peak_i > 0:
        # A genuine hump away from the touch.  The trough is the low point on
        # the way up, which may simply be level 1.
        tr_i = int(np.argmin(v[:peak_i + 1]))
        out.update(shape="hump", hump_level=int(lv[peak_i]),
                   hump_Vbar=float(v[peak_i]),
                   trough_level=int(lv[tr_i]), trough_Vbar=float(v[tr_i]))
        return out

    # Touch-dominated: look for a rebuild beyond the near-touch dip.
    if len(v) < 3:
        out.update(shape="touch_decay", hump_level=int(lv[0]),
                   hump_Vbar=float(v[0]), trough_level=int(lv[-1]),
                   trough_Vbar=float(v[-1]))
        return out
    tr_i = 1 + int(np.argmin(v[1:]))
    hp_i = tr_i + int(np.argmax(v[tr_i:]))
    rebuilt = v[hp_i] > 1.5 * v[tr_i] and hp_i > tr_i
    out.update(shape="touch_hump" if rebuilt else "touch_decay",
               hump_level=int(lv[hp_i]), hump_Vbar=float(v[hp_i]),
               trough_level=int(lv[tr_i]), trough_Vbar=float(v[tr_i]))
    return out


def _shape_sentence(ds, tab, diag, sp) -> str:
    """One sentence describing the profile, in whichever shape it has."""
    u = ds.unit
    h, hv = sp["hump_level"], sp["hump_Vbar"]
    t_, tv = sp["trough_level"], sp["trough_Vbar"]
    bps = h * ds.tick_size / diag["mean_mid"] * 1e4
    at_edge = h >= sp["end_level"]
    if sp["shape"] == "hump":
        base = (f"Depth rises from {tv:,.3g} {u} at level {t_} to "
                f"{hv:,.3g} at level {h} - {h * ds.tick_size:.4g} USD out, "
                f"{bps:.2f} bps")
        return (base + f", and is still rising at the window edge."
                if at_edge else
                base + f" - then falls to {sp['end_Vbar']:,.3g} by level "
                       f"{sp['end_level']}.")
    if sp["shape"] == "touch_hump":
        return (f"Depth peaks at the touch ({sp['peak_Vbar']:,.3g} {u}), thins "
                f"to {tv:,.3g} at level {t_}, then rebuilds to {hv:,.3g} at "
                f"level {h} - {h * ds.tick_size:.4g} USD out, {bps:.2f} bps - "
                f"before falling to {sp['end_Vbar']:,.3g} at level "
                f"{sp['end_level']}.")
    return (f"Depth peaks at the touch ({sp['peak_Vbar']:,.3g} {u}) and decays "
            f"from there without rebuilding, reaching {sp['end_Vbar']:,.3g} by "
            f"level {sp['end_level']}.")


def _peak(tab, diag):
    sp = shape_points(tab, diag)
    return sp["peak_level"], sp["peak_Vbar"]


def fig_fact1(ds, tab, diag, path):
    """Near-touch detail and the full profile, so the hump is visible."""
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.1, height=4.4)
    l = tab.level.to_numpy()
    v = tab.Vbar_l.to_numpy()
    sp = shape_points(tab, diag)
    ok = l <= sp["l_max_used"]
    pk, pkv = sp["peak_level"], sp["peak_Vbar"]
    hump, hv = sp["hump_level"], sp["hump_Vbar"]
    near = min(int(tab.level.max()), 25)

    ax = axes[0]
    ax.plot(l[:near], v[:near], "o-", ms=5, lw=1.9, color=ds.colour)
    ax.set_ylim(bottom=0)
    ax.set_xlim(0.5, near + 0.5)
    pl.finish(ax, title=f"Near the touch: levels 1-{near}",
              xlabel="level (ticks from mid, closest = 1)",
              ylabel=f"mean total bid+ask size ({ds.unit})",
              note=((f"Level 1 is the touch itself whenever the spread is one "
                     f"tick, which it is "
                     f"{diag['frac_time_spread_1_tick']:.0%} of the time here, "
                     f"so it carries the best-quote size."
                     if diag['frac_time_spread_1_tick'] >= 0.5 else
                     f"Level 1 is often a tick inside the spread and therefore "
                     f"empty - the spread is one tick only "
                     f"{diag['frac_time_spread_1_tick']:.0%} of the time here.")
                    + f" The right panel carries the same series out to "
                      f"L = {int(tab.level.max())}."))

    ax = axes[1]
    ax.plot(l, v, "-", lw=1.8, color=ds.colour, label="observable")
    if (~ok).any():
        ax.plot(l[~ok], v[~ok], "-", lw=1.8, color="#B5179E",
                label="beyond the published window")
    ax.axvline(hump, **pl.REFERENCE_KW)
    ax.annotate(f"hump at level {hump}", (hump, hv), xytext=(6, -2),
                textcoords="offset points", fontsize=8.5, color="#4B5563")
    if hump != pk:
        ax.annotate(f"touch: {pkv:,.3g}", (pk, pkv), xytext=(6, -2),
                    textcoords="offset points", fontsize=8.5, color=ds.colour)
    ax.set_xscale("log")
    ax.set_ylim(bottom=0)
    if (~ok).any():
        ax.legend(loc="best", fontsize=8.5, frameon=True, framealpha=0.85,
                  facecolor="white", edgecolor="none")
    pl.finish(ax, title=f"Full profile to L = {int(tab.level.max())}",
              xlabel="level (ticks from mid, log)",
              ylabel=f"mean total bid+ask size ({ds.unit})",
              note=(f"Log axis so the touch and the far book are both "
                    f"legible. {_shape_sentence(ds, tab, diag, sp)} The "
                    f"published window reaches "
                    f"{diag['published_window_depth_ticks']:.0f} ticks; levels "
                    f"beyond that are drawn in magenta and are not measured."))
    fig.suptitle(f"Fact 1 - mean order-book shape - {ds.label}", x=0.01,
                 ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def fig_params(ds, tab, diag, path):
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.1, height=4.4)
    l = tab.level.to_numpy()

    ax = axes[0]
    ax.plot(l, tab.lambda_l_per_side_per_sec, "-", lw=1.9, color=ds.colour)
    ax.set_xscale("log")
    ax.set_yscale("log")
    pl.finish(ax, title=r"$\lambda_l$  (per side)",
              xlabel="level (ticks from mid, log)",
              ylabel=r"unit orders / second (log)",
              note=(f"Limit-order arrival intensity at each level, in orders "
                    f"of size q0 per second per side. Halved from the note's "
                    f"two-sided estimator because the simulation's Lambda(t) "
                    f"carries an explicit factor 2."))

    ax = axes[1]
    ax.plot(l, tab.nu_l_per_sec, "--", lw=1.9, color="#374151")
    ax.set_xscale("log")
    ax.set_yscale("log")
    pl.finish(ax, title=r"$\nu_l$  (cancellation)",
              xlabel="level (ticks from mid, log)",
              ylabel=r"1 / (second $\cdot$ unit of size), log",
              note=(f"Cancellation intensity per unit of resting size. The "
                    f"event rate at level l is nu_l * V_l(t), so a level "
                    f"holding more is cancelled from faster in absolute terms "
                    f"even at constant nu."
                    + ("" if ds.is_l3 else
                       " On this feed executions cannot be separated reliably, "
                       "so nu is biased up by the fills it still contains.")))
    fig.suptitle(f"Model parameters - {ds.label}", x=0.01, ha="left",
                 fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def fig_fact2(ds, sig, vdiag, path):
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.1, height=4.4)

    ax = axes[0]
    ax.plot(sig.tau_seconds, sig.sigma_per_sqrt_s, "o-", ms=5.5, lw=2.0,
            color=ds.colour)
    ax.set_xscale("log")
    ax.set_ylim(bottom=0)
    lo_, hi_ = sig.sigma_per_sqrt_s.iloc[0], sig.sigma_per_sqrt_s.iloc[-1]
    pl.finish(ax, title="Variance signature plot",
              xlabel=r"sampling interval $\tau$ (s, log)",
              ylabel=r"$\sigma(\tau)$ per $\sqrt{s}$",
              note=(f"The note's fact 2. Flat means diffusive - one volatility "
                    f"for every sampling frequency. Here it runs {lo_:.3g} to "
                    f"{hi_:.3g} between {sig.tau_seconds.iloc[0]:g}s and "
                    f"{sig.tau_seconds.iloc[-1]:g}s, a factor of "
                    f"{hi_ / lo_:.2f}. A simulator matching only the plateau "
                    f"will look too predictable at sub-second horizons."))

    ax = axes[1]
    lags = np.arange(1, len(vdiag["acf"]) + 1)
    ax.bar(lags, vdiag["acf"], color=ds.colour, alpha=0.85, width=0.7)
    band = vdiag["acf_white_noise_band"]
    ax.axhline(band, **pl.REFERENCE_KW)
    ax.axhline(-band, **pl.REFERENCE_KW)
    ax.axhline(0, color="#4B5563", lw=0.9)
    pl.finish(ax, title=f"ACF of {vdiag['acf_tau_s']:g}s returns",
              xlabel="lag", ylabel="autocorrelation",
              note=(f"The note expects this near zero for a diffusive price. "
                    f"Lag 1 is {vdiag['acf_lag1']:+.4f}; the largest over 20 "
                    f"lags is {vdiag['acf_abs_max_lags_1_20']:.4f}. Dashed "
                    f"lines are the +/-2/sqrt(n) white-noise band at "
                    f"{band:.5f}, from {vdiag['acf_n_returns']:,} "
                    f"non-overlapping returns."))
    fig.suptitle(f"Fact 2 - price diffusivity - {ds.label}", x=0.01, ha="left",
                 fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def fig_fact3(ds, diag, path):
    pl.apply_style()
    tr = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__trades.parquet")
    q = tr["qty"].to_numpy(np.float64)
    q = q[np.isfinite(q) & (q > 0)]
    fig, axes = pl.new_figure(1, 2, width=5.1, height=4.4)

    ax = axes[0]
    edges = np.logspace(np.log10(q.min()), np.log10(q.max()), 60)
    ax.hist(q, bins=edges, color=ds.colour, alpha=0.85, lw=0)
    ax.set_xscale("log")
    ax.set_yscale("log")
    for v, lab, c in ((diag["median_trade_size"], "median", "#111827"),
                      (diag["mean_trade_size"], "mean", "#4B5563"),
                      (diag["q0"], "q0", "#B5179E")):
        if v > 0:
            ax.axvline(v, color=c, ls="--", lw=1.2)
            ax.annotate(f"{lab} {v:,.3g}", (v, ax.get_ylim()[1]), rotation=90,
                        xytext=(3, -4), textcoords="offset points", fontsize=7,
                        color=c, va="top")
    pl.finish(ax, title="Market-order size distribution",
              xlabel=f"size ({ds.unit}, log)", ylabel="executions (log)",
              note=(f"The note's fact 3 sanity check. {int(diag['n_market_orders']):,} "
                    f"market orders, mean {diag['mean_trade_size']:.4g} "
                    f"{ds.unit}, median {diag['median_trade_size']:.4g}. q0 is "
                    f"marked because mu is quoted in units of it."))

    ax = axes[1]
    labels = [r"$\mu$ total", r"$\mu$ per side", "raw trades/s"]
    vals = [diag["mu_total_per_sec"], diag["mu_per_side_per_sec"],
            diag["trade_rate_per_sec"]]
    ax.bar(np.arange(3), vals, color=[ds.colour, ds.colour, "#9CA3AF"],
           alpha=0.9, width=0.6)
    for i, v in enumerate(vals):
        ax.annotate(f"{v:.4g}", (i, v), xytext=(0, 3),
                    textcoords="offset points", ha="center", fontsize=8.5)
    ax.set_xticks(np.arange(3))
    ax.set_xticklabels(labels)
    ax.set_yscale("log")
    pl.finish(ax, title="Market-order rate",
              xlabel="", ylabel="orders / second (log)",
              note=("mu counts orders of size q0, so it is the traded volume "
                    "divided by q0 and by time - not the raw count of "
                    "executions, which is the grey bar. The two differ by the "
                    "ratio of the mean execution size to q0."))
    fig.suptitle(f"Fact 3 - trades - {ds.label}", x=0.01, ha="left",
                 fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.94))
    return pl.save(fig, path)


def _nu_note(tabs) -> str:
    """Describe which way nu actually runs, per dataset."""
    down, up = [], []
    for k, t in tabs.items():
        t = t.sort_values("level")
        (down if float(t.nu_l_per_sec.iloc[-1]) < float(t.nu_l_per_sec.iloc[0])
         else up).append(C.BY_KEY[k].label.split(" (")[0])
    if not up:
        return ("It falls away from the mid on all four, which is the shape "
                "the model needs to build a book that thickens with depth.")
    if not down:
        return "It rises away from the mid on all four."
    return (f"It falls away from the mid on {' and '.join(down)} - the shape "
            f"that builds a book thickening with depth - and rises on "
            f"{' and '.join(up)}, whose ticks are so fine that the levels "
            f"beyond the touch hold almost nothing and the little that "
            f"appears there is fleeting.")


def fig_compare(tabs, diags, sigs, path):
    pl.apply_style()
    keys = [k for k in C.BY_KEY if k in tabs]
    fig, axes = pl.new_figure(1, 3, width=4.6, height=4.4)

    ax = axes[0]
    for k in keys:
        ds, t = C.BY_KEY[k], tabs[k]
        ax.plot(t.level, t.Vbar_l_in_q0, "o-", ms=4.5, lw=1.8, color=ds.colour,
                label=ds.label)
    ax.set_xscale("log")
    pl.finish(ax, title=r"Fact 1: $\bar V_l / q_0$",
              xlabel="level (ticks from mid, log)", ylabel="unit orders resting",
              legend=True,
              note="In units of each market's own q0, so the four are "
                   "comparable as shapes. Each runs to its own L, set from "
                   "where that book's mass sits and how far its feed "
                   "publishes; Coinbase SOL stops at 10 because its window "
                   "does.")

    ax = axes[1]
    for k in keys:
        ds, t = C.BY_KEY[k], tabs[k]
        ax.plot(t.level, t.lambda_l_per_side_per_sec, "o-", ms=4.5, lw=1.8,
                color=ds.colour, label=ds.label)
    ax.set_xscale("log")
    ax.set_yscale("log")
    pl.finish(ax, title=r"$\lambda_l$ per side",
              xlabel="level (ticks from mid, log)", ylabel="unit orders / s (log)",
              note="Limit-order arrival intensity. Log axis: the four span "
                   "more than a decade.")

    ax = axes[2]
    for k in keys:
        ds, t = C.BY_KEY[k], tabs[k]
        ax.plot(t.level, t.nu_l_per_sec, "o-", ms=4.5, lw=1.8, color=ds.colour,
                label=ds.label)
    ax.set_xscale("log")
    ax.set_yscale("log")
    pl.finish(ax, title=r"$\nu_l$",
              xlabel="level (ticks from mid, log)",
              ylabel=r"1/(s $\cdot$ size), log",
              note=("Cancellation intensity per unit of resting size. " + _nu_note(tabs)))
    fig.suptitle("Extended Santa Fe parameters across the four datasets",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, rect=(0, 0, 1, 0.93))
    return pl.save(fig, path)


# ---------------------------------------------------------------------------


def main(use_cache: bool = True) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tabs, diags, sigs, vds = {}, {}, {}, {}
    for ds in C.DATASETS:
        tabs[ds.key], diags[ds.key] = load(ds, use_cache)
        sigs[ds.key], vds[ds.key] = volatility_targets(ds)
        diags[ds.key].update({k: v for k, v in vds[ds.key].items() if k != "acf"})
        log(f"{ds.key}: volatility targets done")

    _save(pd.concat(tabs.values(), ignore_index=True), "santafe_levels.csv")
    _save(pd.DataFrame(list(diags.values())), "santafe_scalars.csv")
    _save(pd.concat(sigs.values(), ignore_index=True), "santafe_volatility.csv")
    acf_rows = []
    for ds in C.DATASETS:
        for i, v in enumerate(vds[ds.key]["acf"], start=1):
            acf_rows.append({"exchange": ds.exchange, "asset": ds.asset,
                             "lag": i, "acf": v,
                             "tau_seconds": vds[ds.key]["acf_tau_s"]})
    _save(pd.DataFrame(acf_rows), "santafe_return_acf.csv")
    log("tables written")

    for ds in C.DATASETS:
        k = ds.key
        fig_fact1(ds, tabs[k], diags[k], OUT / f"fact1_book_shape_{k}.png")
        fig_params(ds, tabs[k], diags[k], OUT / f"params_lambda_nu_{k}.png")
        fig_fact2(ds, sigs[k], vds[k], OUT / f"fact2_volatility_{k}.png")
        fig_fact3(ds, diags[k], OUT / f"fact3_trades_{k}.png")
        log(f"{k}: figures written")
    fig_compare(tabs, diags, sigs, OUT / "compare_santafe_parameters.png")
    log("comparison figure written")

    import summarize_v2
    summarize_v2.write(tabs, diags, sigs, vds, OUT)
    log(f"markdown written: {OUT / 'santafe_v2.md'}")


if __name__ == "__main__":
    main(use_cache="--fresh" not in sys.argv)
