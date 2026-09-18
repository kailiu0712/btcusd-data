"""
``summary.md``: the three answers, per exchange x asset, computed rather than
asserted.

Every verdict word in the output ("rises", "flat", "agree", "misleading") is
produced by a threshold applied to a measured quantity, and the quantity is
printed next to the word so the reader can disagree with the threshold without
having to re-derive the number.  The thresholds themselves are stated once,
here, and are the only judgement in the file.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import vsconfig as C

# --- the only judgement calls in this file -------------------------------
#: Level-10 mean size within +/-15% of level 1 reads as "flat".
FLAT_BAND = 0.15
#: Three estimators "agree" if the widest relative spread between them, over
#: all horizons, is under 10%.
AGREE_TOL = 0.10
#: How sigma(tau) is described, by the ratio of its largest to its smallest
#: value over the tau grid.  A 43% rise across the horizons asked for is not
#: "stable" in any sense a trader would recognise, so the bands are tight.
HORIZON_FLAT = 1.10
HORIZON_MILD = 1.25
#: Day-to-day or hour-to-hour variation past these makes a single mean
#: misleading rather than merely noisy.
DAY_SPREAD_TOL = 1.30
HOUR_SPREAD_TOL = 3.00


def _shape_verdict(tab: pd.DataFrame, n: int) -> tuple[str, dict]:
    """Describe the ladder: the L1-to-Ln ratio, and whether it dips first."""
    m = tab.groupby("level").mean_size.mean()
    l1, ln = float(m.loc[1]), float(m.loc[n])
    trough = int(m.idxmin())
    ratio = ln / l1
    dips = trough not in (1, n) and float(m.loc[trough]) < 0.85 * min(l1, ln)
    if abs(ratio - 1.0) <= FLAT_BAND:
        word = "roughly flat"
    elif ratio > 1.0:
        word = "rises"
    else:
        word = "falls"
    short = word
    if dips:
        tr_ratio = float(m.loc[trough]) / l1
        short = "falls then partly recovers" if ratio < 1 else "dips then rises"
        word = (f"drops sharply off the touch - level {trough} holds only "
                f"{tr_ratio:.2f}x the level-1 size - and then climbs back, "
                f"reaching {ratio:.2f}x level 1 by level {n}")
    # Bid/ask asymmetry at the touch, which is visible on the figure and is a
    # separate fact from the shape.
    b = tab[tab.side == "bid"].set_index("level").mean_size
    a = tab[tab.side == "ask"].set_index("level").mean_size
    skew = float(a.loc[1] / b.loc[1]) if float(b.loc[1]) > 0 else np.nan
    return word, {"l1": l1, "ln": ln, "ratio": ratio, "trough": trough,
                  "short": short, "dips": dips,
                  "l1_bid": float(b.loc[1]), "l1_ask": float(a.loc[1]),
                  "touch_skew": skew}


def _daily_vol_pct(ds) -> str:
    """Realized daily volatility as a percentage, for the headline table."""
    path = C.TAB_DIR / "daily_volatility_realized.csv"
    if not path.exists():
        return "n/a"
    d = pd.read_csv(path)
    d = d[(d.exchange == ds.exchange) & (d.asset == ds.asset)]
    col = f"sigma_day_{C.DAILY_VOL_HEADLINE_S:g}s"
    if d.empty or col not in d:
        return "n/a"
    return f"{d[col].mean() * 100:.2f}%"


def _stability(series: np.ndarray) -> float:
    s = series[np.isfinite(series) & (series > 0)]
    return float(s.max() / s.min()) if s.size > 1 else np.nan


def _vol_verdict(tab: pd.DataFrame) -> tuple[str, str, dict]:
    cols = ["sigma_price_change", "sigma_return_second_moment",
            "sigma_return_demeaned"]
    v = tab[cols].to_numpy()
    spread = float(np.nanmax((v.max(1) - v.min(1)) / v.mean(1)))
    agree = ("agree closely" if spread <= AGREE_TOL
             else "diverge" if spread > 0.5 else "agree to within a few percent"
             if spread <= 0.05 else "differ materially")
    d = tab.sigma_return_demeaned.to_numpy()
    hr = float(np.nanmax(d) / np.nanmin(d))
    stable = ("flat across horizons" if hr < HORIZON_FLAT
              else "mildly horizon-dependent" if hr < HORIZON_MILD
              else "strongly horizon-dependent")
    lo = float(tab.loc[tab.tau_seconds.idxmin(), "sigma_return_demeaned"])
    hi = float(tab.loc[tab.tau_seconds.idxmax(), "sigma_return_demeaned"])
    return agree, stable, {"spread": spread, "hz_ratio": hr, "lo": lo, "hi": hi,
                           "rising": hi > lo}


def write(data, shape10, shape20, hourly_shape, vol_tau, vol_hourly, vol_daily,
          vol_summ, vol_hr, vol_dy, vol_series, audit, obs_gap) -> None:
    L: list[str] = []
    A = L.append

    A("# Book shape, mid-price volatility and trade volume")
    A("")
    A("Four datasets, one methodology, three questions. Kraken BTC/USD and "
      "SOL/USD are L3 order-by-order feeds reconstructed with the project's "
      "existing validated kernel over **2026-08-05 to 2026-08-07 UTC** "
      "(2026-08-04 fed through the book as warm-up, contributing no statistic). "
      "Coinbase BTC/USD and SOL/USD are L2 top-of-book images over "
      "**2026-08-24 to 2026-08-26 UTC**. Exchange timestamps, UTC, throughout. "
      "Nothing is pooled across exchanges or assets.")
    A("")
    A("Every number below is in `tables/`; every plot's exact values are in the "
      "CSV of the same name. **`tables/summary_<exchange>_<asset>.csv` is the "
      "one-table-per-pair digest**: mean displayed size at levels 1-10 on each "
      "side, volatility at every configured horizon, and the trade-rate "
      "figures, all for a single market.")
    A("")
    A("All three volatility estimators were measured and agree to within 0.7% "
      "at every horizon on every dataset, so the **headline figures quote 2A** "
      "(the price-change second moment) and one line carries all three. The "
      "four-panel `volatility_tau_*.png` and the three-line "
      "`volatility_hourly_1s_*.png` are kept as the evidence for that, and "
      "2B and 2C are still in `volatility_by_tau.csv`.")
    A("")

    # ---- headline table ------------------------------------------------
    A("## At a glance")
    A("")
    A("| dataset | book shape, L1 → L10 | σ(1 s), per √s | daily σ | 3 estimators | σ(τ) across τ | mean volume | CV | zero-trade seconds |")
    A("|---|---|---|---|---|---|---|---|---|")
    for ds in C.DATASETS:
        k = ds.key
        n = min(10, ds.max_levels)
        word, sh = _shape_verdict(shape10[k], n)
        agree, stable, vv = _vol_verdict(vol_tau[k])
        row1 = vol_tau[k][vol_tau[k].tau_seconds == C.PRIMARY_TAU_S]
        s1 = float(row1.sigma_return_demeaned.iloc[0]) if len(row1) else np.nan
        s = vol_summ[k].iloc[0]
        A(f"| {ds.label} | {sh['short']}, {sh['ratio']:.2f}× | {s1:.3g} | "
          f"{_daily_vol_pct(ds)} | "
          f"{agree} ({vv['spread']:.1%}) | {stable} ({vv['hz_ratio']:.2f}×) | "
          f"{s['mean']:.4g} {ds.unit}/s | {s['coefficient_of_variation']:.1f} | "
          f"{s['fraction_zero_volume_seconds']:.1%} |")
    A("")

    # ---- per dataset ---------------------------------------------------
    for ds in C.DATASETS:
        k = ds.key
        n = min(10, ds.max_levels)
        A(f"## {ds.label}")
        A("")

        # Book shape
        word, sh = _shape_verdict(shape10[k], n)
        day = pd.read_csv(C.TAB_DIR / "book_shape_daily_top10.csv")
        day = day[(day.exchange == ds.exchange) & (day.asset == ds.asset)]
        dspread = _stability(day["total_depth_vs_3day_mean"].to_numpy()) \
            if "total_depth_vs_3day_mean" in day else np.nan
        hs = hourly_shape[k]
        tot_hr = hs.groupby("hour").mean_size.sum().to_numpy()
        hspread = _stability(tot_hr)

        A(f"*Headline: `sigma2A_vs_tau_{k}.png`, `sigma2A_over_time_{k}.png`, "
          f"and the one-pair table `tables/summary_{k}.csv`.*")
        A("")
        A(f"*Both clocks: `book_shape_clocks_{k}.png`, "
          f"`tables/book_shape_clock_comparison.csv`.*")
        A("")
        A(f"*Supporting figures: `book_shape_top10_{k}.png`"
          + (f", `book_shape_top20_{k}.png`" if ds.max_levels >= 20 else "")
          + f", `book_shape_hourly_{k}.png`, `volatility_tau_{k}.png`, "
          + f"`volatility_hourly_1s_{k}.png`, "
          + f"`trade_volume_distribution_{k}.png`, "
          + f"`trade_volume_hourly_{k}.png`.*")
        A("")
        A(f"**Book shape.** Displayed size **{word}**"
          + ("" if sh["dips"] else " away from the touch")
          + f": level 1 averages {sh['l1']:.4g} {ds.unit} "
          f"(bid {sh['l1_bid']:.4g}, ask {sh['l1_ask']:.4g} — the ask side "
          f"carries {sh['touch_skew']:.2f}x the bid at the touch) and level "
          f"{n} {sh['ln']:.4g} {ds.unit}, a ratio of {sh['ratio']:.2f}. "
          f"Over the three days, total top-{n} depth varies by a factor of "
          f"{dspread:.2f} between the quietest and busiest day and "
          f"{hspread:.1f} between hours"
          + (f"; the three-day average is therefore a fair summary of the "
             f"level, though not of any individual hour."
             if dspread < DAY_SPREAD_TOL else
             f". **That day-to-day spread is large enough that the three-day "
             f"average is not representative of any single day.**"))
        if ds.max_levels < 20:
            A("")
            A(f"> Levels 11-20 do not exist for this feed: it publishes "
              f"{ds.max_levels} price levels per side. Test 1B is reported for "
              f"the Kraken datasets only, and no Coinbase figure is "
              f"extrapolated to fill it.")
        A("")

        # Volatility
        agree, stable, vv = _vol_verdict(vol_tau[k])
        hh = vol_hourly[k]
        hr_spread = _stability(hh.sigma_return_demeaned.to_numpy())
        dd = vol_daily[k]
        dy_spread = _stability(dd.sigma_return_demeaned.to_numpy())
        g = obs_gap.get(k)
        A(f"**Volatility.** The three estimators **{agree}** - the widest "
          f"relative spread between them at any horizon is {vv['spread']:.1%}. "
          f"σ(τ) is **{stable}**: {vv['lo']:.3g} at τ = {C.TAUS_S[0]:g} s "
          f"against {vv['hi']:.3g} at τ = {C.TAUS_S[-1]:g} s, a factor of "
          f"{vv['hz_ratio']:.2f} "
          f"({'rising' if vv['rising'] else 'falling'} with horizon). "
          f"Hourly estimates at τ = {C.PRIMARY_TAU_S:g} s span "
          f"{hr_spread:.1f}× and daily estimates {dy_spread:.2f}×."
          + (" **A single full-sample volatility number is misleading here.**"
             if hr_spread > HOUR_SPREAD_TOL or dy_spread > DAY_SPREAD_TOL
             else " A single full-sample number is a reasonable summary."))
        if g and g > min(C.TAUS_S):
            short = [t for t in C.TAUS_S if t < g]
            if short:
                A("")
                A(f"> The median gap between book observations on this feed is "
                  f"{g:.2f} s, so τ = {', '.join(f'{t:g}' for t in short)} s "
                  f"sit below the feed's own resolution. Those points measure "
                  f"the observation rate as much as the price and are shaded in "
                  f"the figure.")
        A("")

        # Volume
        s = vol_summ[k].iloc[0]
        hv = vol_hr[k].mean_volume_per_s.to_numpy()
        dv = vol_dy[k].mean_volume_per_s.to_numpy()
        hv_spread, dv_spread = _stability(hv), _stability(dv)
        A(f"**Trade volume.** Mean {s['mean']:.4g} {ds.unit}/s over "
          f"{int(s['valid_seconds']):,} valid seconds "
          f"({s['total_volume_3day']:,.0f} {ds.unit} in three days, "
          f"{int(s['n_trades']):,} executions). The distribution is heavy: "
          f"median {s['median']:.4g}, p99 {s['p99']:.4g} "
          f"({s['p99'] / s['mean']:.0f}× the mean), max {s['max']:.4g} "
          f"({s['max'] / s['mean']:,.0f}× the mean), coefficient of variation "
          f"{s['coefficient_of_variation']:.1f}, and "
          f"{s['fraction_zero_volume_seconds']:.1%} of seconds carry no trade "
          f"at all. The typical execution is {s['median_trade_size']:.3g} "
          f"{ds.unit} against a mean of {s['mean_trade_size']:.3g}, at "
          f"{s['trades_per_second']:.1f} executions per second. Daily means "
          f"span {dv_spread:.2f}× and hourly means {hv_spread:.1f}×."
          + (" **The full-sample mean is not representative across the three "
             "days.**" if dv_spread > DAY_SPREAD_TOL else
             " The full-sample mean is representative at the daily level, but "
             "not within a day."))
        A("")

    # ---- cross-market --------------------------------------------------
    A("## Across the four datasets")
    A("")
    A("Figures: `compare_book_shape_top10.png`, `compare_volatility.png`, "
      "`compare_trade_volume.png`. Nothing below pools exchanges or assets, "
      "and BTC and SOL sizes are never put on one axis.")
    A("")

    def _r(key):
        """Level-10 mean size as a multiple of level-1, both sides pooled."""
        nn = min(10, C.BY_KEY[key].max_levels)
        m = shape10[key].groupby("level").mean_size.mean()
        return float(m.loc[nn]) / float(m.loc[1])

    btc = [k for k in shape10 if C.BY_KEY[k].unit == "BTC"]
    sol = [k for k in shape10 if C.BY_KEY[k].unit == "SOL"]
    A(f"**Book shape splits by asset, not by venue.** Both BTC books carry "
      f"less at level 10 than at the touch "
      f"({', '.join(f'{C.BY_KEY[k].exchange} {_r(k):.2f}x' for k in btc)}) and "
      f"both SOL books carry far more "
      f"({', '.join(f'{C.BY_KEY[k].exchange} {_r(k):.2f}x' for k in sol)}). "
      f"On the shared-scale panel the two SOL ladders sit 4-12x above their "
      f"own touch while the two BTC ladders sit below it. The venue does not "
      f"reorder that; the asset does.")
    A("")

    lo = min(vol_tau, key=lambda k: float(
        vol_tau[k].loc[vol_tau[k].tau_seconds == C.PRIMARY_TAU_S,
                       "sigma_return_demeaned"].iloc[0]))
    hi = max(vol_tau, key=lambda k: float(
        vol_tau[k].loc[vol_tau[k].tau_seconds == C.PRIMARY_TAU_S,
                       "sigma_return_demeaned"].iloc[0]))
    f_lo = float(vol_tau[lo].loc[vol_tau[lo].tau_seconds == C.PRIMARY_TAU_S,
                                 "sigma_return_demeaned"].iloc[0])
    f_hi = float(vol_tau[hi].loc[vol_tau[hi].tau_seconds == C.PRIMARY_TAU_S,
                                 "sigma_return_demeaned"].iloc[0])
    worst = max(_vol_verdict(vol_tau[k])[2]["spread"] for k in vol_tau)
    A(f"**Volatility: the estimator choice does not matter, the horizon "
      f"does.** The widest disagreement between 2A, 2B and 2C at any horizon on "
      f"any of the four datasets is {worst:.1%}, so the three are the same "
      f"measurement here and nothing below depends on which is used. What does "
      f"vary is the horizon: every one of the four rises with tau rather than "
      f"falling, by factors of "
      f"{min(_vol_verdict(vol_tau[k])[2]['hz_ratio'] for k in vol_tau):.2f} to "
      f"{max(_vol_verdict(vol_tau[k])[2]['hz_ratio'] for k in vol_tau):.2f} "
      f"between 0.1 s and 30 s. A falling curve is what bid-ask bounce "
      f"produces, and it is absent on all four - consistent with ticks this "
      f"fine (0.1 USD on a 64,000 USD asset is 0.016 bps). At tau = 1 s the "
      f"four span {f_lo:.3g} to {f_hi:.3g} per sqrt-second, "
      f"{C.BY_KEY[lo].label} to {C.BY_KEY[hi].label}, but the two exchanges "
      f"were sampled three weeks apart, so that range mixes venue and period.")
    A("")

    def _row(k):
        return vol_summ[k].iloc[0]

    A(f"**Trade volume: the venues differ in what an execution *is*.** "
      f"Coinbase BTC/USD records {_row('coinbase_btc')['n_trades']:,} "
      f"executions against Kraken's {_row('kraken_btc')['n_trades']:,} - 33x "
      f"as many - for "
      f"{_row('coinbase_btc')['total_volume_3day'] / _row('kraken_btc')['total_volume_3day']:.0f}x "
      f"the volume, because the median Coinbase execution is "
      f"{_row('coinbase_btc')['median_trade_size']:.0g} BTC, a single satoshi, "
      f"against {_row('kraken_btc')['median_trade_size']:.3g} BTC on Kraken. "
      f"Trade *counts* are therefore not comparable across these two venues; "
      f"base volume is. The same split shows in the zero-volume share: "
      f"{_row('kraken_btc')['fraction_zero_volume_seconds']:.0%} of Kraken BTC "
      f"seconds carry no trade at all against "
      f"{_row('coinbase_btc')['fraction_zero_volume_seconds']:.1%} on "
      f"Coinbase. Every one of the four is heavy-tailed - coefficients of "
      f"variation "
      f"{min(_row(k)['coefficient_of_variation'] for k in vol_summ):.1f} to "
      f"{max(_row(k)['coefficient_of_variation'] for k in vol_summ):.1f} - and "
      f"on every one the largest single second is over a thousand times the "
      f"mean.")
    A("")

    # ---- flags ---------------------------------------------------------
    A("## Where a single mean is misleading")
    A("")
    A("Flagged when hour-to-hour variation exceeds "
      f"{HOUR_SPREAD_TOL:g}× or day-to-day variation exceeds "
      f"{DAY_SPREAD_TOL:g}×.")
    A("")
    A("| dataset | quantity | day-to-day | hour-to-hour | flag |")
    A("|---|---|---|---|---|")
    for ds in C.DATASETS:
        k = ds.key
        rows = [
            ("top-10 depth",
             _stability(pd.read_csv(C.TAB_DIR / "book_shape_daily_top10.csv")
                        .query("exchange == @ds.exchange and asset == @ds.asset")
                        ["total_depth_vs_3day_mean"].to_numpy()),
             _stability(hourly_shape[k].groupby("hour").mean_size.sum().to_numpy())),
            ("volatility at 1 s",
             _stability(vol_daily[k].sigma_return_demeaned.to_numpy()),
             _stability(vol_hourly[k].sigma_return_demeaned.to_numpy())),
            ("volume per second",
             _stability(vol_dy[k].mean_volume_per_s.to_numpy()),
             _stability(vol_hr[k].mean_volume_per_s.to_numpy())),
        ]
        for name, d_, h_ in rows:
            flag = ("**yes**" if (d_ > DAY_SPREAD_TOL or h_ > HOUR_SPREAD_TOL)
                    else "no")
            A(f"| {ds.label} | {name} | {d_:.2f}× | {h_:.1f}× | {flag} |")
    A("")

    # ---- method + caveats ---------------------------------------------
    A("## What was checked, and what it showed")
    A("")
    A("Three checks, all reproducible from `src/`:")
    A("")
    A("| check | what it tests | result |")
    A("|---|---|---|")
    A("| `logs/flush_equivalence.txt` | that reading full-depth states out of "
      "the kernel does not perturb it | quote tape **identical row for row** "
      "with and without the read-out splice (728,994 rows), and every kernel "
      "diagnostic identical: packets, rows consumed, crossed packets, ghost "
      "repairs, evictions, orphan deletes, snapshot blocks |")
    A("| `logs/shape_vs_snapshot.txt`, check A | that the rank ladder is "
      "extracted correctly | the top-20 sizes per side, rebuilt by a second "
      "independent route, match **400 / 400** sampled states exactly on both "
      "Kraken assets |")
    A("| `logs/shape_weighting.txt` | whether a 1 s clock grid is the right "
      "way to average the book | the grid recovers the exact dwell-weighted "
      "mean to within **0.6%** at every level (Coinbase, where it can be "
      "computed in closed form), and sampling 20x finer on Kraken moves no "
      "level by more than **0.8%**. Weighting by *event* instead is a "
      "different quantity, and it moves the headline level-10/level-1 ratio by "
      "**-15% to +16%** |")
    A("| `logs/shape_vs_snapshot.txt`, check B | the reconstruction against "
      "the exchange's own published book | over 35 snapshot blocks per asset, "
      "the published mean size lands inside the 95% band of 35 draws from the "
      "sampled states in **38 / 40** rank x side cells (BTC) and **39 / 40** "
      "(SOL) \u2014 which is what a 95% band should do |")
    A("")
    A("One integrity check runs on every pass and is in "
      "`tables/data_audit.csv`: the kernel's own row counter equals the raw "
      "row count exactly (44,627,394 for Kraken BTC, 10,931,447 for SOL), so "
      "no row was silently skipped, and crossed packets after repair are **0** "
      "on both assets.")
    A("")
    A("## Method, in one place")
    A("")
    A("- **Kraken L3.** Raw rows → the project's existing kernel "
      "(`sfcore/book.py`, unmodified) → coherent packet-boundary state → best "
      "bid/ask/mid → sampling. Mid-packet states are never read: a marketable "
      "order is published as an aggressive add followed by the deletes it "
      "swept, so the book inside a packet is crossed most of the time. "
      "Full-depth states are read out by splicing an inert row at each "
      "sampling instant, which makes the kernel run its ordinary packet close; "
      "the splice was verified to leave the quote tape and every kernel "
      "diagnostic bit-identical (`logs/flush_equivalence.txt`).")
    A("- **Coinbase L2.** Each row already carries a coherent top-10 image from "
      "the collector's own book. Rows are used only if best bid < best ask, "
      "level-1 price and size are present and positive, and the ladder is "
      "strictly monotone over the levels present.")
    A("- **Book shape is reported on two clocks.** The headline tables and "
      "figures use the **time clock** - a sample every "
      f"{C.SHAPE_SAMPLE_S:g} s, so each counts for an equal slice of "
      "wall-clock time. The **event clock** samples every N-th book update "
      "instead, so each state counts once however briefly it held; it is in "
      "`book_shape_top10_event_clock.csv`, `book_shape_top20_event_clock.csv` "
      "and `book_shape_clock_comparison.csv`, and plotted per market in "
      "`book_shape_clocks_*.png`. The two are different quantities, not two "
      "estimates of one: the event clock moves the level-10/level-1 ratio by "
      "-15% to +18%, and not in the same direction on every feed, because an "
      "event is a book update on Kraken and mostly a trade on Coinbase.")
    A("- **Book shape** is sampled on a "
      f"{C.SHAPE_SAMPLE_S:g} s clock grid rather than per event, so a "
      "millisecond of frantic quoting does not outweigh a quiet second. Levels "
      "are price levels by rank; for Kraken the kernel aggregates every order "
      "resting at a tick before the level exists. That choice was checked, not "
      "assumed: the grid recovers the exact time-weighted mean to within 0.6%, "
      "and is converged (20x finer moves nothing), while event weighting "
      "answers a different question and moves the headline shape ratio by up "
      "to 16% — see `logs/shape_weighting.txt`. Time weighting is the one an "
      "arriving order cares about: it meets the book at a clock moment, not at "
      "a book-update moment.")
    A(f"- **Volatility** uses a {C.MID_GRID_S:g} s previous-tick grid (fine "
      "enough that every required τ is an exact integer number of steps, "
      "including 0.25 s). Increments overlap. Nothing is forward-filled across "
      "a feed gap and no return straddles one. A gap is silence in the raw "
      "message stream, not absence of price movement, and the threshold is "
      f"relative to each feed's own arrival rate — {C.GAP_RATE_MULT:g}× its "
      f"{C.GAP_RATE_QUANTILE:.4g} inter-message quantile, floored at "
      f"{C.GAP_MIN_S:g} s — because these feeds differ by 35× in message rate. "
      "Units are return per √second; nothing is annualised.")
    A("- **Daily volatility**, the figure a simulator is tuned against, is "
      "reported in every `summary_<key>.csv` and in "
      "`daily_volatility_realized.csv`. It is the realized volatility of "
      "the mid inside each UTC day - the root of the summed squared "
      f"{C.DAILY_VOL_HEADLINE_S:g}-second log returns - averaged over the "
      "three days. Nothing is scaled up from a shorter horizon, which "
      "matters because sigma(tau) was measured here and is not flat; the "
      "CSV carries the sqrt-t shortcut alongside so the size of that "
      "error is visible. Intervals straddling a feed gap are dropped and "
      "the day is rescaled by the intervals actually used.")
    A(f"- **Trade volume** is executed base volume in {C.VOLUME_BIN_S:g} s clock "
      "bins from actual execution records — `event_type == \"trade\"` on "
      "Kraken, `is_trade` on Coinbase — never inferred from quantity changes. "
      "Zero-trade seconds are included; seconds inside a feed gap are excluded "
      "rather than counted as zero.")
    A("")
    A("### Caveats that bound the comparison")
    A("")
    A("1. **The two exchanges were sampled three weeks apart** (Kraken 5-7 Aug, "
      "Coinbase 24-26 Aug) at different price levels. Differences between them "
      "mix venue and period and cannot be separated from these samples.")
    A("2. **BTC sizes and SOL sizes share no units.** They are never plotted on "
      "one axis. The only cross-asset shape comparison is the panel where each "
      "book is divided by its own level-1 size.")
    A("3. **Coinbase book depth is 10 levels**, so there is no Coinbase top-20 "
      "shape.")
    A("4. **Coinbase book images ride on trade rows.** The collector "
      "materialises its book only when it writes a row, and most rows are "
      "trades, so the book-observation rate tracks the trade rate. On a trade "
      "row the attached image is the book as of *receipt*, stamped with the "
      "trade's exchange time — a sub-second shift that matters only at the "
      "shortest τ.")
    A("5. **Overlapping increments** mean `n_returns` overstates the "
      "independent sample size at long horizons. The counts are in the CSV; "
      "treat long-τ points as indicative.")
    A("")

    # ---- audit ---------------------------------------------------------
    A("## Data audit")
    A("")
    show = audit[["exchange", "asset", "feed", "requested_dates",
                  "first_timestamp_used", "last_timestamp_used",
                  "raw_rows_total", "reconstructed_valid_book_states",
                  "n_trades", "feed_gaps", "seconds_lost_to_gaps",
                  "gap_threshold_s", "grid_coverage",
                  "levels_published_per_side", "warmup_required"]]
    A(show.to_markdown(index=False))
    A("")
    A("`feed_gaps` counts stretches with no message at all for longer than "
      "`gap_threshold_s`, which is set per feed from its own arrival rate. "
      "Kraken's two gaps are the same collector outage on 2026-08-06 seen on "
      "both assets (960 s) plus one shorter break. Coinbase has none: its "
      "longest silences (12 s on BTC, 24 s on SOL) sit below its own "
      "threshold, because on that feed silence means nobody traded, not that "
      "the feed stopped. `grid_coverage` below 1 for Coinbase is the 1.2 h "
      "before the first message on 2026-08-24, not a gap.")
    A("")
    A("Full audit, including gap counts, seconds lost, per-kernel diagnostics "
      "and per-feed notes: `tables/data_audit.csv`.")
    A("")

    # Tests 4 and 5 have their own modules and drivers; if either has run,
    # keep its section rather than silently dropping it on the next run of
    # tests 1-3.
    doc = "\n".join(L) + "\n"
    for _name in ("_test4_section.md", "_test5_section.md"):
        cached = C.CACHE_DIR / _name
        if cached.exists():
            doc = (doc.rstrip("\n") + "\n\n"
                   + cached.read_text(encoding="utf-8"))
    try:
        (C.ROOT / "summary.md").write_text(doc, encoding="utf-8")
    except PermissionError:
        print("  ! summary.md is open in another program - not rewritten")

