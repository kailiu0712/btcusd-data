"""
Stress definition, from Kraken's own state.

The module never labels a period stressed because a calendar or a news story
says so, and never because of what happened *after* a shock.  Every input is
measured strictly before the aggressive order it describes:

    sigma_60s   realised volatility of the one-second mid over the previous
                60 seconds, bps
    |r_60s|     absolute 60-second mid return, bps
    s_t         quoted spread at t-, bps                      (pre-trade tape)
    D_5bps,t    visible bid depth within 5 bps at t-, BTC     (pre-trade tape)
    |OFI_10s|   absolute cumulative order-flow imbalance over the previous
                10 seconds, BTC

Two labellings are produced, both with thresholds taken over the **whole**
Jul 5 - Aug 5 candidate sample rather than within any sub-period:

*Binary.*  Stressed when at least two of {sigma > Q80, spread > Q80,
depth < Q20} hold, normal when none hold, intermediate otherwise.  The
intermediate group is reported, never silently folded into one of the others.

*Continuous.*  S = z(log sigma) + z(log spread) - z(log depth); the bottom half
is normal, the top 20% stress, the top 10% (a subset of it) extreme.

The calendar weeks and the external event days are treated as **hypotheses to
test**, not as labels: the module reports where Kraken's own state actually
places those timestamps.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import plotting as pl

from . import pass1_sample as p1
from . import rpconfig as rc
from . import rpingest as rg
from . import secgrid as sg

CANDIDATES = rc.CACHE_DIR / "full" / "candidates.parquet"
DIAG_CSV = rc.RESULTS_DIR / "stress_definition_diagnostics.csv"

COVARIATES = ("vol_60s_bps", "abs_ret_60s_bps", "spread_ticks",
              "depth_bid_5bps", "abs_ofi_10s_btc")

TRADE_COLUMNS = [
    "recv_ns", "exch_ns", "sign", "n_fills", "qty", "notional", "vwap",
    "p_first", "p_last", "bid", "ask", "bid_qty", "ask_qty", "spread_bps",
    "mid", "n_lvl_bid", "n_lvl_ask", "pk_since_snap",
    "depth_bid_1bps", "depth_bid_2bps", "depth_bid_5bps", "depth_bid_10bps",
    "depth_ask_1bps", "depth_ask_2bps", "depth_ask_5bps", "depth_ask_10bps",
]


# ---------------------------------------------------------------------------
# Candidate construction
# ---------------------------------------------------------------------------


def _segment_bounds() -> list[tuple[int, int]]:
    """Measurable exchange-time range of each segment.

    Excludes the cold-start warm-up at the front and the last
    ``MAX_HORIZON_S`` at the back, so every candidate has a full recovery
    window inside the same contiguously reconstructed stretch of feed.
    """
    segments, _ = rg.discover_segments(verbose=False)
    return [(s.measure_from_ns, s.end_ns - int(rc.MAX_HORIZON_S * 1e9))
            for s in segments]


def build_candidates(cfg) -> pd.DataFrame:
    """Every aggressive order with its pre-trade market-state covariates."""
    trades = p1.read_trades(TRADE_COLUMNS)

    if sg.exists():
        grid = sg.load()
    else:
        print("  building the one-second grid from the quote tape ...")
        quotes = p1.read_quotes()
        grid = sg.build(quotes, cfg.TICK_SIZE)
        sg.save(grid)
        del quotes

    sec0 = int(grid["sec0"])
    mid, covered = sg.mid_series(grid)
    vol_bps, ret_bps, n_ret = sg.rolling_vol_and_return(
        mid, covered, int(rc.VOL_WINDOW_S))
    ofi_sum = sg.rolling_sum(grid["values"][:, sg.SG_OFI], int(rc.OFI_WINDOW_S))

    sec = (trades["exch_ns"].to_numpy(np.int64) // 1_000_000_000) - sec0
    n_sec = len(mid)
    inside = (sec >= 0) & (sec < n_sec)
    idx = np.clip(sec, 0, n_sec - 1)

    df = trades.copy()
    df["vol_60s_bps"] = np.where(inside, vol_bps[idx], np.nan)
    df["ret_60s_bps"] = np.where(inside, ret_bps[idx], np.nan)
    df["abs_ret_60s_bps"] = np.abs(df["ret_60s_bps"])
    df["abs_ofi_10s_btc"] = np.where(inside, np.abs(ofi_sum[idx]), np.nan)
    df["n_ret_60s"] = np.where(inside, n_ret[idx], 0.0)

    ts = pd.to_datetime(df["exch_ns"], unit="ns", utc=True)
    df["date"] = ts.dt.strftime("%Y-%m-%d")
    df["hour"] = ts.dt.hour.astype(np.int16)

    bounds = _segment_bounds()
    e = df["exch_ns"].to_numpy(np.int64)
    in_window = np.zeros(len(df), dtype=bool)
    seg_id = np.full(len(df), -1, dtype=np.int16)
    for i, (lo, hi) in enumerate(bounds):
        m = (e >= lo) & (e < hi)
        in_window |= m
        seg_id[m] = i
    df["segment"] = seg_id
    df["q_over_d5"] = df["qty"] / df["depth_bid_5bps"].replace(0.0, np.nan)

    # The spread has to be measured in ticks, not in bps.  Kraken's tick is a
    # fixed 0.1 USD, so one tick is 0.0150 bps at a 66,900 mid and 0.0163 bps
    # at 61,300 - and the book is exactly one tick wide for 89% of candidate
    # sells.  A threshold taken on the bps spread therefore lands *inside* the
    # one-tick band and ends up flagging low prices rather than wide spreads:
    # measured that way, 44% of the "wide spread" flags were one-tick books.
    # Ticks remove the price level from the measurement entirely.
    df["spread_ticks"] = np.rint(
        df["spread_bps"].to_numpy(np.float64) / 1e4
        * df["mid"].to_numpy(np.float64) / rc.TICK_SIZE)

    # Per-day feed-integrity gate: see DATA_QUALITY_MIN_AGREEMENT.
    agree = np.where(df["sign"].to_numpy() > 0,
                     df["p_first"].to_numpy() >= df["ask"].to_numpy() - 1e-9,
                     df["p_first"].to_numpy() <= df["bid"].to_numpy() + 1e-9)
    df["aggressor_side_agrees"] = agree
    by_day = df.loc[in_window].groupby("date")["aggressor_side_agrees"].mean()
    df["day_agreement"] = df["date"].map(by_day)
    day_ok = df["day_agreement"].to_numpy() >= rc.DATA_QUALITY_MIN_AGREEMENT

    usable = (in_window & day_ok
              & np.isfinite(df["vol_60s_bps"].to_numpy())
              & np.isfinite(df["abs_ofi_10s_btc"].to_numpy())
              & (df["depth_bid_5bps"].to_numpy() > 0)
              & (df["spread_bps"].to_numpy() > 0))
    df["candidate"] = usable

    dropped = sorted(by_day.index[by_day < rc.DATA_QUALITY_MIN_AGREEMENT])
    if dropped:
        print(f"  data-quality gate drops {len(dropped)} day(s) "
              f"(aggressor-side agreement below "
              f"{rc.DATA_QUALITY_MIN_AGREEMENT:.2f}): "
              + ", ".join(f"{d} ({by_day[d]:.3f})" for d in dropped))
    return df


# ---------------------------------------------------------------------------
# Labelling
# ---------------------------------------------------------------------------


def _z(x: np.ndarray) -> np.ndarray:
    m = np.nanmean(x)
    s = np.nanstd(x)
    return (x - m) / s if s > 0 else np.zeros_like(x)


def label(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Attach both stress labellings, with thresholds from the full sample."""
    sells = df["candidate"].to_numpy() & (df["sign"].to_numpy() < 0)
    pop = df.loc[sells]

    thr = {
        "vol_q80": float(np.nanquantile(pop["vol_60s_bps"], rc.VOL_Q)),
        "spread_ticks_q80": float(np.nanquantile(pop["spread_ticks"], rc.SPREAD_Q)),
        "depth_q20": float(np.nanquantile(pop["depth_bid_5bps"], rc.DEPTH_Q)),
        "abs_ret_q80": float(np.nanquantile(pop["abs_ret_60s_bps"], rc.VOL_Q)),
        "abs_ofi_q80": float(np.nanquantile(pop["abs_ofi_10s_btc"], rc.VOL_Q)),
        # Kept for reference, and to document why it is not the one used.
        "spread_bps_q80_unused": float(np.nanquantile(pop["spread_bps"], rc.SPREAD_Q)),
        "share_spread_at_one_tick": float((pop["spread_ticks"] <= 1).mean()),
    }

    hot_vol = df["vol_60s_bps"].to_numpy() > thr["vol_q80"]
    hot_spread = df["spread_ticks"].to_numpy() > thr["spread_ticks_q80"]
    thin = df["depth_bid_5bps"].to_numpy() < thr["depth_q20"]
    # The spread is discrete and sits on its floor for most candidates, so an
    # exact 80/20 split is unattainable; the realised share is recorded rather
    # than forced.
    thr["realised_share_spread_condition"] = float(
        hot_spread[df["candidate"].to_numpy() & (df["sign"].to_numpy() < 0)].mean())
    n_cond = hot_vol.astype(int) + hot_spread.astype(int) + thin.astype(int)

    regime = np.full(len(df), "unclassified", dtype=object)
    regime[n_cond == 0] = "normal"
    regime[(n_cond == 1)] = "intermediate"
    regime[n_cond >= rc.STRESS_MIN_CONDITIONS] = "stressed"
    regime[~df["candidate"].to_numpy()] = "unclassified"
    df["n_stress_conditions"] = n_cond
    df["cond_vol"] = hot_vol
    df["cond_spread"] = hot_spread
    df["cond_depth"] = thin
    df["regime"] = regime

    # Continuous score, standardised on the candidate sell population.
    def _zs(col):
        v = np.log(np.clip(df[col].to_numpy(np.float64), 1e-12, None))
        ref = np.log(np.clip(pop[col].to_numpy(np.float64), 1e-12, None))
        m, s = np.nanmean(ref), np.nanstd(ref)
        return (v - m) / s if s > 0 else np.zeros_like(v)

    # Same reasoning for the continuous score: log spread in bps is 89% one
    # value plus price-level noise, so the tick count is what carries signal.
    score = _zs("vol_60s_bps") + _zs("spread_ticks") - _zs("depth_bid_5bps")
    df["stress_score"] = np.where(df["candidate"], score, np.nan)

    s_pop = df.loc[sells, "stress_score"].to_numpy()
    cuts = {
        "score_q50": float(np.nanquantile(s_pop, rc.SCORE_NORMAL_MAX_Q)),
        "score_q80": float(np.nanquantile(s_pop, rc.SCORE_STRESS_MIN_Q)),
        "score_q90": float(np.nanquantile(s_pop, rc.SCORE_EXTREME_MIN_Q)),
    }
    thr.update(cuts)

    band = np.full(len(df), "score_middle", dtype=object)
    band[df["stress_score"].to_numpy() <= cuts["score_q50"]] = "score_normal"
    band[df["stress_score"].to_numpy() >= cuts["score_q80"]] = "score_stress"
    band[~df["candidate"].to_numpy()] = "unclassified"
    df["score_band"] = band
    df["score_extreme"] = (df["stress_score"].to_numpy() >= cuts["score_q90"]) & df["candidate"]
    return df, thr


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


