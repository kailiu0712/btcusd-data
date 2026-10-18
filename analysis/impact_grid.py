"""
Impact laws from single TWAP sells, measured against their counterfactual.

    python -m analysis.impact_grid [pair]

Runs (``main.py --scenario single --size-x X --duration-s T --seed S --rng split``)
in ``results/impact_grid/<pair>/seed<k>/x<X>_T<T>``: each a 30-minute
simulation with one TWAP sell starting after 5 minutes; per seed one
``--no-liquidation`` run in ``seed<k>/baseline`` is the counterfactual.  With split
random streams the two are identical until the sell starts (checked per run),
so the causal impact path is

    D(t) = -[ m_liq(t) / m0 - m_base(t) / m0 ]          (bps; positive = price pushed down)

with m0 the common mid just before the first child.  Laws (as in the real-data
analysis): completion impact I = D(1 s after the last child), x = Q / V_D; fact 7
I = Y x^delta; fact 8 duration exponent gamma and trajectory D(phi T)/I;
fact 9 decay D(z T)/I at z = t/T and at clock horizons after completion, where
the 30-minute run reaches.

Every pooled point carries a 95% t-interval over its metaorders; delta, gamma
and the ratio curves carry percentile-bootstrap intervals over metaorders.
Works on whatever cells have finished.  Writes ``results/impact_grid/<pair>/``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats as sps  # noqa: E402

from analysis.tape import PAIR_COLORS, ROOT, identical_before, load, power_fit, style  # noqa: E402

REAL_CI = ROOT.parent / "0917_vol_shape_trade" / "figures" / "time_series" / "ci_summary.csv"
PHI = np.round(np.arange(0.1, 1.0, 0.1), 2)
Z = (1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)
AFTER_S = (10, 30, 60, 120, 300, 600, 900)
PATH_GRID_S = np.arange(-60, 1501, 5)
COMPLETION_LAG_S = 1.0     # completion impact is read this long after the last child
N_BOOT = 500
RNG = np.random.default_rng(20261014)


def t_ci(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    if v.size < 2:
        return (v.mean() if v.size else np.nan, np.nan, np.nan, v.size)
    h = sps.t.ppf(0.975, v.size - 1) * v.std(ddof=1) / np.sqrt(v.size)
    return (v.mean(), v.mean() - h, v.mean() + h, v.size)


def boot(d, fn):
    vals = []
    idx = np.arange(len(d))
    for _ in range(N_BOOT):
        v = fn(d.iloc[RNG.choice(idx, idx.size)])
        if np.isfinite(v):
            vals.append(v)
    return (float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))) if len(vals) >= 20 else (np.nan, np.nan)


def measure(pair):
    base_dir = ROOT / "results" / "impact_grid" / pair
    rows, paths = [], []
    for sd in sorted(base_dir.glob("seed*")):
        if not (sd / "baseline" / "meta.json").exists():
            continue
        B = load(sd / "baseline")
        for cd in sorted(p for p in sd.glob("x*_T*") if (p / "meta.json").exists()):
            L = load(cd)
            if L.metaorders.empty or L.children.empty:
                continue
            m = L.metaorders.iloc[0]
            ch = L.children.sort_values("child")
            s = ch.time.iloc[0]
            same = identical_before(L, B, s)[0]
            m0 = (ch.pre_bid_tick.iloc[0] + ch.pre_ask_tick.iloc[0]) / 2 * L.usd_per_tick
            T = float(m.duration_s)
            stop = min(pd.Timestamp(L.meta["stop_time"]), pd.Timestamp(B.meta["stop_time"]))

            def D(times):
                times = pd.to_datetime(times)
                v = -((L.asof(times) - B.asof(times)) / m0) * 1e4
                return np.where(times <= stop, v, np.nan)

            t_end = ch.time.iloc[-1] + pd.Timedelta(seconds=COMPLETION_LAG_S)
            I = float(D([t_end])[0])
            r = dict(seed=sd.name, size_x=float(m.size_x), duration_s=T, lots=int(m.lots),
                     x=m.lots / L.meta["daily_volume_lots"], I_bps=I,
                     identical_before_sell=bool(same),
                     raw_return_bps=float(-((L.asof([t_end])[0] / m0) - 1) * 1e4))
            for phi, v in zip(PHI, D([s + pd.Timedelta(seconds=p * T) for p in PHI])):
                r[f"traj_{phi:g}"] = v
            for z, v in zip(Z, D([s + pd.Timedelta(seconds=z * T) for z in Z])):
                r[f"Dz_{z:g}"] = v
            for sec, v in zip(AFTER_S, D([t_end + pd.Timedelta(seconds=q) for q in AFTER_S])):
                r[f"Ds_{sec}"] = v
            fl = L.fills
            if len(fl):
                vwap = (fl.price * fl["size"]).sum() / fl["size"].sum()
                r["slippage_bps"] = -(vwap - m0) / m0 * 1e4
            rows.append(r)
            paths.append(dict(size_x=r["size_x"], duration_s=T,
                              path=D([s + pd.Timedelta(seconds=float(q)) for q in PATH_GRID_S])))
    return pd.DataFrame(rows), paths


def fit_delta(d):
    g = d.groupby("size_x").agg(x=("x", "mean"), I=("I_bps", "mean"))
    return power_fit(g.x, g.I)


def size_adjusted(d, delta):
    """Per duration, the least-squares n_T in I = n_T x^delta (sum I / sum x^delta).

    Averaging I / x^delta instead lets the smallest sells, whose impact is
    mostly noise, dominate once divided by a tiny x^delta."""
    dl = delta if np.isfinite(delta) else 0.5
    w = d.x ** dl
    return (d.I_bps.groupby(d.duration_s).sum() / w.groupby(d.duration_s).sum()).sort_index()


def fit_gamma(d, delta):
    g = size_adjusted(d, delta)
    return power_fit(g.index.to_numpy(float), g.to_numpy())[0]


def ratio_curve(d, cols):
    den = d.I_bps.mean()
    return [d[c].mean() / den if den != 0 else np.nan for c in cols]


def errbar(ax, x, rows, **kw):
    m, lo, hi = (np.array([r[i] for r in rows], float) for i in range(3))
    ax.errorbar(x, m, yerr=[np.clip(m - lo, 0, None), np.clip(hi - m, 0, None)], capsize=3, **kw)


def main(pair="coinbase_sol"):
    out = ROOT / "results" / "impact_grid" / pair
    d, paths = measure(pair)
    if d.empty:
        print("no finished cells yet")
        return
    d.to_csv(out / "impact_metaorders.csv", index=False)
    col = PAIR_COLORS.get(pair, "#2A78D6")
    sizes, durs = sorted(d.size_x.unique()), sorted(d.duration_s.unique())
    dcol = {T: plt.cm.plasma(i / max(len(durs) - 1, 1) * 0.85) for i, T in enumerate(durs)}
    real = {}
    if REAL_CI.exists():
        rc = pd.read_csv(REAL_CI)
        real = rc[rc.pair == pair].set_index("statistic").estimate.to_dict()

    delta, Y = fit_delta(d)
    d_ci = boot(d, lambda s: fit_delta(s)[0])
    gamma = fit_gamma(d, delta)
    g_ci = boot(d, lambda s: fit_gamma(s, fit_delta(s)[0]))

    cells = d.groupby(["size_x", "duration_s"]).agg(
        x=("x", "mean"), I_mean=("I_bps", "mean"), I_sd=("I_bps", "std"), n=("I_bps", "size"),
        slippage_mean=("slippage_bps", "mean"), raw_return_mean=("raw_return_bps", "mean")).reset_index()
    h = sps.t.ppf(0.975, (cells.n - 1).clip(lower=1)) * cells.I_sd / np.sqrt(cells.n)
    cells["I_ci_low"], cells["I_ci_high"] = cells.I_mean - h, cells.I_mean + h
    cells.to_csv(out / "impact_cells.csv", index=False)

    # ---- fact 7
    fig, ax = plt.subplots(1, 2, figsize=(14, 5))
    xs = [d[d.size_x == s].x.mean() for s in sizes]
    errbar(ax[0], xs, [t_ci(d[d.size_x == s].I_bps) for s in sizes], fmt="o", ms=6, color=col,
           label=f"all durations pooled (95% CI, n = {len(d) // max(len(sizes), 1)} per point)")
    xx = np.geomspace(min(xs), max(xs), 60)
    if np.isfinite(delta):
        ax[0].plot(xx, Y * xx ** delta, "k--", lw=1.3, label=f"fit δ = {delta:.2f} [{d_ci[0]:.2f}, {d_ci[1]:.2f}]")
    if np.isfinite(real.get("delta", np.nan)):
        anchor = np.nanmean([d[d.size_x == s].I_bps.mean() for s in sizes])
        xa = np.exp(np.mean(np.log(xs)))
        ax[0].plot(xx, anchor * (xx / xa) ** real["delta"], ":", color="#B45309", lw=2,
                   label=f"real δ = {real['delta']:.2f} (slope only, anchored at the mean)")
    for T in durs:
        g = d[d.duration_s == T]
        rows = [t_ci(g[g.size_x == s].I_bps) for s in sizes]
        m = np.array([r[0] for r in rows])
        lo, hi = np.array([r[1] for r in rows]), np.array([r[2] for r in rows])
        ax[1].plot(xs, m, "o-", ms=4, color=dcol[T], label=f"T = {T:g} s")
        ax[1].fill_between(xs, lo, hi, color=dcol[T], alpha=0.12, lw=0)
    for a in ax:
        a.set_xscale("log")
        a.set(xlabel="Q / V_D (sell size / daily volume)", ylabel="causal completion impact (bps)")
        a.axhline(0, color="#999", lw=0.7)
        style(a)
        a.legend(frameon=False, fontsize=8)
    ax[0].set_title("Fact 7 - impact vs size", loc="left")
    ax[1].set_title("by duration (bands: 95% CI over seeds)", loc="left")
    fig.suptitle(f"{pair} · single TWAP sells vs their no-liquidation counterfactual · "
                 f"{len(d)} metaorders, {d.seed.nunique()} seeds", x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out / "impact_vs_size.png", dpi=130)
    plt.close(fig)

    # ---- fact 8
    fig, ax = plt.subplots(1, 2, figsize=(14, 5))
    nT = size_adjusted(d, delta)
    rows = []
    for T in durs:
        lo, hi = boot(d, lambda s, TT=T: size_adjusted(s, delta).get(TT, np.nan))
        rows.append((nT[T], lo, hi))
    errbar(ax[0], durs, rows, fmt="o-", ms=6, color=col,
           label=f"γ = {gamma:.2f} [{g_ci[0]:.2f}, {g_ci[1]:.2f}]" +
                 (f"; real γ = {real['gamma']:.2f}" if "gamma" in real else ""))
    ax[0].set_xscale("log")
    ax[0].set(xlabel="execution duration T (s)", ylabel="n_T in I = n_T (Q / V_D)^δ")
    ax[0].set_title("Fact 8 - size-adjusted impact vs duration (bootstrap 95% CI)", loc="left")
    tr = d[d.lots >= 5]
    cols = [f"traj_{p:g}" for p in PHI]
    rows = []
    for i, c in enumerate(cols):
        lo, hi = boot(tr, lambda s, cc=c: s[cc].mean() / s.I_bps.mean() if s.I_bps.mean() else np.nan)
        rows.append((ratio_curve(tr, [c])[0], lo, hi))
    errbar(ax[1], PHI, rows, fmt="o-", ms=5, color=col, label="simulated (bootstrap 95% CI)")
    if real:
        ax[1].plot([0.25, 0.5, 0.75], [real.get(f"traj_{p:g}_over_1", np.nan) for p in (0.25, 0.5, 0.75)],
                   "s", color="#B45309", ms=8, label="real (proxy metaorders)")
    f = np.linspace(0, 1, 50)
    ax[1].plot(f, f, ":", color="#888", label="linear")
    ax[1].plot(f, np.sqrt(f), "--", color="#888", label="square root")
    ax[1].set(xlabel="fraction of the duration elapsed φ", ylabel="D(φT) / I")
    ax[1].set_title(f"Fact 8 - trajectory ({len(tr)} sells of ≥ 5 orders)", loc="left")
    for a in ax:
        style(a)
        a.legend(frameon=False, fontsize=8)
    fig.suptitle(f"{pair} · single TWAP sells vs counterfactual", x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out / "impact_vs_duration.png", dpi=130)
    plt.close(fig)

    # ---- fact 9
    fig, ax = plt.subplots(1, 2, figsize=(14, 5))
    rows = []
    for z in Z:
        c = f"Dz_{z:g}"
        sub = d[np.isfinite(d[c])]
        lo, hi = boot(sub, lambda s, cc=c: s[cc].mean() / s.I_bps.mean() if s.I_bps.mean() else np.nan)
        rows.append((ratio_curve(sub, [c])[0] if len(sub) else np.nan, lo, hi))
    errbar(ax[0], Z, rows, fmt="o-", ms=5, color=col, label="simulated (bootstrap 95% CI)")
    if real:
        ax[0].plot((1.5, 2, 3), [real.get(f"I_z{z:g}_over_I1", np.nan) for z in (1.5, 2.0, 3.0)],
                   "s", color="#B45309", ms=8, label="real (proxy metaorders)")
    ax[0].axhline(1, color="#888", lw=0.8)
    ax[0].set(xlabel="z = t / T", ylabel="D(zT) / I")
    ax[0].set_title("Fact 9 - decay (where the 30 min run reaches)", loc="left")
    rows = [(1.0, 1.0, 1.0)]
    for q in AFTER_S:
        c = f"Ds_{q}"
        sub = d[np.isfinite(d[c])]
        lo, hi = boot(sub, lambda s, cc=c: s[cc].mean() / s.I_bps.mean() if s.I_bps.mean() else np.nan)
        rows.append((ratio_curve(sub, [c])[0] if len(sub) else np.nan, lo, hi))
    errbar(ax[1], (0,) + AFTER_S, rows, fmt="o-", ms=5, color=col, label="simulated (bootstrap 95% CI)")
    ax[1].axhline(1, color="#888", lw=0.8)
    ax[1].axhline(0, color="#888", lw=0.8)
    ax[1].set(xlabel="seconds after completion", ylabel="D / I")
    ax[1].set_title("Fact 9 - decay in clock time", loc="left")
    for a in ax:
        style(a)
        a.legend(frameon=False, fontsize=8)
    fig.suptitle(f"{pair} · single TWAP sells vs counterfactual", x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out / "impact_decay.png", dpi=130)
    plt.close(fig)

    # ---- mean causal impact paths
    fig, axes = plt.subplots(1, len(durs), figsize=(4.2 * len(durs), 4.4), sharey=True, squeeze=False)
    for ax, T in zip(axes[0], durs):
        for i, sx in enumerate(sizes):
            P = np.vstack([p["path"] for p in paths if p["duration_s"] == T and p["size_x"] == sx] or
                          [np.full(PATH_GRID_S.size, np.nan)])
            m = np.nanmean(P, axis=0)
            c = plt.cm.viridis(i / max(len(sizes) - 1, 1))
            ax.plot(PATH_GRID_S / 60, m, color=c, lw=1.1, label=f"x = {sx:g}")
            if P.shape[0] > 1:
                se = np.nanstd(P, axis=0, ddof=1) / np.sqrt(P.shape[0])
                hh = sps.t.ppf(0.975, P.shape[0] - 1) * se
                ax.fill_between(PATH_GRID_S / 60, m - hh, m + hh, color=c, alpha=0.10, lw=0)
        ax.axvspan(0, T / 60, color="#B5179E", alpha=0.08, lw=0)
        ax.axhline(0, color="#999", lw=0.7)
        ax.set_title(f"T = {T:g} s", loc="left")
        ax.set_xlabel("minutes from the first child")
        style(ax)
    axes[0, 0].set_ylabel("causal impact D(t) (bps)")
    axes[0, -1].legend(frameon=False, fontsize=7)
    fig.suptitle(f"{pair} · mean causal impact path (liquidation − counterfactual), 95% CI bands over seeds",
                 x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(out / "impact_paths.png", dpi=130)
    plt.close(fig)

    summ = dict(pair=pair, metaorders=len(d), seeds=d.seed.nunique(),
                identical_before_sell_share=float(d.identical_before_sell.mean()),
                delta=delta, delta_ci_low=d_ci[0], delta_ci_high=d_ci[1],
                gamma=gamma, gamma_ci_low=g_ci[0], gamma_ci_high=g_ci[1],
                real_delta=real.get("delta", np.nan), real_gamma=real.get("gamma", np.nan))
    pd.DataFrame([summ]).to_csv(out / "impact_laws_summary.csv", index=False)
    print(pd.Series(summ).to_string())


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "coinbase_sol")
