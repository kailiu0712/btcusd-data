"""
Validation: the three headline figures under *single-condition* stress labels.

The binary stress rule is a vote of three conditions, one of which is low
visible depth.  That invites a fair objection: if depth is already in the
label, is the depth result endogenous?

This module answers it by rebuilding the four figures the deck leads on -
liquidation capacity, the order-flow decomposition, the durability of newly
posted liquidity, and spread recovery - under four labellings of the *same*
shocks:

    baseline_2of3     the rule as specified, for side-by-side reference
    volatility_only   sigma_60s > Q80          (no depth in the label)
    spread_only       spread > 1 tick          (no depth in the label)
    depth_only        D_5bps  < Q20            (depth alone)

The two middle labellings are the ones that matter.  If capacity, order flow
and durability still separate under a label that never looks at depth, the
result is not an artefact of the label.  If they only separate under
``depth_only``, it is.

Thresholds are the same numbers the composite rule uses, taken over the same
population of candidate seller-initiated aggressive orders across the whole
sample, so this is a decomposition of the existing rule rather than a new one.
Nothing upstream is re-run: Shock A is selected on absolute BTC size and the
horizon samples were written before any labelling, so every variant sees an
identical event set and identical measurements.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import plotting as pl

from . import lifecycle as lc
from . import pass2_windows as p2
from . import rpconfig as rc
from . import rpevents as ev
from . import shocks as sk
from . import stress as st
from . import t3_capacity as t3
from . import t4_lifecycle as t4
from . import secgrid as sg
from . import t5_newliq as t5
from . import t6_spread as t6

TEST = "validation"
TITLE = "Headline figures under single-condition stress labels"

VALIDATION_DIR = rc.RESULTS_DIR / "validation"

#: Labellings to run.  Each maps to (column, comparison, human description).
CONDITIONS = {
    "baseline_2of3": None,
    "volatility_only": ("vol_60s_bps", "gt", "sigma_60s above Q80"),
    "spread_only": ("spread_ticks", "gt", "quoted spread wider than 1 tick"),
    "depth_only": ("depth_bid_5bps", "lt", "visible bid depth within 5 bps below Q20"),
}


def thresholds() -> dict:
    """The same cut points the composite rule uses, on the same population."""
    pop = st.load()
    pop = pop.loc[pop["candidate"] & (pop["sign"] < 0)]
    return {
        "vol_60s_bps": float(np.nanquantile(pop["vol_60s_bps"], rc.VOL_Q)),
        "spread_ticks": float(np.nanquantile(pop["spread_ticks"], rc.SPREAD_Q)),
        "depth_bid_5bps": float(np.nanquantile(pop["depth_bid_5bps"], rc.DEPTH_Q)),
        "n_population": int(len(pop)),
    }


def relabel(table: pd.DataFrame, condition: str, thr: dict) -> np.ndarray:
    """Regime array for one labelling.  Two arms only, no intermediate."""
    if condition == "baseline_2of3":
        return table["regime"].to_numpy()
    col, op, _ = CONDITIONS[condition]
    v = table[col].to_numpy(np.float64)
    hot = v > thr[col] if op == "gt" else v < thr[col]
    return np.where(hot, "stressed", "normal").astype(object)


# ---------------------------------------------------------------------------


def _redirect(subdir: str):
    """Point the shared figure/table writers at a validation subdirectory."""
    fig = VALIDATION_DIR / subdir / "figures"
    tab = VALIDATION_DIR / subdir / "tables"
    fig.mkdir(parents=True, exist_ok=True)
    tab.mkdir(parents=True, exist_ok=True)
    old = (rc.FIG_DIR, rc.TAB_DIR)
    rc.FIG_DIR, rc.TAB_DIR = fig, tab
    return old


def _restore(old) -> None:
    rc.FIG_DIR, rc.TAB_DIR = old


def _spread_recovery(sh_labelled: pd.DataFrame, sm, grid: dict) -> pd.DataFrame:
    """Test 6's event study under the current labelling.

    Mirrors ``t6_spread.run`` but with the relabelled table and without the
    continuous-score arm, which has no meaning under a single condition.  Both
    shock definitions are produced: ``A`` is seller-initiated only and is the
    side-consistent one, ``A_all`` is the all-directions version the literature
    comparison uses.
    """
    curves, summaries = [], []
    for definition in ("A", "A_all"):
        flag = sh_labelled[f"is_shock_{definition}"].to_numpy()
        if flag.sum() < 50:
            continue
        base = sh_labelled.loc[flag]
        rows_all = np.flatnonzero(flag)
        taus_sec, mat_sec = t6.event_matrix(
            grid, base["exch_ns"].to_numpy(np.int64))
        taus_sub, mat_sub = t6.subsecond_matrix(sm, rows_all)

        groups = {"all": np.ones(len(base), dtype=bool)}
        for g in ("normal", "stressed"):
            groups[g] = (base["regime"] == g).to_numpy()

        for gname, m in groups.items():
            if m.sum() < 50:
                continue
            days = base["date"].to_numpy()[m]
            for taus, mat, res in ((taus_sec, mat_sec, "one_second"),
                                   (taus_sub, mat_sub, "subsecond")):
                c, sm_row = t6.summarise(taus, mat[m], gname, definition,
                                         gname, days, res)
                curves.append(c)
                summaries.append(sm_row)

    if not summaries:
        return pd.DataFrame(), pd.DataFrame()
    return pd.concat(curves, ignore_index=True), pd.DataFrame(summaries)


def _one(condition: str, sh: pd.DataFrame, sm, events: lc.AtomicEvents,
         tape: pd.DataFrame, thr: dict, grid: dict) -> dict:
    """Rebuild the three figures and their tables under one labelling."""
    es = ev.build("A", rc.PRIMARY_BAND_BPS, shock_table=sh, samples=sm)
    es.table["regime"] = relabel(es.table, condition, thr)

    old = _redirect(condition)
    try:
        # ---- Test 3: liquidation capacity -------------------------------
        cap = t3.capacity_table({rc.PRIMARY_BAND_BPS: es}, "A", "regime",
                                bootstrap=True)
        pre = t3.pre_shock_capacity(es, "regime")
        cap.to_csv(rc.TAB_DIR / "t3_capacity.csv", index=False)
        pre.to_csv(rc.TAB_DIR / "t3_capacity_pre_shock.csv", index=False)
        t3.figure_qstar(cap, pre, "A")

        # ---- Test 4: order-flow decomposition ---------------------------
        life = es.table.loc[es.table["lifecycle"]].reset_index(drop=True)
        dec = t4.decompose(events, life, "regime", "A", rc.PRIMARY_BAND_BPS)
        dec.to_csv(rc.TAB_DIR / "t4_decomposition.csv", index=False)
        t4.figure(dec, "A")

        # ---- Test 5: durability of new liquidity ------------------------
        cand = t5.candidates(tape, events, life["exch_ns"].to_numpy(np.int64))
        res = t5.classify(cand, events)
        new = t5.summarise(res, life, "A", "regime")
        new.to_csv(rc.TAB_DIR / "t5_new_liquidity.csv", index=False)
        t5.figure(new, "A")

        # ---- Test 6: spread recovery ------------------------------------
        sh_lab = sh.copy()
        sh_lab["regime"] = relabel(sh_lab, condition, thr)
        t6_curves, t6_fits = _spread_recovery(sh_lab, sm, grid)
        if not t6_fits.empty:
            t6_curves.to_csv(rc.TAB_DIR / "t6_spread_curves.csv", index=False)
            t6_fits.to_csv(rc.TAB_DIR / "t6_spread_fits.csv", index=False)
            for definition in ("A", "A_all"):
                if (t6_fits["definition"] == definition).any():
                    t6.figure(t6_curves, t6_fits, definition)
    finally:
        _restore(old)

    return _headline(condition, es, cap, dec, new, t6_fits, thr)


def _headline(condition: str, es: ev.EventSet, cap: pd.DataFrame,
              dec: pd.DataFrame, new: pd.DataFrame, t6_fits: pd.DataFrame,
              thr: dict) -> dict:
    """One row summarising whether the conclusion survives this labelling."""
    t = es.table
    row = {"labelling": condition,
           "description": ("at least 2 of 3 conditions"
                           if condition == "baseline_2of3"
                           else CONDITIONS[condition][2]),
           "n_normal": int((t["regime"] == "normal").sum()),
           "n_stressed": int((t["regime"] == "stressed").sum())}

    def _cap_at(group, tau):
        s = cap.loc[(cap["grouping"] == "regime") & (cap["group"] == group)]
        if s.empty:
            return np.nan
        k = (s["horizon_s"] - tau).abs().idxmin()
        return float(s.loc[k, "q_star_90_btc"])

    for tau in (1.0, 5.0):
        n, s = _cap_at("normal", tau), _cap_at("stressed", tau)
        row[f"qstar_normal_{tau:g}s"] = n
        row[f"qstar_stressed_{tau:g}s"] = s
        row[f"qstar_ratio_{tau:g}s"] = s / n if n else np.nan

    # median D(t-) by arm, to show how much the label pre-sorts on depth
    for arm in ("normal", "stressed"):
        m = (t["regime"] == arm).to_numpy()
        row[f"median_D_minus_{arm}"] = (float(np.median(es.d_minus[m]))
                                        if m.sum() else np.nan)
    row["D_minus_ratio"] = (row["median_D_minus_stressed"]
                            / row["median_D_minus_normal"]
                            if row["median_D_minus_normal"] else np.nan)

    def _flow(group, col, lo, hi):
        g = dec.loc[(dec["grouping"] == "regime") & (dec["group"] == group)]
        if g.empty:
            return np.nan
        w = g.loc[(g["tau_s"] >= lo) & (g["tau_s"] <= hi), col]
        return float(w.mean()) if len(w) else np.nan

    for arm in ("normal", "stressed"):
        row[f"add_post5s_{arm}"] = _flow(arm, "add_btc_per_s", 0, 5)
        row[f"cancel_post5s_{arm}"] = _flow(arm, "cancel_btc_per_s", 0, 5)
        row[f"net_pre5s_{arm}"] = (_flow(arm, "add_btc_per_s", -5, 0)
                                   - _flow(arm, "cancel_btc_per_s", -5, 0))

    for arm in ("normal", "stressed"):
        s = new.loc[(new["grouping"] == "regime") & (new["group"] == arm)
                    & (np.isclose(new["age_s"], 1.0))]
        row[f"P_rest_1s_{arm}"] = float(s["P_rest"].iloc[0]) if len(s) else np.nan
        row[f"n_orders_{arm}"] = int(s["n_orders"].iloc[0]) if len(s) else 0
    row["P_rest_ratio"] = (row["P_rest_1s_stressed"] / row["P_rest_1s_normal"]
                           if row["P_rest_1s_normal"] else np.nan)

    # Spread recovery: the all-directions, one-second fit the deck quotes.
    for arm in ("all", "normal", "stressed"):
        f = t6_fits.loc[(t6_fits["definition"] == "A_all")
                        & (t6_fits["group"] == arm)
                        & (t6_fits["resolution"] == "one_second")] \
            if not t6_fits.empty else pd.DataFrame()
        row[f"spread_T_s_{arm}"] = float(f["T_seconds"].iloc[0]) if len(f) else np.nan
        row[f"spread_peak_bps_{arm}"] = (float(f["peak_spread_bps"].iloc[0])
                                         if len(f) else np.nan)
        row[f"spread_baseline_bps_{arm}"] = (
            float(f["baseline_spread_bps"].iloc[0]) if len(f) else np.nan)
    row["spread_T_ratio"] = (row["spread_T_s_stressed"] / row["spread_T_s_normal"]
                             if row.get("spread_T_s_normal") else np.nan)
    return row


# ---------------------------------------------------------------------------


def volatility_timeline(thr: dict) -> pd.DataFrame:
    """Day-by-day realised volatility against the three external event labels.

    The three windows in ``prompt.md`` - whipsaw, directional downside, thin
    participation - arrive as assertions with no source attached.  They are
    validation labels, so the only thing that can be done with them is to ask
    whether Kraken's own realised volatility places those days where the label
    claims.  This figure is that test, on the volatility condition alone.
    """
    cand = st.load()
    cand = cand.loc[cand["candidate"] & (cand["sign"] < 0)].copy()
    cut = thr["vol_60s_bps"]
    cand["hot_vol"] = cand["vol_60s_bps"].to_numpy(np.float64) > cut

    daily = cand.groupby("date", observed=True).agg(
        n=("vol_60s_bps", "size"),
        share_hot=("hot_vol", "mean"),
        median_vol=("vol_60s_bps", "median"),
        p90_vol=("vol_60s_bps", lambda v: float(np.nanquantile(v, 0.90))),
        median_abs_ret=("abs_ret_60s_bps", "median"),
    ).reset_index()
    daily["lift_vs_sample"] = daily["share_hot"] / float(cand["hot_vol"].mean())

    pl.apply_style()
    fig, axes = pl.new_figure(2, 1, width=10.2, height=3.6)
    x = np.arange(len(daily))
    bands = [("whipsaw_29_30_jul", "#E67E22"),
             ("directional_downside_31_jul", "#8E44AD"),
             ("thin_participation_3_aug", "#16A085")]

    for ax, col, ylab, ttl in (
            (axes[0], "share_hot",
             f"share with sigma_60s > {cut:.3f} bps",
             "Share of candidate sells above the volatility cut, by day"),
            (axes[1], "median_vol", "median sigma_60s (bps)",
             "Median 60 s realised volatility, by day")):
        ax.plot(x, daily[col], "o-", color="#111827", lw=1.5, ms=4)
        for name, colour in bands:
            d0, d1 = rc.EXTERNAL_EVENTS[name]
            m = (daily["date"] >= d0) & (daily["date"] <= d1)
            if m.any():
                ax.axvspan(x[m][0] - 0.45, x[m][-1] + 0.45, color=colour,
                           alpha=0.22, lw=0, label=name.replace("_", " "))
        lo, hi = float(daily[col].min()), float(daily[col].max())
        pad = 0.45 * (hi - lo) if hi > lo else 1.0
        ax.set_ylim(min(lo, 0.0), hi + pad)
        ax.set_xticks(x[::2])
        ax.set_xticklabels(daily["date"][::2], rotation=60, ha="right",
                           fontsize=7)
        miss = np.flatnonzero(daily["date"].to_numpy() == "2026-07-15")
        if miss.size:
            ax.axvline(miss[0] - 0.5, color="#9CA3AF", ls="--", lw=1.0)
        pl.finish(ax, title=ttl, ylabel=ylab,
                  note="Shaded spans are the external event labels from the "
                       "prompt. They are hypotheses under test, never inputs. "
                       "The dashed line is the unreadable Jul 14.")
        if col == "share_hot":
            ax.axhline(float(cand["hot_vol"].mean()), color="#6B7280", ls=":",
                       lw=1.2)
            ax.legend(loc="upper center", ncol=3, fontsize=7, frameon=False)
    pl.layout(fig, hspace=0.95)

    out = VALIDATION_DIR / "volatility_only" / "figures"
    out.mkdir(parents=True, exist_ok=True)
    pl.save(fig, out / "stress_timeline_volatility.png", rc.FIG_DPI)
    daily.to_csv(VALIDATION_DIR / "volatility_only" / "tables"
                 / "volatility_by_day.csv", index=False)

    ev_rows = []
    overall = float(cand["hot_vol"].mean())
    for name, (d0, d1) in rc.EXTERNAL_EVENTS.items():
        g = cand.loc[(cand["date"] >= d0) & (cand["date"] <= d1)]
        if g.empty:
            continue
        ev_rows.append({
            "event": name, "start": d0, "end": d1, "n_candidates": len(g),
            "share_above_vol_cut": float(g["hot_vol"].mean()),
            "lift_vs_sample": float(g["hot_vol"].mean()) / overall,
            "median_vol_60s_bps": float(g["vol_60s_bps"].median()),
            "median_abs_ret_60s_bps": float(g["abs_ret_60s_bps"].median()),
            "rank_of_days_by_share": ", ".join(
                str(int(daily["share_hot"].rank(ascending=False)
                        [daily["date"] == dd].iloc[0]))
                for dd in sorted(g["date"].unique())),
        })
    ev = pd.DataFrame(ev_rows)
    ev["n_days_total"] = len(daily)
    ev.to_csv(VALIDATION_DIR / "volatility_only" / "tables"
              / "external_event_validation_volatility.csv", index=False)
    print("  volatility timeline:")
    print(f"    whole-sample share above the cut: {overall:.1%}")
    for _, r in ev.iterrows():
        print(f"    {r['event']:30s} share={r['share_above_vol_cut']:.1%} "
              f"lift={r['lift_vs_sample']:.2f}x  median sigma="
              f"{r['median_vol_60s_bps']:.3f} bps  "
              f"day rank(s) {r['rank_of_days_by_share']} of {len(daily)}")
    return ev


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    VALIDATION_DIR.mkdir(parents=True, exist_ok=True)
    thr = thresholds()
    print(f"  thresholds on {thr['n_population']:,} candidate sells: "
          f"sigma > {thr['vol_60s_bps']:.3f} bps, "
          f"spread > {thr['spread_ticks']:.0f} tick, "
          f"depth < {thr['depth_bid_5bps']:.2f} BTC")

    sh = sk.load()
    sm = p2.load_samples()
    tape = p2.load_lifecycle(lc.LIFECYCLE_LOAD_COLUMNS)
    events = lc.build(tape)
    grid = sg.load()

    rows = []
    for condition in CONDITIONS:
        rows.append(_one(condition, sh, sm, events, tape, thr, grid))
        r = rows[-1]
        print(f"  {condition:16s} n={r['n_normal']:4d}/{r['n_stressed']:4d} "
              f"Q*_90(1s) {r['qstar_normal_1s']:6.2f} vs "
              f"{r['qstar_stressed_1s']:5.2f} (ratio {r['qstar_ratio_1s']:.3f}) "
              f"| P_rest {r['P_rest_1s_normal']:.3f} vs "
              f"{r['P_rest_1s_stressed']:.3f} "
              f"| spread T {r['spread_T_s_normal']:.2f} vs "
              f"{r['spread_T_s_stressed']:.2f} s")

    volatility_timeline(thr)

    out = pd.DataFrame(rows)
    out.to_csv(VALIDATION_DIR / "single_condition_summary.csv", index=False)
    _write_readme(out, thr)
    print(f"  wrote {len(CONDITIONS)} figure sets to {VALIDATION_DIR}")
    return {"summary": out}


def _write_readme(out: pd.DataFrame, thr: dict) -> None:
    def g(cond, col, fmt="{:.2f}"):
        r = out.loc[out["labelling"] == cond]
        if r.empty or not np.isfinite(r[col].iloc[0]):
            return "n/a"
        return fmt.format(r[col].iloc[0])

    lines = [
        "# Validation: the headline figures under single-condition stress labels",
        "",
        "The binary stress rule is a vote of three conditions, one of which is "
        "low visible depth. If depth is already in the label, is the depth "
        "result endogenous? These four labellings of the **same** shocks "
        "answer that. `volatility_only` and `spread_only` never look at depth.",
        "",
        f"Thresholds are the composite rule's own, taken over "
        f"{thr['n_population']:,} candidate seller-initiated aggressive orders "
        f"across the whole sample: sigma > {thr['vol_60s_bps']:.3f} bps, "
        f"spread > {thr['spread_ticks']:.0f} tick, "
        f"depth < {thr['depth_bid_5bps']:.2f} BTC.",
        "",
        "Each subdirectory holds `figures/t3_capacity_A.png`, "
        "`figures/t4_decomposition_A.png`, `figures/t5_new_liquidity_A.png`, "
        "`figures/t6_spread_recovery_A_all.png` and "
        "`figures/t6_spread_recovery_A.png`, plus the tables behind them.",
        "",
        "A note on the two spread figures. `A_all` is the all-directions "
        "version the Schnaubelt comparison uses, and half its events are "
        "buyer-initiated - but the stress label's depth condition reads "
        "**bid**-side depth throughout, which is the wrong side for a buy. "
        "That matters most in the `depth_only` sleeve. `t6_spread_recovery_A` "
        "is seller-initiated only and carries no such asymmetry; use it for "
        "any regime claim about spreads.",
        "",
        "## Headline numbers",
        "",
        "| labelling | n normal / stressed | median D(t-) stressed / normal | "
        "Q*_90(1 s) stressed / normal | P_rest(1 s) stressed / normal | "
        "spread T (s) normal / stressed |",
        "|---|---|---|---|---|---|",
    ]
    for cond in CONDITIONS:
        r = out.loc[out["labelling"] == cond]
        if r.empty:
            continue
        r = r.iloc[0]
        lines.append(
            f"| {cond} | {int(r['n_normal']):,} / {int(r['n_stressed']):,} | "
            f"{g(cond, 'D_minus_ratio')} | {g(cond, 'qstar_ratio_1s', '{:.3f}')} | "
            f"{g(cond, 'P_rest_ratio')} | "
            f"{g(cond, 'spread_T_s_normal')} / {g(cond, 'spread_T_s_stressed')} |")
    lines += [
        "",
        "**How to read it.** A ratio below one means the stressed arm is worse. "
        "The `D_minus_ratio` column says how much each label pre-sorts on depth "
        "before any outcome is measured: `depth_only` sorts on it by "
        "construction, `volatility_only` and `spread_only` do not.",
        "",
    ]
    (VALIDATION_DIR / "README.md").write_text("\n".join(lines), encoding="utf-8")