def _rows_thresholds(thr: dict) -> list[dict]:
    return [{"block": "threshold", "key": k, "metric": "value", "value": v}
            for k, v in thr.items()]


def _rows_counts(sells: pd.DataFrame) -> list[dict]:
    out = []
    n = len(sells)
    out.append({"block": "population", "key": "candidate_sells",
                "metric": "count", "value": float(n)})
    for name, series in (("regime", sells["regime"]),
                         ("score_band", sells["score_band"])):
        vc = series.value_counts()
        for k, v in vc.items():
            out.append({"block": f"count_{name}", "key": str(k),
                        "metric": "count", "value": float(v)})
            out.append({"block": f"share_{name}", "key": str(k),
                        "metric": "share", "value": float(v) / n})
    out.append({"block": "count_score_band", "key": "score_extreme",
                "metric": "count", "value": float(sells["score_extreme"].sum())})
    return out


def _rows_covariate_profile(sells: pd.DataFrame) -> list[dict]:
    out = []
    for grouper in ("regime", "score_band"):
        for key, grp in sells.groupby(grouper, observed=True):
            for cov in COVARIATES:
                out.append({"block": f"median_by_{grouper}", "key": f"{key}|{cov}",
                            "metric": "median", "value": float(grp[cov].median())})
    return out


