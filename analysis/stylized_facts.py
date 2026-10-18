"""
Stylized facts of a background run (no liquidation) against the real data.

    python -m analysis.stylized_facts [run_dir] [pair]

``run_dir`` (default ``results/stylized_facts_24h/<pair>``) holds a run of
``tools/run_sim.py --scenario none``.  Everything simulated is read from the
exchange's message tape (``analysis.tape.load`` replays it into the book);
the real side comes from ``inputs/`` (``tools/make_inputs.py``): the
calibrated book shape, the real ACFs, per-day volatility and spread
distribution, and the real mid (``ref_mid_<pair>.csv``).

Writes into ``run_dir`` the table set of simulator-SantaFe's
``results/archive/stylized_facts_24h/<pair>``:

    mid_1s.csv               simulated mid once a second
    acf.csv                  ACF of 1 s mid log returns and of their absolute values, lags 1-60 s
    spread_distribution.csv  share of time at each spread (ticks), time-weighted over book states
    book_shape.csv           mean total (bid + ask) resting size per level, level = ticks
                             from the mid as in the calibration: max(1, (|2p - b - a| + 1) // 2)
    daily_volatility.csv     realized volatility of 5-min mid log returns per simulated day,
                             scaled to 24 h
    stats.json               headline numbers, simulated vs real
    *.png                    one figure per table, plus price_evolution.png
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from numba import njit  # noqa: E402

from analysis.tape import ROOT, load, style  # noqa: E402

REF_T0 = np.datetime64("2026-08-24T00:00:00", "us")   # t_s = 0 of inputs/ref_mid_<pair>.csv
MAX_LAG = 60
RV_STEP_S = 300
REAL, SIM = "#DD6B06", "#2A78D6"
REAL_SHADES = ("#DD6B06", "#EDA66A", "#F5CBA3")


@njit(cache=True)
def _shape(typ, size, k, side, n, snap_at, levels):
    """Replay the tape; after event snap_at[j], add the lots per level (ticks from
    the mid) of both sides.  Also counts submissions placed more than ``levels``
    ticks from the mid of the book they arrived at."""
    bid = np.zeros(n, np.int64)
    ask = np.zeros(n, np.int64)
    acc = np.zeros(levels, np.float64)
    used, outside = 0, 0
    best_b, best_a, j, m = -1, n, 0, snap_at.size
    while j < m and snap_at[j] < 0:
        j += 1
    for i in range(typ.size):
        if typ[i] == 1 and best_b >= 0 and best_a < n:
            d = max(1, (abs(2 * k[i] - best_b - best_a) + 1) // 2)
            if d > levels:
                outside += 1
        s = size[i] if typ[i] == 1 else -size[i]
        if side[i] == 1:
            bid[k[i]] += s
            if s > 0 and k[i] > best_b:
                best_b = k[i]
            while best_b >= 0 and bid[best_b] == 0:
                best_b -= 1
        else:
            ask[k[i]] += s
            if s > 0 and k[i] < best_a:
                best_a = k[i]
            while best_a < n and ask[best_a] == 0:
                best_a += 1
        while j < m and snap_at[j] == i:
            j += 1
            if best_b < 0 or best_a >= n:
                continue
            used += 1
            p = best_b
            while p >= 0:
                d = max(1, (best_b + best_a - 2 * p + 1) // 2)
                if d > levels:
                    break
                acc[d - 1] += bid[p]
                p -= 1
            p = best_a
            while p < n:
                d = max(1, (2 * p - best_b - best_a + 1) // 2)
                if d > levels:
                    break
                acc[d - 1] += ask[p]
                p += 1
    return acc, used, outside


def acf(x, max_lag=MAX_LAG):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)] - np.nanmean(x)
    c0 = np.dot(x, x) / x.size
    return np.array([np.dot(x[:-k], x[k:]) / x.size / c0 for k in range(1, max_lag + 1)])


def header(fig, title, sub):
    fig.text(0.012, 0.965, title, fontsize=15, va="top")
    fig.text(0.012, 0.91, sub, fontsize=10, color="#555", va="top")
    fig.subplots_adjust(top=0.8, left=0.08, right=0.985, bottom=0.11)


def main(run_dir=None, pair="coinbase_sol"):
    d = Path(run_dir) if run_dir else ROOT / "results" / "stylized_facts_24h" / pair
    inp = ROOT / "inputs"
    R = load(d)
    meta = R.meta
    params = pd.read_csv(inp / "params.csv").set_index("pair").loc[pair]
    levels = int(meta.get("depth_ticks", params.depth_ticks))
    start = np.datetime64(meta["start_time"], "us")
    stop = np.datetime64(meta["stop_time"], "us")
    dur_s = float((stop - start) / np.timedelta64(1, "s"))
    model = meta.get("model", "santa_fe")
    sub0 = f"{pair} · {model} · simulated {dur_s / 3600:g} h (seed {meta['seed']})."

    # ---- mid once a second
    grid = start + np.arange(0, int(dur_s) + 1) * np.timedelta64(1, "s")
    mid = pd.Series(R.asof(grid)).ffill().fillna(meta["init_price"]).to_numpy()
    t_s = np.arange(mid.size, dtype=float)
    pd.DataFrame({"t_s": t_s, "mid": mid}).to_csv(d / "mid_1s.csv", index=False)
    r = np.diff(np.log(mid))
    band = 2 / np.sqrt(r.size)

    # ---- ACFs
    acf_real = pd.read_csv(inp / f"real_acf_{pair}.csv").set_index("lag_s").reindex(range(1, MAX_LAG + 1))
    A = pd.DataFrame({"lag_s": range(1, MAX_LAG + 1),
                      "acf_return_real": acf_real.acf_return.to_numpy(),
                      "acf_return_sim": acf(r),
                      "acf_abs_return_real": acf_real.acf_abs_return.to_numpy(),
                      "acf_abs_return_sim": acf(np.abs(r))})
    A.to_csv(d / "acf.csv", index=False)
    for kind, name, title in (("return", "return_acf", "Return ACF"),
                              ("abs_return", "abs_return_acf", "Absolute-return ACF")):
        fig, ax = plt.subplots(figsize=(10, 5.76))
        ax.axhspan(-band, band, color="#9aa0a6", alpha=0.22, lw=0)
        ax.axhline(0, color="#888", lw=0.8)
        ax.plot(A.lag_s, A[f"acf_{kind}_real"], "o-", ms=3.5, lw=1.3, color=REAL, label="real")
        ax.plot(A.lag_s, A[f"acf_{kind}_sim"], "o-", ms=3.5, lw=1.3, color=SIM, label="simulated")
        ax.set(xlabel="lag (s)", ylabel="autocorrelation")
        style(ax)
        ax.legend(frameon=False)
        header(fig, title, sub0 + " 1 s mid log returns; shaded: ±2/√n for the simulated series.")
        fig.savefig(d / f"{name}.png", dpi=125)
        plt.close(fig)

    # ---- spread, time-weighted over book states inside the run
    t_us = R.t.astype(np.int64)
    edges = np.clip(np.r_[t_us, stop.astype(np.int64)], start.astype(np.int64), stop.astype(np.int64))
    w = np.diff(edges).astype(float)
    spr = R.spread_ticks
    ok = np.isfinite(spr) & (w > 0)
    one_side_empty = float(w[~np.isfinite(spr)].sum() / w.sum())
    sim_share = pd.Series(w[ok]).groupby(spr[ok].astype(int)).sum()
    sim_share /= sim_share.sum()
    real_sp = pd.read_csv(inp / f"real_spread_{pair}.csv").set_index("spread_ticks").time_share
    top = int(max(sim_share.index.max(), real_sp.index.max()))
    S = pd.DataFrame({"spread_ticks": range(0, top + 1)})
    S["time_share_real"] = real_sp.reindex(S.spread_ticks).fillna(0).to_numpy()
    S["time_share_sim"] = sim_share.reindex(S.spread_ticks).fillna(0).to_numpy()
    S.to_csv(d / "spread_distribution.csv", index=False)
    mean_real = float((S.spread_ticks * S.time_share_real).sum())
    mean_sim = float((S.spread_ticks * S.time_share_sim).sum())
    shown = int(max(np.argmax(S.time_share_real.cumsum().to_numpy() >= 0.995),
                    np.argmax(S.time_share_sim.cumsum().to_numpy() >= 0.995), 4))
    fig, ax = plt.subplots(figsize=(10, 5.76))
    s = S[(S.spread_ticks >= 1) & (S.spread_ticks <= shown)]
    ax.bar(s.spread_ticks - 0.2, s.time_share_real, 0.4, color=REAL, label=f"real (mean {mean_real:.2f})")
    ax.bar(s.spread_ticks + 0.2, s.time_share_sim, 0.4, color=SIM, label=f"simulated (mean {mean_sim:.2f})")
    ax.set(xlabel="spread (ticks)", ylabel="share of time", ylim=(0, 1))
    ax.set_xticks(range(1, shown + 1))
    ax.set_title(f"shown: spreads up to {shown} ticks (≥ 99.5% of time for both)"
                 + (f"; one side empty {one_side_empty:.1%} of the simulated time" if one_side_empty > 0 else ""),
                 loc="left", fontsize=9.5, color="#555")
    style(ax)
    ax.legend(frameon=False)
    header(fig, "Spread distribution", sub0 + " Share of time at each spread (ticks).")
    fig.savefig(d / "spread_distribution.png", dpi=125)
    plt.close(fig)

    # ---- book shape, once a second
    tape = R.tape
    ticks = np.round(tape[:, 4] / (10_000 * meta["tick_size"])).astype(np.int64)
    lo = int(ticks.min()) - 1
    n = int(ticks.max()) - lo + 2
    snap_at = np.searchsorted(tape[:, 0], grid.astype(np.int64), side="right") - 1
    acc, used, outside = _shape(tape[:, 1], tape[:, 3], ticks - lo, tape[:, 5], n, snap_at, levels)
    rates = pd.read_csv(inp / f"rates_{pair}.csv").set_index("level").reindex(range(1, levels + 1))
    B = pd.DataFrame({"level": range(1, levels + 1), "Vbar_real": rates.Vbar.to_numpy(),
                      "Vbar_sim": acc / max(used, 1) * meta["lot_size"]})
    B.to_csv(d / "book_shape.csv", index=False)
    fig, ax = plt.subplots(figsize=(10, 5.76))
    ax.plot(B.level, B.Vbar_real, color=REAL, lw=1.8, label="real")
    ax.plot(B.level, B.Vbar_sim, color=SIM, lw=1.8, label="simulated")
    ax.set(xlabel="level l (ticks from mid)", ylabel="mean resting size (SOL)")
    ax.set_ylim(bottom=0)
    style(ax)
    ax.legend(frameon=False)
    header(fig, "Mean book shape V̄_l", sub0 + " Total bid + ask resting size; level = ticks from the mid.")
    fig.savefig(d / "book_shape.png", dpi=125)
    plt.close(fig)

    # ---- daily volatility (5-min RV, scaled to 24 h)
    rows = []
    m5 = mid[::RV_STEP_S]
    r5 = np.diff(np.log(m5))
    day_of = (np.arange(r5.size) * RV_STEP_S // 86400).astype(int)
    for k in np.unique(day_of):
        rk = r5[day_of == k]
        hours = rk.size * RV_STEP_S / 3600
        rv = float(np.sqrt(np.sum(rk ** 2)))
        rows.append({"day": int(k) + 1, "hours_covered": hours, "rv_raw": rv,
                     "daily_vol": rv * np.sqrt(24 / hours)})
    V = pd.DataFrame(rows)
    V.to_csv(d / "daily_volatility.csv", index=False)
    real_days = pd.read_csv(inp / f"real_daily_vol_{pair}.csv")
    real_avg = float(params.daily_vol)
    fig, ax = plt.subplots(figsize=(10, 5.76))
    labels = [f"real\n{x}" for x in real_days.date] + [f"sim\nday {x}" for x in V.day]
    vals = list(real_days.rv_300s_24h_scaled * 100) + list(V.daily_vol * 100)
    cols = [REAL] * len(real_days) + [SIM] * len(V)
    bars = ax.bar(range(len(vals)), vals, 0.6, color=cols)
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.05, f"{v:.2f}%", ha="center", va="bottom", fontsize=10)
    ax.axhline(real_avg * 100, color=REAL, ls="--", lw=1.3, label=f"real 3-day average {real_avg:.2%}")
    ax.set_xticks(range(len(vals)), labels)
    ax.set_ylabel("% per day")
    ax.set_ylim(0, max(vals + [real_avg * 100]) * 1.2)
    style(ax)
    ax.legend(frameon=False, loc="upper left")
    header(fig, "Daily volatility", sub0 + " Realized volatility of 5-minute mid log returns, scaled to 24 h.")
    fig.savefig(d / "daily_volatility.png", dpi=125)
    plt.close(fig)

    # ---- price evolution: real 24 h paths from the run's start clock time, rebased
    ref = pd.read_csv(inp / f"ref_mid_{pair}.csv")
    ref_us = REF_T0.astype(np.int64) + np.round(ref.t_s.to_numpy() * 1e6).astype(np.int64)
    fig, ax = plt.subplots(figsize=(10, 5.76))
    track = {}
    for k, c in enumerate(REAL_SHADES):
        g0 = start + np.timedelta64(k * 86400, "s")
        g = g0 + np.arange(0, int(dur_s) + 1) * np.timedelta64(1, "s")
        g = g[g.astype(np.int64) <= ref_us[-1]]
        if g.size < 2:
            continue
        i = np.searchsorted(ref_us, g.astype(np.int64), side="right") - 1
        path = ref.mid.to_numpy()[np.clip(i, 0, None)]
        if k == 0:
            track["ref"] = path
        lbl = f"real day {k + 1} (from {str(g0)[:16].replace('T', ' ')})"
        if k == 0 and "oracle" in meta:
            lbl += " = the oracle"
        ax.plot(np.arange(g.size) / 3600, path * mid[0] / path[0], color=c, lw=0.9, label=lbl)
    ax.plot(t_s / 3600, mid, color=SIM, lw=1.1, label="simulated")
    ax.set(xlabel="hours", ylabel="USD")
    style(ax)
    ax.legend(frameon=False, fontsize=9)
    header(fig, "Mid price", sub0 + " Real: the path from the same clock time on each day, "
                                    "rebased to the simulated open.")
    fig.savefig(d / "price_evolution.png", dpi=125)
    plt.close(fig)

    # ---- headline numbers
    ex = tape[:, 1] == 4
    new_mo = ex & ~(np.r_[False, ex[:-1]] & (np.r_[-1, tape[:-1, 0]] == tape[:, 0]))
    real_p1 = float(real_sp.get(1, np.nan))
    st = {
        "pair": pair, "model": model, "duration_s": dur_s, "events": int(len(tape)),
        "events_outside_tick_window": int(outside), "book_observations": int(used),
        "mean_spread_ticks_sim": mean_sim, "mean_spread_ticks_real": mean_real,
        "p_spread_1_tick_sim": float(S.time_share_sim.iloc[1]), "p_spread_1_tick_real": real_p1,
        "share_time_one_side_empty_sim": one_side_empty,
        "daily_vol_sim": float(V.daily_vol.mean()), "daily_vol_real_3day": real_avg,
        "market_orders_per_s_sim": float(new_mo.sum() / dur_s),
        "market_orders_per_s_target": 2 * float(meta["trade_rate"]),
        "acf_return_lag1_sim": float(A.acf_return_sim.iloc[0]),
        "acf_return_lag1_real": float(A.acf_return_real.iloc[0]),
        "acf_abs_return_lag1_sim": float(A.acf_abs_return_sim.iloc[0]),
        "acf_abs_return_lag1_real": float(A.acf_abs_return_real.iloc[0]),
        "acf_band_sim": band,
        "price_change_sim_pct": float((mid[-1] / mid[0] - 1) * 100),
    }
    if "ref" in track:   # how closely the simulated mid follows the real path of the same clock time
        p = track["ref"]
        n_ = min(p.size, mid.size)
        st["mean_abs_mid_minus_real_ticks"] = float(np.mean(np.abs(mid[:n_] - p[:n_])) / R.usd_per_tick)
        r1, rr = np.diff(np.log(mid[:n_:60])), np.diff(np.log(p[:n_:60]))
        st["corr_1min_returns_sim_vs_real"] = float(np.corrcoef(r1, rr)[0, 1])
        st["price_change_real_same_window_pct"] = float((p[n_ - 1] / p[0] - 1) * 100)
    for key in ("mm_inventory", "mm_mtm_pnl", "taker_inventory", "taker_mtm_pnl"):
        if key in meta:
            st[key] = meta[key]
    (d / "stats.json").write_text(json.dumps(st, indent=2))
    print(pd.Series(st).to_string())


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None, sys.argv[2] if len(sys.argv) > 2 else "coinbase_sol")
