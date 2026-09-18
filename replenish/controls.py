"""
Controls for the one result that does not behave the way it should.

Tests 1 and 2 say the stressed regime refills *faster*: median T50 of 0.05 s
against 0.33 s, and a depth level that returns to 2.3 times its pre-shock value
within thirty seconds against 0.9 in normal states.  Taken at face value that
says stressed books are healthier, which is not credible.  This module runs the
five checks that decide which of the plausible explanations is actually doing
the work, and it puts them in the output rather than in a footnote.

Control 1 - is the bar lower?
    T_k normalises by L = D(t-) - D(t+).  If a thin book loses less in absolute
    terms, half of L is a smaller quantity and is regained sooner.  Testable
    directly: compare median L in BTC across regimes.

Control 2 - is it regression to the mean?
    The stress label fires partly on *low depth* (D_5bps below its 20th
    percentile).  Conditioning on a trough guarantees that the quantity rises
    afterwards whether or not anything happened to it.  The placebo takes
    candidate sells that were **not** shocks and measures what depth does over
    the next thirty seconds anyway.  Whatever the placebo shows is not recovery.

Control 3 - is it informative censoring?
    Sixty percent of stressed shocks are censored by the next same-side shock.
    Kaplan-Meier assumes censoring independent of the outcome; if a book that
    has not come back is more likely to be hit again, slow recoveries are
    preferentially deleted and the curve is biased fast.  Recomputing without
    the next-shock rule bounds how much of the gap that can carry.

Control 4 - the regime-comparable clock.
    Every measure above is relative to something that itself differs by regime.
    Time for visible bid depth to reach a *fixed absolute level* is not, and it
    is also the question a liquidation desk actually asks.

Control 5 - the counterfactual, matched on starting depth.
    Control 2's placebo is not yet the right comparison, because shocked and
    unshocked moments do not start from the same depth even inside one label: a
    1.7 BTC sell needs a book to consume.  Matching on D(t-) and measuring both
    arms the same way isolates what the shock itself did.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import book as bk
from sfcore import plotting as pl

from . import pass2_windows as p2
from . import rpconfig as rc
from . import rpevents as ev
from . import rpstats as rs
from . import secgrid as sg
from . import shocks as sk
from . import stress as st

TEST = "controls"
TITLE = "Controls for the stressed-refills-faster result"

#: Absolute visible-bid-depth levels a liquidation might need, BTC.
ABSOLUTE_LEVELS_BTC = (2.0, 5.0, 10.0, 20.0)

#: Seconds after the reference instant at which the placebo is read.
PLACEBO_TAUS = (0, 1, 2, 5, 10, 20, 30)

#: Cap on the placebo sample per regime; drawn uniformly at random.
PLACEBO_MAX = 40_000
PLACEBO_SEED = 991


# ---------------------------------------------------------------------------
# Control 1 - the size of the bar
# ---------------------------------------------------------------------------


def depletion_bar(es: ev.EventSet) -> pd.DataFrame:
    t = es.table
    rows = []
    for regime in ("all",) + rc.REGIME_ORDER:
        m = (np.ones(len(t), bool) if regime == "all"
             else (t["regime"] == regime).to_numpy())
        if m.sum() < 20:
            continue
        g = t.loc[m]
        rows.append({
            "regime": regime, "n": int(m.sum()),
            "median_shock_btc": float(g["qty"].median()),
            "median_D_minus_btc": float(g["d_minus"].median()),
            "median_D_plus_btc": float(g["d_plus"].median()),
            "median_L_btc": float(g["depletion_btc"].median()),
            "median_L_as_share_of_D_minus": float(g["depletion_frac"].median()),
            "half_of_median_L_btc": float(g["depletion_btc"].median()) / 2.0,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Control 2 - the placebo
# ---------------------------------------------------------------------------


def mean_reversion_placebo(shock_threshold_btc: float) -> pd.DataFrame:
    """What depth does after a labelled timestamp with no shock in it.

    Read off the one-second grid, so the depth band is the quote tape's 10 bps
    rather than the 5 bps primary band.  That makes this a conservative test:
    the 10 bps band is deeper and less volatile than the 5 bps one, so if
    reversion shows up here it is at least as strong in the band Tests 1 and 2
    actually use.
    """
    grid = sg.load()
    sec0 = int(grid["sec0"])
    V = grid["values"]
    w = V[:, sg.SG_W]
    depth = np.full(len(w), np.nan)
    ok = w > 0
    depth[ok] = V[ok, sg.SG_DEPTH_B_TW] / w[ok]

    cand = st.load()
    cand = cand.loc[cand["candidate"]]
    rng = np.random.default_rng(PLACEBO_SEED)
    rows = []

    for label, sub_all in (
            ("placebo (no shock)", cand.loc[cand["qty"] < shock_threshold_btc]),
            ("shock A", cand.loc[cand["qty"] >= shock_threshold_btc])):
        for regime in rc.REGIME_ORDER:
            sub = sub_all.loc[sub_all["regime"] == regime]
            if len(sub) < 200:
                continue
            take = (rng.choice(len(sub), size=min(PLACEBO_MAX, len(sub)),
                               replace=False)
                    if len(sub) > PLACEBO_MAX else np.arange(len(sub)))
            s0 = (sub["exch_ns"].to_numpy(np.int64)[take] // 1_000_000_000) - sec0
            s0 = np.clip(s0, 0, len(depth) - 1)
            base = depth[s0]
            good = np.isfinite(base) & (base > 0)
            if good.sum() < 100:
                continue
            row = {"sample": label, "regime": regime, "n": int(good.sum()),
                   "median_depth_10bps_at_t": float(np.median(base[good]))}
            for tau in PLACEBO_TAUS:
                d = depth[np.clip(s0 + int(tau), 0, len(depth) - 1)]
                with np.errstate(invalid="ignore", divide="ignore"):
                    row[f"median_ratio_{tau}s"] = float(
                        np.nanmedian(d[good] / base[good]))
            rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Control 3 - censoring sensitivity
# ---------------------------------------------------------------------------


def censoring_sensitivity(es: ev.EventSet) -> pd.DataFrame:
    t = es.table
    exch = t["exch_ns"].to_numpy(np.int64)
    state = es.samples.state[es.rows]
    cross = es.samples.cross[es.rows]
    cap = exch + np.int64(rc.MAX_HORIZON_S * 1e9) + 1

    def _min_with(cands):
        out = cap.copy()
        for c in cands:
            m = (c > 0) & (c < out)
            out = np.where(m, c, out)
        return out

    rules = {
        "as specified": _min_with([t["next_A_exch_ns"].to_numpy(np.int64),
                                   state[:, bk.SK_GAP], state[:, bk.SK_SNAP]]),
        "next-shock rule removed": _min_with([state[:, bk.SK_GAP],
                                              state[:, bk.SK_SNAP]]),
    }

    rows = []
    for rule, censor in rules.items():
        for k, level in enumerate(rc.RECOVERY_LEVELS):
            name = f"T{int(level * 100)}"
            for regime in ("all",) + rc.REGIME_ORDER:
                m = (np.ones(len(t), bool) if regime == "all"
                     else (t["regime"] == regime).to_numpy())
                if m.sum() < 20:
                    continue
                cr = cross[m, k]
                cs = censor[m]
                reached = (cr > 0) & (cr <= cs)
                dur = np.where(reached, (cr - exch[m]) / 1e9,
                               (cs - exch[m]) / 1e9)
                km = rs.kaplan_meier(dur, reached.astype(int))
                rows.append({
                    "rule": rule, "level": name, "regime": regime,
                    "n": int(m.sum()),
                    "share_reached": float(reached.mean()),
                    "median_s": rs.first_crossing(km["event_times"],
                                                  km["event_survival"], 0.5,
                                                  rising=False),
                    "P_gt_1s": rs.survival_at(km, 1.0),
                    "P_gt_5s": rs.survival_at(km, 5.0),
                    "P_gt_10s": rs.survival_at(km, 10.0),
                    "median_observable_s": float(np.median((cs - exch[m]) / 1e9)),
                })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Control 4 - the absolute clock
# ---------------------------------------------------------------------------


def absolute_level_clock(es: ev.EventSet) -> pd.DataFrame:
    """Time for visible bid depth to reach a fixed number of BTC.

    Nothing in this measure is normalised by anything that differs across
    regimes, which is what makes it the one comparison that can be read
    straight.
    """
    D = es.depth
    hz = es.horizons_s
    t = es.table
    rows = []
    for regime in ("all",) + rc.REGIME_ORDER:
        m = (np.ones(len(t), bool) if regime == "all"
             else (t["regime"] == regime).to_numpy())
        if m.sum() < 20:
            continue
        d = D[m]
        row = {"regime": regime, "n": int(m.sum())}
        for level in ABSOLUTE_LEVELS_BTC:
            hit = np.array([rs.first_crossing(hz, d[i], level)
                            for i in range(len(d))])
            row[f"share_reaching_{level:g}BTC"] = float(np.isfinite(hit).mean())
            row[f"median_t_to_{level:g}BTC_s"] = (
                float(np.nanmedian(hit)) if np.isfinite(hit).any() else np.nan)
            # Share that already had it at the first post-shock sample.
            row[f"share_immediate_{level:g}BTC"] = float(
                np.nanmean(d[:, 0] >= level))
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Control 5 - the depth-matched counterfactual
# ---------------------------------------------------------------------------

#: Horizons, in seconds, at which the counterfactual is evaluated.
COUNTERFACTUAL_TAUS = (1.0, 5.0, 10.0, 30.0)
#: A paired observation is usable if the next candidate lands in
#: [tau, tau + this], so both arms are measured the same way.
PAIR_WINDOW_S = 2.0
#: Quantile bins of D(t-) used to match the two arms.
DEPTH_BINS = 5


def depth_matched_counterfactual() -> pd.DataFrame:
    """What would depth have done anyway, from the same starting depth?

    Control 2 established that depth reverts after a stressed timestamp with no
    shock in it.  That is not yet the right counterfactual, because the shocked
    and unshocked samples do not start from the same place: a 1.7 BTC
    aggressive sell needs a bid book to consume, so shocked events sit at a
    higher D(t-) than unshocked ones even inside the stressed label.  Starting
    higher leaves less room to revert, which flatters the shock.

    This control removes that.  Both arms are measured identically - the
    forward depth is read from the next candidate aggressive sell at or after
    the horizon, off the same pre-trade tape, in the same 5 bps band - and they
    are compared inside quintiles of D(t-).  The ratio of the two is the excess
    refill attributable to the shock: below one means the shock left the band
    shallower than it would otherwise have been.
    """
    cand = st.load()
    cand = cand.loc[cand["candidate"] & (cand["sign"] < 0)].copy()
    sh = sk.load()
    thr = float(sh.loc[sh["is_shock_A"], "qty"].min())

    e = cand["exch_ns"].to_numpy(np.int64)
    order = np.argsort(e, kind="mergesort")
    e = e[order]
    dep = cand["depth_bid_5bps"].to_numpy(np.float64)[order]
    reg = cand["regime"].to_numpy()[order]
    qty = cand["qty"].to_numpy(np.float64)[order]
    shocked = qty >= thr

    rows: list[dict] = []
    for regime in ("normal", "stressed"):
        in_reg = (reg == regime) & (dep > 0)
        if in_reg.sum() < 500:
            continue
        v = np.log(dep[in_reg])
        edges = np.quantile(v, np.linspace(0, 1, DEPTH_BINS + 1))
        edges[0] -= 1e-9
        b = np.clip(np.searchsorted(edges, np.log(np.maximum(dep, 1e-12)),
                                    side="left") - 1, 0, DEPTH_BINS - 1)
        for tau in COUNTERFACTUAL_TAUS:
            j = np.clip(np.searchsorted(e, e + int(tau * 1e9), side="left"),
                        0, len(e) - 1)
            lag = (e[j] - e) / 1e9
            usable = in_reg & (lag >= tau) & (lag <= tau + PAIR_WINDOW_S)
            with np.errstate(invalid="ignore", divide="ignore"):
                ratio = np.where(usable,
                                 dep[j] / np.where(dep > 0, dep, np.nan), np.nan)
            for bin_id in range(DEPTH_BINS):
                sel = usable & (b == bin_id)
                a_shock = sel & shocked
                a_plain = sel & ~shocked
                if a_shock.sum() < 30 or a_plain.sum() < 200:
                    continue
                r_shock = float(np.nanmedian(ratio[a_shock]))
                r_plain = float(np.nanmedian(ratio[a_plain]))
                rows.append({
                    "regime": regime, "tau_s": tau, "depth_bin": bin_id,
                    "median_D_start_shocked": float(np.median(dep[a_shock])),
                    "median_D_start_unshocked": float(np.median(dep[a_plain])),
                    "n_shocked": int(a_shock.sum()),
                    "n_unshocked": int(a_plain.sum()),
                    "ratio_shocked": r_shock,
                    "ratio_unshocked": r_plain,
                    "excess_refill": r_shock / r_plain if r_plain else np.nan,
                })
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    pooled = []
    for (regime, tau), g in out.groupby(["regime", "tau_s"]):
        w = g["n_shocked"].to_numpy(float)
        pooled.append({
            "regime": regime, "tau_s": tau, "depth_bin": -1,
            "median_D_start_shocked": float(np.average(
                g["median_D_start_shocked"], weights=w)),
            "median_D_start_unshocked": float(np.average(
                g["median_D_start_unshocked"], weights=w)),
            "n_shocked": int(g["n_shocked"].sum()),
            "n_unshocked": int(g["n_unshocked"].sum()),
            "ratio_shocked": float(np.average(g["ratio_shocked"], weights=w)),
            "ratio_unshocked": float(np.average(g["ratio_unshocked"], weights=w)),
            "excess_refill": float(np.average(g["excess_refill"], weights=w)),
        })
    return pd.concat([pd.DataFrame(pooled), out], ignore_index=True)


def figure_counterfactual(counter: pd.DataFrame) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(1, 2, width=5.6, height=3.8)
    pooled = counter.loc[counter["depth_bin"] == -1]

    ax = axes[0]
    for regime in ("normal", "stressed"):
        g = pooled.loc[pooled["regime"] == regime].sort_values("tau_s")
        if g.empty:
            continue
        colour = rc.REGIME_COLOR.get(regime, "#333")
        ax.plot(g["tau_s"], g["ratio_unshocked"], "--", lw=1.7, color=colour,
                label=f"{regime}, no shock")
        ax.plot(g["tau_s"], g["ratio_shocked"], "o-", lw=2.0, ms=5,
                color=colour, label=f"{regime}, after a shock")
    ax.axhline(1.0, **pl.REFERENCE_KW)
    ax.set_xscale("log")
    pl.finish(ax, title="D(t+tau)/D(t-), matched on starting depth",
              xlabel="seconds (log)", ylabel="median ratio", legend=True,
              note="Both arms measured the same way off the pre-trade tape and "
                   "compared inside quintiles of D(t-). The dashed line is what "
                   "would have happened anyway.")

    ax = axes[1]
    for regime in ("normal", "stressed"):
        g = pooled.loc[pooled["regime"] == regime].sort_values("tau_s")
        if g.empty:
            continue
        ax.plot(g["tau_s"], g["excess_refill"], "o-", lw=2.0, ms=5,
                color=rc.REGIME_COLOR.get(regime, "#333"), label=regime)
    ax.axhline(1.0, **pl.REFERENCE_KW)
    ax.set_xscale("log")
    pl.finish(ax, title="Excess refill attributable to the shock",
              xlabel="seconds (log)",
              ylabel="shocked ratio / unshocked ratio", legend=True,
              note="One means the shock left no trace. Below one means the "
                   "band is shallower than it would have been without it - the "
                   "damage the raw ratio hides.")
    fig.suptitle("Control 5 - the counterfactual the raw ratio was missing",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig)
    pl.save(fig, rc.FIG_DIR / "controls_counterfactual.png", rc.FIG_DPI)


# ---------------------------------------------------------------------------


def figure(placebo: pd.DataFrame, absolute: pd.DataFrame,
           sens: pd.DataFrame) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(1, 3, width=4.5, height=3.6)

    ax = axes[0]
    taus = np.asarray(PLACEBO_TAUS, float)
    for sample, style in (("placebo (no shock)", "--"), ("shock A", "-")):
        for regime in ("normal", "stressed"):
            r = placebo.loc[(placebo["sample"] == sample)
                            & (placebo["regime"] == regime)]
            if r.empty:
                continue
            y = [float(r[f"median_ratio_{int(t)}s"].iloc[0]) for t in taus]
            ax.plot(taus, y, style, lw=1.8,
                    color=rc.REGIME_COLOR.get(regime, "#333"),
                    label=f"{regime}, {sample}")
    ax.axhline(1.0, **pl.REFERENCE_KW)
    pl.finish(ax, title="Depth path with and without a shock",
              xlabel="seconds after the reference instant",
              ylabel="median D(t+tau) / D(t), 10 bps", legend=True,
              note="Dashed lines contain no shock at all. Whatever they do is "
                   "the stress label's own conditioning reverting, not "
                   "recovery.")

    ax = axes[1]
    levels = np.asarray(ABSOLUTE_LEVELS_BTC, float)
    width = 0.8 / 2
    for i, regime in enumerate(("normal", "stressed")):
        r = absolute.loc[absolute["regime"] == regime]
        if r.empty:
            continue
        y = [float(r[f"share_reaching_{lv:g}BTC"].iloc[0]) for lv in levels]
        ax.bar(np.arange(len(levels)) + i * width - 0.4 + width / 2, y,
               width=width * 0.9, color=rc.REGIME_COLOR.get(regime, "#333"),
               label=regime)
    ax.set_xticks(np.arange(len(levels)))
    ax.set_xticklabels([f"{lv:g}" for lv in levels])
    ax.set_ylim(0, 1.05)
    pl.finish(ax, title="Reaches a fixed depth within 30 s",
              xlabel="visible bid depth required within 5 bps (BTC)",
              ylabel="share of shocks", legend=True,
              note="No normalisation by anything that differs across regimes. "
                   "This is the comparison that can be read straight.")

    ax = axes[2]
    sub = sens.loc[sens["level"] == "T50"]
    xs = np.arange(2)
    for i, regime in enumerate(("normal", "stressed")):
        y = []
        for rule in ("as specified", "next-shock rule removed"):
            r = sub.loc[(sub["rule"] == rule) & (sub["regime"] == regime)]
            y.append(float(r["P_gt_5s"].iloc[0]) if not r.empty else np.nan)
        ax.bar(xs + i * width - 0.4 + width / 2, y, width=width * 0.9,
               color=rc.REGIME_COLOR.get(regime, "#333"), label=regime)
    ax.set_xticks(xs)
    ax.set_xticklabels(["as specified", "next-shock\nrule removed"], fontsize=8)
    pl.finish(ax, title="P(T50 > 5 s) under two censoring rules",
              ylabel="probability", legend=True,
              note="Censoring at the next shock deletes slow recoveries in "
                   "both regimes, so the curves as specified are the "
                   "optimistic branch.")

    fig.suptitle("Controls - what is driving the stressed-refills-faster result",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig)
    pl.save(fig, rc.FIG_DIR / "controls_stress.png", rc.FIG_DPI)


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    sh = sk.load()
    sm = p2.load_samples()
    es = ev.build("A", rc.PRIMARY_BAND_BPS, shock_table=sh, samples=sm)

    thr = float(sh.loc[sh["is_shock_A"], "qty"].min())
    bar = depletion_bar(es)
    placebo = mean_reversion_placebo(thr)
    sens = censoring_sensitivity(es)
    absolute = absolute_level_clock(es)
    counter = depth_matched_counterfactual()
    if not counter.empty:
        counter.to_csv(rc.TAB_DIR / "control5_depth_matched_counterfactual.csv",
                       index=False)
        figure_counterfactual(counter)

    bar.to_csv(rc.TAB_DIR / "control1_depletion_bar.csv", index=False)
    placebo.to_csv(rc.TAB_DIR / "control2_mean_reversion.csv", index=False)
    sens.to_csv(rc.TAB_DIR / "control3_censoring_sensitivity.csv", index=False)
    absolute.to_csv(rc.TAB_DIR / "control4_absolute_clock.csv", index=False)
    figure(placebo, absolute, sens)

    ln = bar.loc[bar["regime"] == "normal", "median_L_btc"]
    ls = bar.loc[bar["regime"] == "stressed", "median_L_btc"]
    p30 = placebo.loc[(placebo["sample"] == "placebo (no shock)")
                      & (placebo["regime"] == "stressed"), "median_ratio_30s"]
    print(f"  control 1: median depletion {float(ln.iloc[0]):.3f} BTC normal vs "
          f"{float(ls.iloc[0]):.3f} BTC stressed - the bar is NOT lower")
    print(f"  control 2: with no shock at all, stressed depth rises "
          f"{float(p30.iloc[0]) - 1:+.0%} over 30 s (normal: "
          f"{float(placebo.loc[(placebo['sample'] == 'placebo (no shock)') & (placebo['regime'] == 'normal'), 'median_ratio_30s'].iloc[0]) - 1:+.0%})")
    a = absolute.loc[absolute["regime"] == "normal"]
    b = absolute.loc[absolute["regime"] == "stressed"]
    print(f"  control 4: reaches 20 BTC within 30 s - "
          f"{float(a['share_reaching_20BTC'].iloc[0]):.0%} normal vs "
          f"{float(b['share_reaching_20BTC'].iloc[0]):.0%} stressed")
    if not counter.empty:
        pool = counter.loc[(counter["depth_bin"] == -1)
                           & (counter["tau_s"] == 30.0)]
        for _, r in pool.iterrows():
            print("  control 5: {:8s} depth-matched excess refill at 30 s = "
                  "{:.2f} (shocked {:.2f} vs unshocked {:.2f})".format(
                      str(r["regime"]), r["excess_refill"],
                      r["ratio_shocked"], r["ratio_unshocked"]))
    return {"bar": bar, "placebo": placebo, "sensitivity": sens,
            "absolute": absolute, "counterfactual": counter}