def _rows_agreement(sells: pd.DataFrame) -> list[dict]:
    """Do the binary and continuous labellings pick out the same events?"""
    out = []
    tab = pd.crosstab(sells["regime"], sells["score_band"])
    for r in tab.index:
        for c in tab.columns:
            out.append({"block": "crosstab_binary_vs_score",
                        "key": f"{r}|{c}", "metric": "count",
                        "value": float(tab.loc[r, c])})
    b = (sells["regime"] == "stressed").to_numpy()
    s = (sells["score_band"] == "score_stress").to_numpy()
    inter = float((b & s).sum())
    union = float((b | s).sum())
    out.append({"block": "agreement", "key": "stressed_vs_score_stress",
                "metric": "jaccard", "value": inter / union if union else np.nan})
    return out


def _rows_calendar_validation(sells: pd.DataFrame, thr: dict) -> list[dict]:
    """Test the calendar-week and news labels against Kraken's own state."""
    out = []
    overall = float((sells["regime"] == "stressed").mean())
    out.append({"block": "validation", "key": "whole_sample",
                "metric": "share_stressed", "value": overall})

    windows = dict(rc.CALENDAR_WEEKS)
    windows.update(rc.EXTERNAL_EVENTS)
    for name, (d0, d1) in windows.items():
        m = (sells["date"] >= d0) & (sells["date"] <= d1)
        grp = sells.loc[m]
        if grp.empty:
            continue
        out += [
            {"block": "validation", "key": name, "metric": "n_candidates",
             "value": float(len(grp))},
            {"block": "validation", "key": name, "metric": "share_stressed",
             "value": float((grp["regime"] == "stressed").mean())},
            {"block": "validation", "key": name, "metric": "lift_vs_sample",
             "value": float((grp["regime"] == "stressed").mean() / overall)
             if overall > 0 else np.nan},
            {"block": "validation", "key": name, "metric": "median_stress_score",
             "value": float(grp["stress_score"].median())},
            {"block": "validation", "key": name, "metric": "median_vol_60s_bps",
             "value": float(grp["vol_60s_bps"].median())},
            {"block": "validation", "key": name, "metric": "median_spread_bps",
             "value": float(grp["spread_bps"].median())},
            {"block": "validation", "key": name, "metric": "share_spread_gt_1_tick",
             "value": float((grp["spread_ticks"] > 1).mean())},
            {"block": "validation", "key": name, "metric": "median_depth_bid_5bps",
             "value": float(grp["depth_bid_5bps"].median())},
            {"block": "validation", "key": name, "metric": "median_abs_ofi_10s_btc",
             "value": float(grp["abs_ofi_10s_btc"].median())},
        ]
    return out


def _rows_data_quality(df: pd.DataFrame) -> list[dict]:
    """Per-day feed integrity, including the days the gate removed."""
    out: list[dict] = []
    sub = df.loc[df["segment"] >= 0]
    for date, grp in sub.groupby("date", observed=True):
        out += [
            {"block": "data_quality", "key": date,
             "metric": "aggressor_side_agreement",
             "value": float(grp["aggressor_side_agrees"].mean())},
            {"block": "data_quality", "key": date,
             "metric": "aggressive_orders", "value": float(len(grp))},
            {"block": "data_quality", "key": date, "metric": "passes_gate",
             "value": float(grp["day_agreement"].iloc[0]
                            >= rc.DATA_QUALITY_MIN_AGREEMENT)},
            {"block": "data_quality", "key": date,
             "metric": "share_spread_gt_1_tick",
             "value": float((grp["spread_ticks"] > 1).mean())},
            {"block": "data_quality", "key": date,
             "metric": "median_depth_bid_5bps",
             "value": float(grp["depth_bid_5bps"].median())},
        ]
    out.append({"block": "data_quality", "key": "gate",
                "metric": "min_aggressor_side_agreement",
                "value": float(rc.DATA_QUALITY_MIN_AGREEMENT)})
    return out


def _rows_by_day(sells: pd.DataFrame) -> list[dict]:
    out = []
    for date, grp in sells.groupby("date", observed=True):
        out += [
            {"block": "by_day", "key": date, "metric": "n_candidates",
             "value": float(len(grp))},
            {"block": "by_day", "key": date, "metric": "share_stressed",
             "value": float((grp["regime"] == "stressed").mean())},
            {"block": "by_day", "key": date, "metric": "median_stress_score",
             "value": float(grp["stress_score"].median())},
            {"block": "by_day", "key": date, "metric": "median_vol_60s_bps",
             "value": float(grp["vol_60s_bps"].median())},
            {"block": "by_day", "key": date, "metric": "share_spread_gt_1_tick",
             "value": float((grp["spread_ticks"] > 1).mean())},
            {"block": "by_day", "key": date, "metric": "median_depth_bid_5bps",
             "value": float(grp["depth_bid_5bps"].median())},
        ]
    return out


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def _figure_covariates(sells: pd.DataFrame, thr: dict) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(2, 2, width=5.4, height=3.5)
    spec = [
        ("vol_60s_bps", thr["vol_q80"], "Realised volatility, 60 s (bps)",
         f"upper tail above Q{int(rc.VOL_Q*100)}"),
        ("spread_ticks", thr["spread_ticks_q80"],
         "Quoted spread at $t^-$ (ticks of 0.1 USD)",
         f"discrete: {thr['share_spread_at_one_tick']:.0%} of candidates sit at "
         f"one tick, so the condition covers "
         f"{thr['realised_share_spread_condition']:.0%}, not 20%"),
        ("depth_bid_5bps", thr["depth_q20"], "Visible bid depth within 5 bps (BTC)",
         f"lower tail below Q{int(rc.DEPTH_Q*100)}"),
        ("abs_ofi_10s_btc", thr["abs_ofi_q80"], "|OFI| over 10 s (BTC)",
         "reported, not used in the label"),
    ]
    for ax, (col, cut, label_, note) in zip(np.ravel(axes), spec):
        x = sells[col].to_numpy(np.float64)
        x = x[np.isfinite(x) & (x > 0)]
        if col == "spread_ticks":
            # Discrete: a log-scaled histogram of an integer would be a spike
            # and a void, so show the tick counts as they are.
            top = 8
            counts = [float((x == k).sum()) for k in range(1, top + 1)]
            counts.append(float((x > top).sum()))
            pos = np.arange(len(counts))
            ax.bar(pos, counts, color="#2C6FBB", alpha=0.85, width=0.8)
            ax.set_yscale("log")
            ax.set_xticks(pos)
            ax.set_xticklabels([str(k) for k in range(1, top + 1)] + [f">{top}"])
            ax.axvline(cut - 0.5, color="#C0392B", lw=1.4, ls="--",
                       label=f"stressed when wider than {cut:,.0f} tick")
            for k, c in enumerate(counts):
                if c > 0:
                    ax.text(k, c * 1.35, f"{c / len(x):.1%}", ha="center",
                            fontsize=7, color="#374151")
            ax.set_ylim(top=max(counts) * 6)
            pl.finish(ax, title=label_, xlabel=label_,
                      ylabel="candidate sells (log)", legend=True, note=note)
            continue
        edges = np.exp(np.linspace(np.log(np.quantile(x, 0.001)),
                                   np.log(np.quantile(x, 0.999)), 70))
        ax.hist(x, bins=edges, color="#2C6FBB", alpha=0.85)
        ax.axvline(cut, color="#C0392B", lw=1.4, ls="--",
                   label=f"cut = {cut:,.3g}")
        ax.set_xscale("log")
        pl.finish(ax, title=label_, xlabel=label_, ylabel="candidate sells",
                  legend=True, note=note)
    fig.suptitle("Stress covariates over the full sample, with the cut points",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, hspace=0.8)
    pl.save(fig, rc.FIG_DIR / "stress_covariates.png", rc.FIG_DPI)


def _figure_timeline(sells: pd.DataFrame) -> None:
    pl.apply_style()
    daily = sells.groupby("date", observed=True).agg(
        share=("regime", lambda s: float((s == "stressed").mean())),
        score=("stress_score", "median"),
        vol=("vol_60s_bps", "median"),
        depth=("depth_bid_5bps", "median"),
        n=("regime", "size"),
    ).reset_index()
    x = np.arange(len(daily))

    fig, axes = pl.new_figure(2, 1, width=10.2, height=3.6)
    bands = [("calendar_normal", "#2C6FBB"), ("calendar_stress", "#C0392B"),
             ("whipsaw_29_30_jul", "#E67E22"),
             ("directional_downside_31_jul", "#8E44AD"),
             ("thin_participation_3_aug", "#16A085")]
    lookup = dict(rc.CALENDAR_WEEKS)
    lookup.update(rc.EXTERNAL_EVENTS)

    for ax, (col, ylab, ttl) in zip(
            axes,
            [("share", "share of sells labelled stressed",
              "Share of candidate sells that Kraken's own state labels stressed"),
             ("score", "median stress score",
              "Median continuous stress score, by day")]):
        ax.plot(x, daily[col], "o-", color="#111827", lw=1.5, ms=4)
        for name, colour in bands:
            d0, d1 = lookup[name]
            m = (daily["date"] >= d0) & (daily["date"] <= d1)
            if m.any():
                ax.axvspan(x[m][0] - 0.45, x[m][-1] + 0.45, color=colour,
                           alpha=0.13, lw=0,
                           label=name.replace("_", " "))
        ax.set_xticks(x[::2])
        ax.set_xticklabels(daily["date"][::2], rotation=60, ha="right", fontsize=7)
        lo, hi = float(daily[col].min()), float(daily[col].max())
        pad = 0.45 * (hi - lo) if hi > lo else 1.0
        ax.set_ylim(min(lo, 0.0) if col == "share" else lo - 0.1 * pad, hi + pad)
        pl.finish(ax, title=ttl, ylabel=ylab,
                  note="Shaded spans are the calendar and news labels. They are "
                       "hypotheses under test here, never inputs to the label. "
                       "The Jul 14 gap in the x axis is the unreadable day.")
        if col == "share":
            ax.legend(loc="upper center", ncol=5, fontsize=7, frameon=False)
        # Mark where the missing day sits between two adjacent ticks.
        miss = np.flatnonzero(daily["date"].to_numpy() == "2026-07-15")
        if miss.size:
            ax.axvline(miss[0] - 0.5, color="#9CA3AF", ls="--", lw=1.0)
    if (daily["share"] > 0).any():
        axes[0].axhline(float((sells["regime"] == "stressed").mean()),
                        color="#6B7280", ls=":", lw=1.2)
    pl.layout(fig, hspace=0.95)
    pl.save(fig, rc.FIG_DIR / "stress_timeline.png", rc.FIG_DPI)


def _figure_score(sells: pd.DataFrame, thr: dict) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.6, height=3.6)
    s = sells["stress_score"].to_numpy(np.float64)
    s = s[np.isfinite(s)]
    axes[0].hist(s, bins=90, color="#2C6FBB", alpha=0.85)
    for key, colour, lab in (("score_q50", "#2C6FBB", "normal <= Q50"),
                             ("score_q80", "#C0392B", "stress >= Q80"),
                             ("score_q90", "#7B241C", "extreme >= Q90")):
        axes[0].axvline(thr[key], color=colour, lw=1.4, ls="--",
                        label=f"{lab}  ({thr[key]:+.2f})")
    pl.finish(axes[0], title="Continuous stress score",
              xlabel="S = z(log sigma) + z(log spread) - z(log depth)",
              ylabel="candidate sells", legend=True,
              note="Extreme is a subset of stress, as specified.")

    tab = pd.crosstab(sells["regime"], sells["score_band"], normalize="index")
    order_r = [r for r in rc.REGIME_ORDER if r in tab.index]
    order_c = [c for c in ("score_normal", "score_middle", "score_stress")
               if c in tab.columns]
    tab = tab.loc[order_r, order_c]
    im = axes[1].imshow(tab.to_numpy(), cmap="Blues", vmin=0, vmax=1, aspect="auto")
    axes[1].set_xticks(range(len(order_c)))
    axes[1].set_xticklabels([c.replace("score_", "") for c in order_c])
    axes[1].set_yticks(range(len(order_r)))
    axes[1].set_yticklabels(order_r)
    for i in range(len(order_r)):
        for j in range(len(order_c)):
            axes[1].text(j, i, f"{tab.to_numpy()[i, j]:.2f}", ha="center",
                         va="center", fontsize=9,
                         color="white" if tab.to_numpy()[i, j] > 0.55 else "#111827")
    axes[1].grid(False)
    fig.colorbar(im, ax=axes[1], fraction=0.045)
    pl.finish(axes[1], title="Binary label vs score band (row-normalised)",
              xlabel="score band", ylabel="binary regime",
              note="Rows sum to one. Off-diagonal mass is where the two "
                   "definitions disagree.")
    pl.layout(fig)
    pl.save(fig, rc.FIG_DIR / "stress_score.png", rc.FIG_DPI)


# ---------------------------------------------------------------------------


def run(cfg) -> pd.DataFrame:
    print("[stress] building candidates and stress labels")
    df = build_candidates(cfg)
    df, thr = label(df)

    sells = df.loc[df["candidate"] & (df["sign"] < 0)].copy()
    rows = (_rows_thresholds(thr) + _rows_counts(sells)
            + _rows_covariate_profile(sells) + _rows_agreement(sells)
            + _rows_calendar_validation(sells, thr) + _rows_by_day(sells)
            + _rows_data_quality(df))
    diag = pd.DataFrame(rows)
    DIAG_CSV.parent.mkdir(parents=True, exist_ok=True)
    diag.to_csv(DIAG_CSV, index=False)

    CANDIDATES.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(CANDIDATES, index=False)
    rg.write_json(rc.CACHE_DIR / "full" / "stress_thresholds.json", thr)

    _figure_covariates(sells, thr)
    _figure_timeline(sells)
    _figure_score(sells, thr)

    n_stress = int((sells["regime"] == "stressed").sum())
    print(f"  {len(df):,} aggressive orders, {len(sells):,} candidate sells; "
          f"{n_stress:,} stressed ({n_stress/len(sells):.1%}), "
          f"{int((sells['regime']=='normal').sum()):,} normal")
    print(f"  thresholds: sigma>{thr['vol_q80']:.3g} bps, "
          f"spread>{thr['spread_ticks_q80']:.0f} tick(s) "
          f"(covers {thr['realised_share_spread_condition']:.1%}, not 20%: the "
          f"spread is at its one-tick floor for "
          f"{thr['share_spread_at_one_tick']:.1%} of candidates), "
          f"depth<{thr['depth_q20']:.3g} BTC")
    return df


def load() -> pd.DataFrame:
    import pyarrow.parquet as pq
    return pq.read_table(CANDIDATES).to_pandas()
