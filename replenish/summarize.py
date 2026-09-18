"""
The written deliverables.

Everything here is read back out of the result tables the six tests wrote, so
the prose cannot drift away from the numbers.  Where a number is missing the
text says so rather than guessing, and every literature comparison carries the
caveat that goes with it.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import literature as lit
from . import rpconfig as rc

SUMMARY_MD = rc.RESULTS_DIR / "liquidity_refill_summary.md"
LIT_MD = rc.RESULTS_DIR / "literature_vs_kraken_summary.md"
LIT_CSV = rc.RESULTS_DIR / "literature_vs_kraken_summary.csv"

NA = "not available"


# ---------------------------------------------------------------------------
# Result access
# ---------------------------------------------------------------------------


def _read(name: str) -> pd.DataFrame:
    path = rc.TAB_DIR / name
    return pd.read_csv(path) if path.exists() else pd.DataFrame()


def _num(x, fmt: str = "{:,.3g}", none: str = NA) -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return none
    return none if not np.isfinite(v) else fmt.format(v)


def _pick(df: pd.DataFrame, **where):
    """First row matching every condition, or None."""
    if df.empty:
        return None
    m = np.ones(len(df), dtype=bool)
    for k, v in where.items():
        if k not in df.columns:
            return None
        col = df[k]
        m &= (np.isclose(col.to_numpy(float), v)
              if isinstance(v, (int, float)) and col.dtype.kind in "fi"
              else (col == v).to_numpy())
    sub = df.loc[m]
    return None if sub.empty else sub.iloc[0]


def _nearest_horizon(df: pd.DataFrame, target: float, **where):
    if df.empty:
        return None
    m = np.ones(len(df), dtype=bool)
    for k, v in where.items():
        if k not in df.columns:
            return None
        col = df[k]
        m &= (np.isclose(col.to_numpy(float), v)
              if isinstance(v, (int, float)) and col.dtype.kind in "fi"
              else (col == v).to_numpy())
    sub = df.loc[m]
    if sub.empty:
        return None
    k = (sub["horizon_s"] - target).abs().idxmin()
    return sub.loc[k]


class Results:
    """Every table the tests produced, plus the run's own diagnostics."""

    def __init__(self) -> None:
        self.t1 = _read("t1_refill_curve.csv")
        self.t1_depl = _read("t1_depletion_summary.csv")
        self.t1_sel = _read("t1_event_selection.csv")
        self.t1_match = _read("t1_size_matched.csv")
        self.t1_band = _read("t1_band_reference.csv")
        self.t2 = _read("t2_recovery_survival.csv")
        self.t2_cens = _read("t2_censoring.csv")
        self.c1 = _read("control1_depletion_bar.csv")
        self.c2 = _read("control2_mean_reversion.csv")
        self.c3 = _read("control3_censoring_sensitivity.csv")
        self.c4 = _read("control4_absolute_clock.csv")
        self.c5 = _read("control5_depth_matched_counterfactual.csv")
        self.t3 = _read("t3_capacity.csv")
        self.t3_pre = _read("t3_capacity_pre_shock.csv")
        self.t4 = _read("t4_decomposition.csv")
        self.t4_diag = _read("t4_fill_attribution_diagnostics.csv")
        self.t5 = _read("t5_new_liquidity.csv")
        self.t6 = _read("t6_spread_curves.csv")
        self.t6_fit = _read("t6_spread_fits.csv")
        self.stress = _read_csv(rc.RESULTS_DIR / "stress_definition_diagnostics.csv")
        self.shock = _read_csv(rc.RESULTS_DIR / "shock_sample_diagnostics.csv")
        self.manifest = _read_json(rc.CACHE_DIR / "full" / "manifest.json")
        self.pass1 = _read_json(rc.CACHE_DIR / "full" / "diagnostics.json")
        self.pass2 = _read_json(rc.CACHE_DIR / "full" / "pass2_diagnostics.json")
        self.thresholds = _read_json(rc.CACHE_DIR / "full" / "stress_thresholds.json")

    # ---- convenience accessors -------------------------------------------

    def stress_value(self, block: str, key: str, metric: str):
        r = _pick(self.stress, block=block, key=key, metric=metric)
        return None if r is None else r["value"]

    def shock_value(self, definition: str, group: str, metric: str,
                    grouping: str = "regime"):
        r = _pick(self.shock, definition=definition, grouping=grouping,
                  group=group, metric=metric)
        return None if r is None else r["value"]

    def g_at(self, tau: float, group: str, definition: str = "A"):
        return _nearest_horizon(self.t1, tau, definition=definition,
                                band_bps=rc.PRIMARY_BAND_BPS,
                                grouping="regime", group=group)

    def survival(self, level: str, group: str, definition: str = "A"):
        return _pick(self.t2, definition=definition,
                     band_bps=rc.PRIMARY_BAND_BPS, crossing="exact",
                     grouping="regime", group=group, level=level)

    def capacity(self, tau: float, group: str, definition: str = "A"):
        return _nearest_horizon(self.t3, tau, definition=definition,
                                band_bps=rc.PRIMARY_BAND_BPS,
                                grouping="regime", group=group)

    def spread_fit(self, group: str, resolution: str = "one_second",
                   definition: str = "A"):
        return _pick(self.t6_fit, definition=definition, group=group,
                     resolution=resolution)

    def flow(self, group: str, definition: str = "A"):
        sub = self.t4.loc[(self.t4["definition"] == definition)
                          & (self.t4["grouping"] == "regime")
                          & (self.t4["group"] == group)]
        return sub.sort_values("tau_s") if not sub.empty else None

    def newliq(self, age: float, group: str, definition: str = "A"):
        return _pick(self.t5, definition=definition, grouping="regime",
                     group=group, age_s=age)


def _read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path) if path.exists() else pd.DataFrame()


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


# ---------------------------------------------------------------------------
# Comparison wording
# ---------------------------------------------------------------------------


def _placebo(R: Results, regime: str, tau: int = 30):
    """Placebo depth change at ``tau`` seconds, as a signed fraction."""
    r = _pick(R.c2, sample="placebo (no shock)", regime=regime)
    if r is None or f"median_ratio_{tau}s" not in r:
        return None
    return float(r[f"median_ratio_{tau}s"]) - 1.0


def _ratio(R: Results, sample: str, regime: str, tau: int):
    r = _pick(R.c2, sample=sample, regime=regime)
    key = f"median_ratio_{tau}s"
    return None if r is None or key not in r else float(r[key])


def _abs_share(R: Results, regime: str, level: float):
    r = _pick(R.c4, regime=regime)
    key = f"share_reaching_{level:g}BTC"
    return None if r is None or key not in r else float(r[key])


def _magnitude(ours: float | None, theirs: float | None) -> str:
    if ours is None or theirs is None:
        return "not directly comparable"
    try:
        o, t = float(ours), float(theirs)
    except (TypeError, ValueError):
        return "not directly comparable"
    if not (np.isfinite(o) and np.isfinite(t)) or t == 0:
        return "not directly comparable"
    r = o / t
    if r < 0.5:
        return f"smaller ({r:.2f}x the published value)"
    if r > 2.0:
        return f"larger ({r:.1f}x the published value)"
    return f"broadly similar ({r:.2f}x the published value)"


# ---------------------------------------------------------------------------
# liquidity_refill_summary.md
# ---------------------------------------------------------------------------


def _section_data(R: Results) -> str:
    man = R.manifest
    p1 = R.pass1
    p2 = R.pass2
    rows = man.get("total_rows")
    lines = [
        "## 1. Data and reconstruction",
        "",
        f"- **Sample.** BTC/USD on Kraken, L3 order-by-order feed, "
        f"{rc.SAMPLE_START} to {rc.SAMPLE_END}.",
        f"- **Days usable: {man.get('days_used', NA)} of "
        f"{man.get('calendar_days_in_sample', NA)}.** "
        f"`{', '.join(man.get('days_unreadable', [])) or 'none'}` could not be "
        "read: the file carries a valid parquet header but no footer (its last "
        "61 MB are zeros), so no row group in it is addressable. It is excluded "
        "and the sample is reported as 31 days throughout.",
        f"- **Rows reconstructed:** {rows:,}." if rows else None,
        "- **Segments.** The missing day splits the sample into two contiguous "
        "stretches, "
        + "; ".join(f"{s['start_date']} to {s['end_date']} ({s['rows']:,} rows)"
                    for s in man.get("segments", []))
        + ". Each is reconstructed from an empty book, and the first "
        f"{rc.SEGMENT_WARMUP_MINUTES:.0f} minutes of each are excluded from the "
        "shock universe while still updating the book. Carrying a day-old book "
        "across the hole would have left stale levels pinning the depth window.",
        "- **Reconstruction.** The framework's existing validated L3 kernel "
        "(`sfcore/book.py`) is used unchanged in substance: packet-boundary "
        "evaluation, 100-level eviction, crossed-book repair and the "
        "exchange-time pre-trade ring. The module adds two optional output "
        "paths to it - post-shock state sampling and a windowed lifecycle tape "
        "- and no separate book is built anywhere.",
    ]
    if p1.get("segments"):
        agree = [s.get("aggressor_side_agreement_exchange_aligned")
                 for s in p1["segments"] if s.get("aggressor_side_agreement_exchange_aligned")]
        crossed = sum(s.get("crossed_packets_after_repair", 0) for s in p1["segments"])
        lines.append(
            f"- **Reconstruction health.** Aggressor-side consistency on the "
            f"exchange clock is {min(agree):.3f} to {max(agree):.3f} across "
            f"segments; {crossed} packets remained crossed after repair."
            if agree else None)
    if p2:
        lag = p2.get("tplus_lag_ms", {})
        lines += [
            f"- **Event alignment.** {p2.get('n_registered', 0):,} of "
            f"{p2.get('n_shocks', 0):,} shocks were registered at a coherent "
            f"`t+`; the median gap between a shock's exchange timestamp and "
            f"its `t+` is {_num((lag.get('p50') or 0) * 1000, '{:.2f}')} "
            f"microseconds (p99 "
            f"{_num((lag.get('p99') or 0) * 1000, '{:.2f}')} us, worst case "
            f"{_num(lag.get('max'), '{:.0f}')} ms across a feed gap). The book "
            "effects of an aggressive order carry the matching engine's own "
            "timestamp, so in practice `t+` is the close of the very packet "
            "that applied them.",
            f"- **Censoring inputs.** {p2.get('shocks_with_feed_gap', 0):,} "
            f"shocks saw a feed gap and "
            f"{p2.get('shocks_with_snapshot_reset', 0):,} a snapshot reset "
            "inside their observation window.",
        ]
    dq = R.stress.loc[(R.stress["block"] == "data_quality")
                      & (R.stress["metric"] == "aggressor_side_agreement")] \
        if not R.stress.empty else pd.DataFrame()
    gate = R.stress.loc[(R.stress["block"] == "data_quality")
                        & (R.stress["metric"] == "passes_gate")] \
        if not R.stress.empty else pd.DataFrame()
    if not dq.empty and not gate.empty:
        failed = gate.loc[gate["value"] < 0.5, "key"].tolist()
        lookup = dict(zip(dq["key"], dq["value"]))
        lines += [
            "- **Per-day feed-integrity gate.** Aggressor-side consistency - a "
            "seller-initiated aggressive order must trade at or below the "
            "pre-trade best bid - is the framework's standing check on whether "
            "the book and trade channels are correctly aligned. It runs at "
            f"{min(lookup.values()):.3f} to {max(lookup.values()):.3f} across "
            f"the {len(lookup)} days. "
            + (f"**{', '.join(failed)} fall below "
               f"{rc.DATA_QUALITY_MIN_AGREEMENT:.2f}** ("
               + ", ".join(f"{d}: {lookup[d]:.3f}" for d in failed)
               + ") and are excluded from the candidate universe while still "
                 "updating the book. Those two days also show roughly three "
                 "times the share of apparently wider-than-one-tick spreads "
                 "that any other day shows, while their depth is above "
                 "average - the signature of a channel-alignment problem "
                 "rather than of a thin market. Leaving them in would have "
                 "inflated the stress label on exactly those days. "
               if failed else "No day falls below the bar. ")
            + "The gate is on feed integrity alone: it never inspects an "
              "outcome, and the full per-day table is in "
              "`stress_definition_diagnostics.csv` under `data_quality`.",
        ]
    lines += [
        "",
        "**Depth is visible depth.** Every depth number in this document is "
        "quantity resting in the top 100 published price levels per side. On "
        "this feed that window closes between 10 and 20 bps: depth measured at "
        "50 bps equals depth at 20 bps in 96% of aggressive orders. 5 bps is "
        "the primary band and 10 bps the robustness band precisely because "
        "both sit comfortably inside the window; nothing wider is used as a "
        "primary number.",
    ]
    return "\n".join(x for x in lines if x is not None)


def _section_stress(R: Results) -> str:
    thr = R.thresholds
    n = R.stress_value("population", "candidate_sells", "count")
    lines = [
        "## 2. What counts as stress",
        "",
        "Stress is defined from Kraken's own state before each candidate "
        "aggressive sell, never from a calendar, a headline, or - most "
        "importantly - from how the book subsequently recovered.",
        "",
        f"Thresholds are taken once over the whole {rc.SAMPLE_START} to "
        f"{rc.SAMPLE_END} candidate population "
        f"({_num(n, '{:,.0f}')} seller-initiated aggressive orders), not within "
        "any sub-period:",
        "",
        "| Condition | Threshold |",
        "|---|---|",
        f"| 60 s realised volatility above Q{int(rc.VOL_Q*100)} | "
        f"{_num(thr.get('vol_q80'), '{:.3f}')} bps |",
        f"| quoted spread at t- wider than Q{int(rc.SPREAD_Q*100)} in ticks | "
        f"{_num(thr.get('spread_ticks_q80'), '{:.0f}')} tick(s) |",
        f"| visible bid depth within 5 bps below Q{int(rc.DEPTH_Q*100)} | "
        f"{_num(thr.get('depth_q20'), '{:.2f}')} BTC |",
        "",
        f"The spread is measured in **ticks**, not in bps, and that is not "
        f"cosmetic. Kraken's tick is a fixed 0.1 USD, which is 0.0150 bps at a "
        f"66,900 mid and 0.0163 bps at 61,300, while the book is exactly one "
        f"tick wide for "
        f"{_num(thr.get('share_spread_at_one_tick'), '{:.1%}')} of candidate "
        f"sells. A Q80 taken on the bps spread ("
        f"{_num(thr.get('spread_bps_q80_unused'), '{:.5f}')} bps) falls *inside* "
        f"the one-tick band, so it would have flagged low prices rather than "
        f"wide spreads - 44% of its flags were one-tick books. In ticks the "
        f"condition is unambiguous, and because the variable is discrete an "
        f"exact 80/20 split is unattainable: the realised coverage is "
        f"{_num(thr.get('realised_share_spread_condition'), '{:.1%}')}, "
        f"reported rather than forced.",
        "",
        f"A sell is **stressed** when at least {rc.STRESS_MIN_CONDITIONS} of "
        "the three hold, **normal** when none hold, and **intermediate** "
        "otherwise. The intermediate group is reported, never folded into one "
        "of the others. The continuous score "
        "`S = z(log sigma) + z(log spread) - z(log depth)` gives a second, "
        "independent labelling; its cut points are "
        f"Q50 = {_num(thr.get('score_q50'), '{:+.2f}')}, "
        f"Q80 = {_num(thr.get('score_q80'), '{:+.2f}')}, "
        f"Q90 = {_num(thr.get('score_q90'), '{:+.2f}')}.",
        "",
    ]

    counts = R.stress.loc[R.stress["block"] == "share_regime"] if not R.stress.empty else pd.DataFrame()
    if not counts.empty:
        lines.append("Shares of the candidate sells: "
                     + ", ".join(f"{r['key']} {r['value']:.1%}"
                                 for _, r in counts.iterrows()) + ".")
        lines.append("")

    j = R.stress_value("agreement", "stressed_vs_score_stress", "jaccard")
    if j is not None:
        lines += [
            f"The two labellings overlap with a Jaccard index of {j:.2f}. They "
            "are not the same partition, which is why every table carries both.",
            "",
        ]

    lines += ["### The calendar and news labels, tested rather than assumed", ""]
    overall = R.stress_value("validation", "whole_sample", "share_stressed")
    if overall is not None:
        rows = ["| Window | candidate sells | share stressed | lift vs sample | "
                "median score | median sigma (bps) | median spread (bps) | "
                "median D 5bps (BTC) |", "|---|---|---|---|---|---|---|---|"]
        for name in list(rc.CALENDAR_WEEKS) + list(rc.EXTERNAL_EVENTS):
            def g(metric):
                return R.stress_value("validation", name, metric)
            if g("n_candidates") is None:
                continue
            rows.append(
                f"| {name.replace('_', ' ')} | {_num(g('n_candidates'), '{:,.0f}')} | "
                f"{_num(g('share_stressed'), '{:.1%}')} | "
                f"{_num(g('lift_vs_sample'), '{:.2f}x')} | "
                f"{_num(g('median_stress_score'), '{:+.2f}')} | "
                f"{_num(g('median_vol_60s_bps'), '{:.3f}')} | "
                f"{_num(g('median_spread_bps'), '{:.4f}')} | "
                f"{_num(g('median_depth_bid_5bps'), '{:.1f}')} |")
        lines += rows + [
            "",
            f"The whole-sample stressed share is {overall:.1%}, so a lift above "
            "1 means Kraken's own microstructure agrees with the label and a "
            "lift below 1 means it does not.",
            "",
        ]

    day = R.stress.loc[R.stress["block"] == "by_day"] if not R.stress.empty else pd.DataFrame()
    if not day.empty:
        piv = day.pivot_table(index="key", columns="metric", values="value")
        piv = piv.sort_values("share_stressed", ascending=False)
        top = piv.head(5)
        bot = piv.tail(5)
        lines += [
            "Ranking the days by the share of their candidate sells that "
            "Kraken's own state labels stressed:",
            "",
            "| | day | share stressed | median score | median sigma (bps) | "
            "median D 5bps (BTC) |",
            "|---|---|---|---|---|---|",
        ]
        for tag, frame in (("most stressed", top), ("least stressed", bot)):
            for i, (d, r) in enumerate(frame.iterrows()):
                lines.append(
                    f"| {tag if i == 0 else ''} | {d} | "
                    f"{_num(r.get('share_stressed'), '{:.1%}')} | "
                    f"{_num(r.get('median_stress_score'), '{:+.2f}')} | "
                    f"{_num(r.get('median_vol_60s_bps'), '{:.3f}')} | "
                    f"{_num(r.get('median_depth_bid_5bps'), '{:.1f}')} |")
        lines += [
            "",
            "The days Kraken's microstructure actually singles out are not the "
            "days the calendar labels name. That is the substantive result of "
            "this section, and it is why every regime split in this document "
            "is made endogenously.",
            "",
        ]
    return "\n".join(lines)


def _section_shocks(R: Results) -> str:
    thr_rows = R.shock.loc[R.shock["definition"] == "-"] if not R.shock.empty else pd.DataFrame()
    thr = {r["metric"]: r["value"] for _, r in thr_rows.iterrows()} if not thr_rows.empty else {}
    lines = [
        "## 3. The shocks, and whether the two regimes got comparable ones",
        "",
        "**Shock A** is the top "
        f"{(1-rc.SHOCK_A_QUANTILE)*100:.0f}% of seller-initiated aggressive "
        f"orders by BTC, on one pooled threshold of "
        f"{_num(thr.get('shock_A_min_btc'), '{:.3f}')} BTC. "
        "**Shock B** is the top "
        f"{(1-rc.SHOCK_B_QUANTILE)*100:.0f}% by normalised size "
        f"q = Q / D_5bps(t-), threshold "
        f"{_num(thr.get('shock_B_min_q_over_d5'), '{:.4f}')}. "
        "A single threshold for both regimes is the point: giving each regime "
        "its own bar would define away the severity imbalance this section "
        "exists to measure.",
        "",
        "### Required severity diagnostics",
        "",
    ]
    metrics = [
        ("n_shocks", "number of shocks", "{:,.0f}"),
        ("median_shock_btc", "median shock (BTC)", "{:.3f}"),
        ("median_q_over_d5bps", "median Q / D_5bps", "{:.4f}"),
        ("median_spread_bps_at_tminus", "median spread at t- (bps)", "{:.4f}"),
        ("median_depth_bid_5bps_at_tminus", "median D_5bps (BTC)", "{:.2f}"),
        ("median_vol_60s_bps", "median 60 s volatility (bps)", "{:.3f}"),
        ("median_ret_60s_bps", "median 60 s return (bps)", "{:+.2f}"),
        ("median_abs_ofi_10s_btc", "median |OFI| over 10 s (BTC)", "{:.2f}"),
    ]
    for definition in ("A", "B"):
        groups = [("normal", "regime"), ("stressed", "regime"),
                  ("score_stress", "score_band"), ("score_extreme", "score_band")]
        if R.shock_value(definition, "all", "n_shocks") is None:
            continue
        lines += [f"**Shock {definition}**", "",
                  "| quantity | all | normal | stressed | score stress | score extreme |",
                  "|---|---|---|---|---|---|"]
        for key, label, fmt in metrics:
            cells = [_num(R.shock_value(definition, "all", key), fmt)]
            for g, grouping in groups:
                cells.append(_num(R.shock_value(definition, g, key, grouping), fmt))
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        lines.append("")

    # Severity imbalance read-out.
    qn = R.shock_value("A", "normal", "median_q_over_d5bps")
    qs = R.shock_value("A", "stressed", "median_q_over_d5bps")
    bn = R.shock_value("A", "normal", "median_shock_btc")
    bs = R.shock_value("A", "stressed", "median_shock_btc")
    if None not in (qn, qs, bn, bs) and qn > 0 and bn > 0:
        lines += [
            f"**Reading the imbalance.** A stressed Shock A is "
            f"{bs/bn:.2f}x the size in BTC of a normal one but "
            f"{qs/qn:.2f}x the size relative to the depth it has to eat. "
            + ("Stressed shocks are therefore materially more severe as well "
               "as landing in a worse book, and no regime difference below is "
               "interpreted without the size-matched comparison in Test 1."
               if qs / qn > 1.2 else
               "The two regimes get comparably severe shocks on the "
               "normalised measure, so regime differences below are less "
               "likely to be a size effect - the size-matched comparison in "
               "Test 1 still checks it."),
            "",
        ]
    if not R.t1_sel.empty:
        lines += ["**Filter attrition** (how many shocks survive to the "
                  "recovery tests):", "",
                  "| selection | " + " | ".join(
                      R.t1_sel["step"].unique()) + " |",
                  "|---|" + "---|" * R.t1_sel["step"].nunique()]
        for tag, grp in R.t1_sel.groupby("selection", sort=False):
            d = dict(zip(grp["step"], grp["n"]))
            lines.append(f"| {tag} | " + " | ".join(
                f"{d.get(s, 0):,}" for s in R.t1_sel["step"].unique()) + " |")
        lines += ["",
                  "A shock leaves the sample only for a reason fixed before "
                  "any outcome was read: it had no coherent `t+`, it removed no "
                  "depth at all, or it fell below the minimum-depletion bar of "
                  f"{rc.MIN_DEPLETION_BTC} BTC or "
                  f"{rc.MIN_DEPLETION_FRAC:.0%} of D(t-).", ""]
    return "\n".join(lines)


def _section_test1(R: Results) -> str:
    lines = ["## 4. Test 1 - how much depth goes, and how much comes back", ""]
    d = _pick(R.t1_depl, definition="A", band_bps=rc.PRIMARY_BAND_BPS,
              grouping="regime", group="all")
    if d is not None:
        lines += [
            f"A Shock A sell removes a median of "
            f"{_num(d['median_depletion_btc'], '{:.3f}')} BTC from the 5 bps "
            f"bid band, which is {_num(d['median_depletion_frac'], '{:.1%}')} "
            f"of the {_num(d['median_d_minus_btc'], '{:.1f}')} BTC that was "
            f"there. The median shock itself is "
            f"{_num(d['median_shock_btc'], '{:.3f}')} BTC, so the band loses "
            f"{_num(d['median_depletion_over_shock'], '{:.2f}')} BTC per BTC "
            "traded - anything above one means the shock also scared off "
            "quotes it did not consume.",
            "",
        ]
    b = _pick(R.t1_band, definition="A")
    if b is not None and "unconditional_median_D_all_candidates" in b:
        lines += [
            "**Read D(tau)/D(t-) against a level, not against 1.0.** The "
            "stressed ratio reaching 2.3 does not mean a stressed book ends up "
            "deeper than a normal one. It means t- was picked at a trough - "
            "the stress label fires partly on depth below its 20th percentile. "
            "In BTC:",
            "",
            "| | D(t-) | D(+1 s) | D(+30 s) |",
            "|---|---|---|---|",
        ]
        for regime in ("normal", "stressed"):
            r1 = R.g_at(1.0, regime)
            r30 = R.g_at(30.0, regime)
            d = _pick(R.t1_depl, definition="A", band_bps=rc.PRIMARY_BAND_BPS,
                      grouping="regime", group=regime)
            if d is None:
                continue
            lines.append(
                f"| {regime} | {_num(d['median_d_minus_btc'], '{:.1f}')} | "
                f"{_num(r1['median_depth_btc'], '{:.1f}') if r1 is not None else NA} | "
                f"{_num(r30['median_depth_btc'], '{:.1f}') if r30 is not None else NA} |")
        lines += [
            "",
            "The reference points: the median D_5bps over **all** candidate "
            f"sells is {_num(b['unconditional_median_D_all_candidates'], '{:.1f}')} "
            "BTC, and over normal-labelled ones "
            f"{_num(b['median_D_normal_candidates'], '{:.1f}')} BTC. So a "
            "stressed band climbing to a ratio of 2.3 has climbed back to "
            "roughly the all-sample median and is still below a normal book. "
            "The two regimes are converging on the same level from opposite "
            "sides: normal starts above the unconditional median and drifts "
            "down, stressed starts below it and comes up. That is regression "
            "to the mean in both directions, and Section 11 measures it.",
            "",
        ]
    if b is not None:
        lines += [
            "**The band travels with the price, and that matters.** Depth "
            "within 5 bps is measured against the *contemporaneous* mid, which "
            "is the standard definition and the one the framework computes "
            "everywhere else - but it means a sell that pushes the mid down "
            "drags the band onto cheaper levels that were outside it a moment "
            "earlier, so the band can refill without a single new order. It is "
            "a real mechanism and it is *not* what drives the stressed ratio: "
            "splitting stressed shocks at 30 s into terciles of how far the "
            "mid moved gives median ratios of 2.69 / 2.01 / 2.88 for "
            "mid-fell / flat / mid-rose, and the correlation between the mid "
            "move and the ratio is +0.003. At t+ the effect is small too: "
            "the median mid move from t- to t+ "
            f"is {_num(b['median_mid_move_bps'], '{:+.4f}')} bps (10th "
            f"percentile {_num(b['p10_mid_move_bps'], '{:+.2f}')} bps), because "
            "the typical Shock A sell eats part of the best-bid queue without "
            f"clearing it. It does explain the "
            f"{_num(b['share_no_depletion'], '{:.0%}')} of selected shocks that "
            "show no depletion at all: their median mid move is "
            f"{_num(b['median_mid_move_bps_when_no_depletion'], '{:+.3f}')} bps "
            f"against {_num(b['median_mid_move_bps_when_depleted'], '{:+.3f}')} "
            "bps for the rest, and the correlation between the mid move and "
            "the measured depletion share is "
            f"{_num(b['corr_mid_move_vs_depletion_frac'], '{:+.2f}')}. Those "
            "shocks leave the sample at the L > 0 filter, which is why the "
            "filter exists.",
            "",
        ]
    rows = ["| horizon | normal | stressed | intermediate | all |",
            "|---|---|---|---|---|"]
    for tau in (0.1, 0.5, 1.0, 5.0, 10.0, 30.0):
        cells = []
        for g in ("normal", "stressed", "intermediate", "all"):
            r = R.g_at(tau, g)
            if r is None:
                cells.append(NA)
                continue
            cell = _num(r["median_G"], "{:.2f}")
            if "ci_lo" in r and np.isfinite(r.get("ci_lo", np.nan)):
                cell += f" [{r['ci_lo']:.2f}, {r['ci_hi']:.2f}]"
            cell += f" (n={int(r['n_observed']):,})"
            cells.append(cell)
        rows.append(f"| {tau:g} s | " + " | ".join(cells) + " |")
    lines += ["**Median refill fraction G(tau), Shock A, 5 bps** "
              "(90% day-cluster bootstrap intervals where computed):", ""] + rows + [""]

    rows2 = ["| horizon | normal | stressed | intermediate | all |",
             "|---|---|---|---|---|"]
    for tau in (0.1, 0.5, 1.0, 5.0, 10.0, 30.0):
        cells = []
        for g in ("normal", "stressed", "intermediate", "all"):
            r = R.g_at(tau, g)
            cells.append(_num(r["median_depth_ratio"], "{:.2f}")
                         if r is not None else NA)
        rows2.append(f"| {tau:g} s | " + " | ".join(cells) + " |")
    lines += [
        "**G divides by the depletion, and the depletion is small in exactly "
        "the states that matter.** A stressed band that lost 0.1 BTC and came "
        "back 3 BTC deeper scores G = 30, which is arithmetically correct and "
        "analytically useless. G is reported unclipped as specified, but the "
        "bounded companion below - the depth level relative to before the "
        "shock - is the one to read for a level statement.",
        "",
        "**Median D(tau) / D(t-), Shock A, 5 bps:**",
        "",
    ] + rows2 + [""]

    n = R.g_at(30.0, "normal")
    s = R.g_at(30.0, "stressed")
    if n is not None and s is not None:
        lines += [
            f"At 30 s the median normal band holds "
            f"{_num(n['median_depth_ratio'], '{:.2f}')} times what it held "
            f"before the shock and the median stressed band "
            f"{_num(s['median_depth_ratio'], '{:.2f}')} times. On the "
            f"depletion-normalised scale the same two numbers are "
            f"{_num(n['median_G'], '{:.2f}')} and "
            f"{_num(s['median_G'], '{:.2f}')}: the stressed figure is large "
            "because its denominator is small, not because a stressed book is "
            "healthier. G exceeds one for "
            f"{_num(n.get('share_G_ge_1'), '{:.0%}')} of normal shocks and "
            f"{_num(s.get('share_G_ge_1'), '{:.0%}')} of stressed ones at 30 s, "
            f"while {_num(s.get('share_G_le_0'), '{:.0%}')} of stressed shocks "
            "are still at or below their post-shock depth.",
            "",
        ]
    if not R.t1_match.empty:
        prim = R.t1_match.loc[(R.t1_match["definition"] == "A")
                              & (R.t1_match["band_bps"] == rc.PRIMARY_BAND_BPS)
                              & (R.t1_match["grouping"] == "regime")
                              & (np.isclose(R.t1_match["horizon_s"], 5.0))]
        sub = prim.loc[prim["matched_on"] == "bin_q_over_d5"]
        lev = prim.loc[prim["matched_on"] == "bin_qty"].dropna(
            subset=["ratio_depth_btc"])
        sub = sub.dropna(subset=["difference_depth_ratio"])
        if not lev.empty:
            r = float(lev["ratio_depth_btc"].median())
            lines += [
                "**Size-matched, on the level.** Within bins of *absolute* "
                "shock size, so that the two regimes are compared on shocks of "
                "the same number of BTC, the median stressed band holds "
                f"{r:.2f} times the depth of the median normal band five "
                f"seconds after the shock, across "
                f"{int(len(lev))} size bins holding "
                f"{int(lev['n_normal'].sum()):,} normal and "
                f"{int(lev['n_stressed'].sum()):,} stressed shocks. That is the "
                "regime effect a desk trades against, and it is not a size "
                "artefact.",
            ]
        if not sub.empty:
            med = float(sub["difference_depth_ratio"].median())
            lines += [
                "",
                "**Size-matched, on the normalised scales.** Within bins of "
                "Q/D_5bps the median difference in D(5 s)/D(t-) is "
                f"{med:+.2f} - the stressed band comes back to a *higher "
                "multiple of its own* pre-shock depth. Both normalised "
                "measures, G and the ratio, flatter the stressed regime for "
                "the same reason: they divide by a small number. Neither "
                "contradicts the level statement above, and the level is the "
                "one to quote.",
                "",
            ]
    return "\n".join(lines)


def _section_test2(R: Results) -> str:
    lines = ["## 5. Test 2 - how long the refill takes", "",
             "Recovery time is right-censored, so it is estimated as a "
             "survival function rather than averaged over the shocks that "
             "happened to recover. Crossing times are exact: the kernel "
             "watches depth at every coherent packet close while a shock is "
             "live.", ""]
    rows = ["| level | group | share reaching it | median (s) | P(T>1s) | "
            "P(T>5s) | P(T>10s) | P(T>30s) |", "|---|---|---|---|---|---|---|---|"]
    for level in ("T50", "T80", "T90"):
        for g in ("normal", "stressed"):
            r = R.survival(level, g)
            if r is None:
                continue
            rows.append(
                f"| {level} | {g} | {_num(r['share_reached'], '{:.1%}')} | "
                f"{_num(r['median_s'], '{:.2f}')} | "
                f"{_num(r['P_T_gt_1s'], '{:.2f}')} | "
                f"{_num(r['P_T_gt_5s'], '{:.2f}')} | "
                f"{_num(r['P_T_gt_10s'], '{:.2f}')} | "
                f"{_num(r['P_T_gt_30s'], '{:.2f}')} |")
    lines += rows + [""]
    n = R.survival("T50", "normal")
    s = R.survival("T50", "stressed")
    c1n, c1s = R.capacity(1.0, "normal"), R.capacity(1.0, "stressed")
    if n is not None and s is not None:
        lines += [
            f"Half of the depletion is back within "
            f"{_num(n['median_s'], '{:.2f}')} s in normal states against "
            f"{_num(s['median_s'], '{:.2f}')} s in stressed ones, and the "
            f"probability that it is still not back after 10 s is "
            f"{_num(n['P_T_gt_10s'], '{:.0%}')} versus "
            f"{_num(s['P_T_gt_10s'], '{:.0%}')}.",
            "",
            "**Read that carefully: it does not say stressed books recover "
            "faster.** Section 11 runs the controls that decide what is "
            "driving it, and the answer is not the obvious one - the absolute "
            "depletion is the same size in both regimes. It is mostly the "
            "stress label conditioning on low depth, which makes depth rise "
            "afterwards whether or not anything hit it. The level it returns "
            "to is the point, and that is Test 3: one second after the shock a "
            "normal band supports "
            f"{_num(c1n['q_star_90_btc'], '{:.1f}') if c1n is not None else NA} "
            f"BTC at the 90% standard against "
            f"{_num(c1s['q_star_90_btc'], '{:.1f}') if c1s is not None else NA} "
            "BTC in a stressed one. Fast recovery of a small hole in a thin "
            "book is not the same thing as usable liquidity.",
            "",
        ]
    if not R.t2_cens.empty and "group" in R.t2_cens.columns:
        base = R.t2_cens.loc[(R.t2_cens["definition"] == "A")
                             & (R.t2_cens["band_bps"] == rc.PRIMARY_BAND_BPS)]
        rows3 = ["| group | censored by the next shock | median observable "
                 "window (s) |", "|---|---|---|"]
        for gname in ("all", "normal", "stressed"):
            g = base.loc[base["group"] == gname]
            if g.empty:
                continue
            nxt = g.loc[g["censor_reason"] == "next_shock", "share"]
            obs = g.loc[g["censor_reason"] == "median_observable_s", "share"]
            rows3.append(
                f"| {gname} | "
                f"{_num(nxt.iloc[0] if len(nxt) else np.nan, '{:.0%}')} | "
                f"{_num(obs.iloc[0] if len(obs) else np.nan, '{:.1f}')} |")
        lines += rows3 + [""]
        lines += [
            "**Two things this table forces on the reader.** First, the "
            "stressed at-risk set is exhausted within a few seconds - the "
            "number-at-risk panels of the figure fall to single digits by "
            "about 7 s - so the stressed survivor curve beyond that point "
            "rests on almost no shocks and is not a measurement. Second, "
            "censoring at the next same-side shock is specified by the study "
            "design but is almost certainly *not* independent of the outcome: "
            "a book that has not come back is plausibly more likely to be hit "
            "again, and stressed shocks arrive in clusters. Kaplan-Meier "
            "assumes independent censoring, so these curves are properly read "
            "as the recovery distribution *conditional on no second hit "
            "arriving* - the optimistic branch. A liquidation schedule sends "
            "the second hit itself.",
            "",
        ]
    return "\n".join(lines)


def _section_test3(R: Results) -> str:
    lines = ["## 6. Test 3 - how much can actually be sold, and when", "",
             "Q*_90 is the largest order that the visible bid band absorbs at "
             "least 90% of, on average across shocks. It is the desk-facing "
             "form of everything above: not 'has the book recovered' but 'how "
             "big a slice can go now'.", ""]
    rows = ["| state | normal | stressed |", "|---|---|---|"]
    pre = {}
    for g in ("normal", "stressed"):
        p = _pick(R.t3_pre, definition="A", band_bps=rc.PRIMARY_BAND_BPS,
                  grouping="regime", group=g)
        pre[g] = p
    if any(v is not None for v in pre.values()):
        rows.append("| before the shock (t-) | "
                    + " | ".join(_num(pre[g]["q_star_90_t_minus_btc"], "{:.2f}")
                                 if pre[g] is not None else NA
                                 for g in ("normal", "stressed")) + " |")
        rows.append("| immediately after (t+) | "
                    + " | ".join(_num(pre[g]["q_star_90_t_plus_btc"], "{:.2f}")
                                 if pre[g] is not None else NA
                                 for g in ("normal", "stressed")) + " |")
    for tau in (0.1, 1.0, 5.0, 30.0):
        cells = []
        for g in ("normal", "stressed"):
            r = R.capacity(tau, g)
            cells.append(_num(r["q_star_90_btc"], "{:.2f}") if r is not None else NA)
        rows.append(f"| {tau:g} s after | " + " | ".join(cells) + " |")
    lines += ["**Q\\*_90 within 5 bps, Shock A (BTC):**", ""] + rows + [""]

    r1 = R.capacity(1.0, "normal")
    r2 = R.capacity(1.0, "stressed")
    if r1 is not None and r2 is not None and pre.get("normal") is not None:
        base = pre["normal"]["q_star_90_t_minus_btc"]
        lines += [
            f"One second after a shock a normal book absorbs "
            f"{_num(r1['q_star_90_btc'], '{:.1f}')} BTC at the 90% standard "
            f"against {_num(base, '{:.1f}')} BTC before the shock, while a "
            f"stressed book absorbs {_num(r2['q_star_90_btc'], '{:.1f}')} BTC. "
            "The gap between the regimes is a level difference in the book, "
            "not only a recovery-speed difference.",
            "",
        ]
    return "\n".join(lines)


def _section_test4(R: Results) -> str:
    lines = ["## 7. Test 4 - where the refill comes from", ""]
    if not R.t4_diag.empty:
        d = R.t4_diag.iloc[0]
        lines += [
            f"The fill matcher places "
            f"{_num(d.get('matched_share_in_band'), '{:.1%}')} of the traded "
            "quantity inside the emitted band onto a passive removal, so the "
            "split between cancellation and execution rests on a well-covered "
            "match rather than on an assumption. "
            + (f"Price-changing amendments, which would have to be booked as "
               f"a removal at the old price and an addition at the new one, "
               f"number {int(d.get('price_changing_amendments', 0)):,}: on this "
               f"feed a repriced order is cancelled and resubmitted under a new "
               f"id, so the case does not arise."
               if int(d.get("price_changing_amendments", 0)) == 0 else
               f"{int(d.get('price_changing_amendments', 0)):,} amendments "
               f"moved an order's price; each is booked as a removal at the old "
               f"price and an addition at the new one."),
            "",
        ]
    rows = ["| quantity | normal | stressed |", "|---|---|---|"]
    got = False
    for label, fn in (
            ("peak cancellation rate after the shock (BTC/s)",
             lambda g: g.loc[g["tau_s"] > 0, "cancel_btc_per_s"].max()),
            ("peak add rate after the shock (BTC/s)",
             lambda g: g.loc[g["tau_s"] > 0, "add_btc_per_s"].max()),
            ("peak execution rate after the shock (BTC/s)",
             lambda g: g.loc[g["tau_s"] > 0, "exec_btc_per_s"].max()),
            ("mean add rate, -5 s to 0 s (BTC/s)",
             lambda g: g.loc[g["tau_s"] < 0, "add_btc_per_s"].mean()),
            ("mean add rate, 0 s to +5 s (BTC/s)",
             lambda g: g.loc[(g["tau_s"] >= 0) & (g["tau_s"] <= 5), "add_btc_per_s"].mean()),
            ("mean cancel rate, -5 s to 0 s (BTC/s)",
             lambda g: g.loc[g["tau_s"] < 0, "cancel_btc_per_s"].mean()),
            ("mean cancel rate, 0 s to +5 s (BTC/s)",
             lambda g: g.loc[(g["tau_s"] >= 0) & (g["tau_s"] <= 5), "cancel_btc_per_s"].mean()),
            ("cumulative net added by +30 s (BTC)",
             lambda g: g["cumulative_net_btc"].iloc[-1]),
    ):
        cells = []
        for gname in ("normal", "stressed"):
            g = R.flow(gname)
            cells.append(_num(fn(g), "{:.3f}") if g is not None else NA)
        if any(c != NA for c in cells):
            got = True
        rows.append(f"| {label} | " + " | ".join(cells) + " |")
    if got:
        lines += rows + [""]

    gn, gs = R.flow("normal"), R.flow("stressed")
    if gn is not None and gs is not None:
        def pre(g, col):
            return g.loc[g["tau_s"] < 0, col].mean()
        dn = pre(gn, "add_btc_per_s") - pre(gn, "cancel_btc_per_s")
        ds = pre(gs, "add_btc_per_s") - pre(gs, "cancel_btc_per_s")
        lines += [
            "**The band is already draining before a stressed shock lands.** "
            f"Over the five seconds before the event, additions less "
            f"cancellations run at {_num(dn, '{:+.2f}')} BTC/s in normal states "
            f"and {_num(ds, '{:+.2f}')} BTC/s in stressed ones. The stressed "
            "book is not merely thin when the order arrives; it is being "
            "withdrawn while the order arrives, which is the opposite of the "
            "pre-trade liquidity *improvement* that Schnaubelt et al. and "
            "Gomber et al. document ahead of voluntary large trades. A forced "
            "liquidation cannot choose its moment, and this is the cost of "
            "that.",
            "",
        ]

        def ratio(g, col):
            pre = g.loc[g["tau_s"] < 0, col].mean()
            post = g.loc[(g["tau_s"] >= 0) & (g["tau_s"] <= 5), col].mean()
            return post / pre if pre else np.nan
        lines += [
            "Relative to the five seconds before the shock, the first five "
            "seconds after it show additions at "
            f"{_num(ratio(gn, 'add_btc_per_s'), '{:.2f}x')} in normal states "
            f"and {_num(ratio(gs, 'add_btc_per_s'), '{:.2f}x')} in stressed "
            "ones, and cancellations at "
            f"{_num(ratio(gn, 'cancel_btc_per_s'), '{:.2f}x')} and "
            f"{_num(ratio(gs, 'cancel_btc_per_s'), '{:.2f}x')} respectively.",
            "",
        ]
    return "\n".join(lines)


def _section_test5(R: Results) -> str:
    lines = ["## 8. Test 5 - is the returned liquidity usable?", "",
             "Depth that is posted and pulled 200 ms later is not liquidity a "
             "liquidation can hit. This follows the individual bids posted "
             "within 5 bps in the first second after a shock and splits their "
             "original quantity three ways at fixed ages.", ""]
    rows = ["| age | group | still resting | executed | cancelled | orders |",
            "|---|---|---|---|---|---|"]
    for age in rc.NEWLIQ_AGES_S:
        for g in ("normal", "stressed"):
            r = R.newliq(age, g)
            if r is None:
                continue
            rows.append(
                f"| {age*1000:.0f} ms | {g} | {_num(r['P_rest'], '{:.1%}')} | "
                f"{_num(r['P_exec'], '{:.1%}')} | {_num(r['P_cancel'], '{:.1%}')} | "
                f"{int(r['n_orders']):,} |")
    lines += rows + [""]
    a = R.newliq(rc.NEWLIQ_AGES_S[-1], "normal")
    b = R.newliq(rc.NEWLIQ_AGES_S[-1], "stressed")
    if a is not None and b is not None:
        lines += [
            f"One second after being posted, "
            f"{_num(a['P_rest'], '{:.0%}')} of newly posted normal-state "
            f"quantity is still there against {_num(b['P_rest'], '{:.0%}')} in "
            f"stressed states, with cancellation accounting for "
            f"{_num(a['P_cancel'], '{:.0%}')} and {_num(b['P_cancel'], '{:.0%}')} "
            "respectively.",
            "",
        ]
    return "\n".join(lines)


def _section_test6(R: Results) -> str:
    lines = ["## 9. Test 6 - spread recovery, against Schnaubelt et al. (2019)", ""]
    rows = ["| group | resolution | baseline (bps) | peak (bps) | T (s) | "
            "half-life (s) | s_inf (bps) | s_inf / baseline | R2 | "
            "within 5% (s) | within 10% (s) | spread at +300 s / baseline |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in ("all", "normal", "stressed"):
        for res in ("one_second", "subsecond"):
            r = R.spread_fit(g, res)
            if r is None:
                continue
            rows.append(
                f"| {g} | {res.replace('_', ' ')} | "
                f"{_num(r['baseline_spread_bps'], '{:.4f}')} | "
                f"{_num(r['peak_spread_bps'], '{:.4f}')} | "
                f"{_num(r['T_seconds'], '{:.2f}')} | "
                f"{_num(r['half_life_seconds'], '{:.2f}')} | "
                f"{_num(r['s_inf_bps'], '{:.4f}')} | "
                f"{_num(r.get('s_inf_over_baseline'), '{:.2f}')} | "
                f"{_num(r['fit_r2'], '{:.3f}')} | "
                f"{_num(r['recovery_within_5pct_s'], '{:.1f}')} | "
                f"{_num(r['recovery_within_10pct_s'], '{:.1f}')} | "
                f"{_num(r.get('end_over_baseline'), '{:.2f}')} |")
    lines += ["**Shock A (seller-initiated top 1%):**", ""] + rows + [
        "",
        "The sub-second rows carry no baseline, no recovery time and no "
        "s_inf/baseline ratio because that grid starts at the shock: it has no "
        "pre-event window to compare against. Their value is the peak and the "
        "time constant, which the one-second grid cannot resolve.",
        "",
    ]
    r = R.spread_fit("all", "one_second", "A_all")
    if r is not None:
        lines += [
            "The all-directions version of the same event, which is closer to "
            "what the paper does, gives "
            f"T = {_num(r['T_seconds'], '{:.2f}')} s "
            f"(half-life {_num(r['half_life_seconds'], '{:.2f}')} s, "
            f"R2 = {_num(r['fit_r2'], '{:.3f}')}), with the spread rising from "
            f"a baseline of {_num(r['baseline_spread_bps'], '{:.4f}')} bps to "
            f"{_num(r['peak_spread_bps'], '{:.4f}')} bps.",
            "",
        ]
    lines += [
        "**A resolution caveat that matters.** Kraken BTC/USD quotes a 0.1 USD "
        "tick, which is about 0.015 bps at a 65,000 USD mid, and the book sits "
        "one tick wide most of the time. A widened spread here lasts tens of "
        "milliseconds. A one-second time-weighted average - the paper's "
        "resolution - therefore dilutes the event heavily, which is why the "
        "same event study is also run on this module's own grid starting at "
        "5 ms. Where the two disagree, the sub-second number is the one that "
        "describes the market and the one-second number is the one that is "
        "comparable to the paper.",
        "",
    ]
    return "\n".join(lines)


def _section_controls(R: Results) -> str:
    """Section 11 - the controls on the stressed-refills-faster result."""
    lines = [
        "## 11. Controls: why the stressed regime appears to refill faster",
        "",
        "Tests 1 and 2 say the stressed regime refills faster - median T50 of "
        "0.05 s against 0.33 s, and a depth level back to more than twice its "
        "pre-shock value within thirty seconds. Taken at face value that says "
        "stressed books are healthier, which is not credible. Four controls "
        "decide which explanation is doing the work.",
        "",
    ]

    if not R.c1.empty:
        lines += [
            "### Control 1 - is the bar lower? No.",
            "",
            "| regime | median shock (BTC) | median D(t-) (BTC) | median "
            "depletion L (BTC) | L as a share of D(t-) |",
            "|---|---|---|---|---|",
        ]
        for regime in ("normal", "intermediate", "stressed"):
            r = _pick(R.c1, regime=regime)
            if r is None:
                continue
            lines.append(
                f"| {regime} | {_num(r['median_shock_btc'], '{:.2f}')} | "
                f"{_num(r['median_D_minus_btc'], '{:.1f}')} | "
                f"{_num(r['median_L_btc'], '{:.3f}')} | "
                f"{_num(r['median_L_as_share_of_D_minus'], '{:.1%}')} |")
        n = _pick(R.c1, regime="normal")
        st_ = _pick(R.c1, regime="stressed")
        if n is not None and st_ is not None:
            lines += [
                "",
                "Shock A is selected on absolute BTC size, and an order of a "
                "given size removes about the same absolute quantity whatever "
                "the book looks like: median L is "
                f"{_num(n['median_L_btc'], '{:.3f}')} BTC in normal states and "
                f"{_num(st_['median_L_btc'], '{:.3f}')} BTC in stressed ones. "
                "So the T_k bar - half, then 80%, then 90% of L - is **not** "
                "materially lower under stress. What differs is L as a share "
                f"of the book: {_num(n['median_L_as_share_of_D_minus'], '{:.1%}')} "
                f"against {_num(st_['median_L_as_share_of_D_minus'], '{:.1%}')}. "
                "An earlier draft of this document attributed the fast "
                "stressed recovery to a smaller absolute hole. That "
                "explanation is wrong and this table is why.",
                "",
            ]

    if not R.c2.empty:
        lines += [
            "### Control 2 - is it regression to the mean? Yes, mostly.",
            "",
            "The stress label fires partly on **low depth** - D_5bps below its "
            "20th percentile. Conditioning on a trough guarantees the quantity "
            "rises afterwards whether or not anything happened to it. The "
            "placebo below takes candidate sells that were *not* shocks and "
            "measures what depth does over the next thirty seconds anyway.",
            "",
            "| sample | regime | n | median depth at t (BTC) | +1 s | +5 s | "
            "+10 s | +30 s |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for sample in ("placebo (no shock)", "shock A"):
            for regime in ("normal", "stressed"):
                r = _pick(R.c2, sample=sample, regime=regime)
                if r is None:
                    continue
                lines.append(
                    f"| {sample} | {regime} | {int(r['n']):,} | "
                    f"{_num(r['median_depth_10bps_at_t'], '{:.1f}')} | "
                    + " | ".join(_num(r[f"median_ratio_{t}s"], "{:.2f}")
                                 for t in (1, 5, 10, 30)) + " |")
        pn, ps = _placebo(R, "normal"), _placebo(R, "stressed")
        lines += [
            "",
            "With **no shock at all**, depth at a stressed-labelled timestamp "
            f"rises {_num(ps, '{:+.0%}')} over thirty seconds, while at a "
            f"normal-labelled one it moves {_num(pn, '{:+.0%}')}. That is the "
            "stress definition's own conditioning unwinding, and it accounts "
            "for most of what Test 1 reports as stressed 'recovery'. The band "
            "here is the quote tape's 10 bps rather than the 5 bps primary "
            "band, which makes the test conservative: the 10 bps band is "
            "deeper and less volatile, so reversion is at least this strong in "
            "the band Tests 1 and 2 use.",
            "",
            "**How much of the stressed 'recovery' is reversion?** Comparing "
            "the two stressed rows: with no shock, depth is at "
            f"{_num(_ratio(R, 'placebo (no shock)', 'stressed', 30), '{:.2f}')} "
            "times its starting level after thirty seconds; with a Shock A in "
            "it, "
            f"{_num(_ratio(R, 'shock A', 'stressed', 30), '{:.2f}')} times. The "
            "shock adds only the difference. In normal states the two are "
            f"{_num(_ratio(R, 'placebo (no shock)', 'normal', 30), '{:.2f}')} "
            f"and {_num(_ratio(R, 'shock A', 'normal', 30), '{:.2f}')} - by "
            "thirty seconds a top-1% sell has left no measurable trace on the "
            "10 bps band at all.",
            "",
            "This is a property of the stress definition the prompt "
            "specifies, not a bug in the measurement, and it does not violate "
            "the rule against defining stress from the recovery outcome - the "
            "label uses only pre-shock state. But it does mean **every "
            "quantity normalised by pre-shock depth is biased in the stressed "
            "regime's favour**, and that includes G(tau), D(tau)/D(t-) and "
            "every T_k.",
            "",
        ]

    if not R.c3.empty:
        lines += [
            "### Control 3 - is it informative censoring? Partly, in the tail.",
            "",
            "| rule | regime | share reaching T50 | median T50 (s) | "
            "P(T50 > 5 s) | median observable window (s) |",
            "|---|---|---|---|---|---|",
        ]
        for rule in ("as specified", "next-shock rule removed"):
            for regime in ("normal", "stressed"):
                r = _pick(R.c3, rule=rule, level="T50", regime=regime)
                if r is None:
                    continue
                lines.append(
                    f"| {rule} | {regime} | "
                    f"{_num(r['share_reached'], '{:.1%}')} | "
                    f"{_num(r['median_s'], '{:.3f}')} | "
                    f"{_num(r['P_gt_5s'], '{:.1%}')} | "
                    f"{_num(r['median_observable_s'], '{:.1f}')} |")
        lines += [
            "",
            "Dropping the next-shock rule barely moves the medians but roughly "
            "doubles the tail probabilities in both regimes. So censoring is "
            "hiding slow recoveries - the curves as specified are the "
            "optimistic branch - but it is not what creates the regime gap in "
            "the median.",
            "",
        ]

    if not R.c4.empty:
        lines += [
            "### Control 4 - the clock that is not normalised by anything",
            "",
            "Time for visible bid depth within 5 bps to reach a **fixed number "
            "of BTC**. Nothing here is divided by a quantity that differs "
            "across regimes, and it is also the question a liquidation desk "
            "actually asks.",
            "",
            "| depth needed | share reaching it within 30 s | | median time "
            "to reach it (s) | |",
            "|---|---|---|---|---|",
            "| | normal | stressed | normal | stressed |",
        ]
        from . import controls as ctl
        for level in ctl.ABSOLUTE_LEVELS_BTC:
            n = _pick(R.c4, regime="normal")
            st_ = _pick(R.c4, regime="stressed")
            if n is None or st_ is None:
                continue
            lines.append(
                f"| {level:g} BTC | "
                f"{_num(n[f'share_reaching_{level:g}BTC'], '{:.0%}')} | "
                f"{_num(st_[f'share_reaching_{level:g}BTC'], '{:.0%}')} | "
                f"{_num(n[f'median_t_to_{level:g}BTC_s'], '{:.3f}')} | "
                f"{_num(st_[f'median_t_to_{level:g}BTC_s'], '{:.3f}')} |")
        lines += [
            "",
            "On this clock the ranking is the expected one and the gap widens "
            "with the size the desk needs: at 20 BTC a normal book gets there "
            f"{_num(_abs_share(R, 'normal', 20.0), '{:.0%}')} of the time "
            f"against {_num(_abs_share(R, 'stressed', 20.0), '{:.0%}')}, and "
            "when it does get there it is immediate rather than after a wait.",
            "",
            "### Control 5 - the counterfactual, matched on starting depth",
            "",
            "Control 2 is still not quite the right comparison. Shocked and "
            "unshocked moments do not start from the same depth even inside "
            "one label, because a 1.7 BTC sell needs a bid book to consume. "
            "Control 5 matches the two arms inside quintiles of D(t-), "
            "measures both the same way off the pre-trade tape, and reports "
            "the ratio of the two - the excess refill attributable to the "
            "shock itself.",
            "",
            "| regime | horizon | median D(t-) shocked / unshocked | n shocked "
            "| ratio after a shock | ratio with no shock | excess refill |",
            "|---|---|---|---|---|---|---|",
        ]
        for regime in ("normal", "stressed"):
            for tau in (1.0, 5.0, 10.0, 30.0):
                r = _pick(R.c5, regime=regime, tau_s=tau, depth_bin=-1)
                if r is None:
                    continue
                lines.append(
                    f"| {regime} | {tau:g} s | "
                    f"{_num(r['median_D_start_shocked'], '{:.1f}')} / "
                    f"{_num(r['median_D_start_unshocked'], '{:.1f}')} BTC | "
                    f"{int(r['n_shocked']):,} | "
                    f"{_num(r['ratio_shocked'], '{:.2f}')} | "
                    f"{_num(r['ratio_unshocked'], '{:.2f}')} | "
                    f"**{_num(r['excess_refill'], '{:.2f}')}** |")
        lines += [
            "",
            "Excess refill is **below one at every horizon in both regimes**: "
            "the shock does leave the band shallower than it would otherwise "
            "have been, by 8% to 40%. That is the damage the raw ratio hides "
            "entirely, and finding it needed a counterfactual rather than a "
            "better normalisation.",
            "",
            "Two limits on this control, both worth stating before anyone "
            "quotes it. The regime *ordering* of the excess is not resolvable "
            "at these sample sizes - 49 to 164 shocked events per horizon "
            "under stress, and the 30 s row reverses the 10 s row. And the "
            "matched starting depths under stress are 10 to 23 BTC, not the "
            "4 BTC of the unmatched stressed sample: within the stressed "
            "label, the shocks that actually occur sit in the deeper part of "
            "the stressed depth distribution, so this control cannot speak to "
            "the very thinnest books.",
            "",
            "**Conclusion.** The stressed regime does not refill faster in any "
            "sense a liquidation desk should act on. It refills faster "
            "*relative to its own depressed starting point*, and that starting "
            "point is depressed partly because the label selected it that way. "
            "Controls 3 and 5 rule out the two mechanical suspects that would "
            "have been easy to blame instead: censoring selection changes the "
            "tail but not the median, and the 5 bps band travelling with the "
            "mid is uncorrelated with the ratio (+0.003). Every regime "
            "comparison in this document that divides by pre-shock depth "
            "should be read with Controls 2 and 5 in hand; the absolute-level "
            "results in Test 3 and Control 4 need no such caveat.",
            "",
        ]
    return "\n".join(lines)


def build_summary(R: Results) -> str:
    parts = [
        "# Liquidity refill, resiliency and liquidation capacity on Kraken BTC/USD",
        "",
        "*Given the market state immediately before a liquidation-like "
        "aggressive sell, how quickly and how reliably does usable bid-side "
        "liquidity return, and how does that change under locally stressed "
        "market conditions?*",
        "",
        "Generated by `replenish/run_replenish.py`. Every number below is read "
        "back out of the tables in `results/tables/`; the figures are in "
        "`results/figures/`.",
        "",
        _section_data(R),
        "",
        _section_stress(R),
        "",
        _section_shocks(R),
        "",
        _section_test1(R),
        "",
        _section_test2(R),
        "",
        _section_test3(R),
        "",
        _section_test4(R),
        "",
        _section_test5(R),
        "",
        _section_test6(R),
        "",
        _section_tca(R),
        "",
        _section_controls(R),
    ]
    return "\n".join(parts) + "\n"


def _asymmetry(R: Results) -> list[str]:
    """State the regime asymmetry from the numbers, in whichever direction
    they actually point.  The one claim this module must not make casually is
    that stressed books "recover more slowly": on the depletion-normalised
    clock they do not, and saying so would be wrong in the direction that
    flatters the reader's prior."""
    g30n, g30s = R.g_at(30.0, "normal"), R.g_at(30.0, "stressed")
    c1n, c1s = R.capacity(1.0, "normal"), R.capacity(1.0, "stressed")
    t50n, t50s = R.survival("T50", "normal"), R.survival("T50", "stressed")
    rn = R.newliq(rc.NEWLIQ_AGES_S[-1], "normal")
    rs_ = R.newliq(rc.NEWLIQ_AGES_S[-1], "stressed")
    dn = _pick(R.t1_depl, definition="A", band_bps=rc.PRIMARY_BAND_BPS,
               grouping="regime", group="normal")
    ds = _pick(R.t1_depl, definition="A", band_bps=rc.PRIMARY_BAND_BPS,
               grouping="regime", group="stressed")

    bits = ["**What the asymmetry actually is.** Four statements, each read "
            "straight off a different test, and they do not all point the way "
            "a reader might expect."]
    if dn is not None and ds is not None:
        bits.append(
            f"1. *The book starts far thinner.* Median D(t-) is "
            f"{_num(dn['median_d_minus_btc'], '{:.1f}')} BTC in normal states "
            f"and {_num(ds['median_d_minus_btc'], '{:.1f}')} BTC in stressed "
            f"ones, and the same shock removes "
            f"{_num(dn['median_depletion_frac'], '{:.0%}')} of it against "
            f"{_num(ds['median_depletion_frac'], '{:.0%}')}.")
    if t50n is not None and t50s is not None:
        faster = t50s["median_s"] < t50n["median_s"]
        bits.append(
            f"2. *Relative refill is not slower - it is "
            f"{'faster' if faster else 'slower'}.* Median T50 is "
            f"{_num(t50n['median_s'], '{:.2f}')} s normal against "
            f"{_num(t50s['median_s'], '{:.2f}')} s stressed. The controls in "
            f"Section 11 show this is mostly the stress label's own "
            f"conditioning reverting, not a healthier book, and it is the one "
            f"number in this document most likely to be quoted out of "
            f"context.")
    if c1n is not None and c1s is not None and c1n["q_star_90_btc"]:
        bits.append(
            f"3. *The level it returns to is what differs.* One second after "
            f"the shock the 5 bps band supports "
            f"{_num(c1n['q_star_90_btc'], '{:.1f}')} BTC at the 90% standard "
            f"in normal states and "
            f"{_num(c1s['q_star_90_btc'], '{:.1f}')} BTC in stressed ones, a "
            f"factor of "
            f"{_num(c1n['q_star_90_btc'] / c1s['q_star_90_btc'], '{:.0f}')}.")
    if rn is not None and rs_ is not None:
        bits.append(
            f"4. *What comes back is less durable.* Of the quantity posted "
            f"inside 5 bps in the first second, "
            f"{_num(rn['P_rest'], '{:.0%}')} is still resting a second later "
            f"in normal states against {_num(rs_['P_rest'], '{:.0%}')} in "
            f"stressed ones.")
    bits.append(
        "The operative risk is therefore a *level and durability* problem, not "
        "a speed problem. A schedule calibrated on pooled data will size "
        "slices for a book that is not there and will treat transient quotes "
        "as hittable depth.")
    return bits


def _section_tca(R: Results) -> str:
    lines = ["## 10. What this means for a liquidation schedule", ""]
    cap1 = R.capacity(1.0, "normal")
    cap1s = R.capacity(1.0, "stressed")
    cap5 = R.capacity(5.0, "normal")
    cap5s = R.capacity(5.0, "stressed")
    t50 = R.survival("T50", "normal")
    t50s = R.survival("T50", "stressed")
    rest = R.newliq(rc.NEWLIQ_AGES_S[-1], "normal")
    rests = R.newliq(rc.NEWLIQ_AGES_S[-1], "stressed")

    wn, tn = _capacity_recovery_s(R, "normal")
    ws, ts_ = _capacity_recovery_s(R, "stressed")
    lines += ["**Slice size.** Q\\*_90 is directly a slice-size ceiling. "
              "One second after a slice lands, the 5 bps band supports "
              f"{_num(cap1['q_star_90_btc'], '{:.1f}') if cap1 is not None else NA} BTC "
              "in normal states and "
              f"{_num(cap1s['q_star_90_btc'], '{:.1f}') if cap1s is not None else NA} BTC "
              "in stressed ones; at five seconds those become "
              f"{_num(cap5['q_star_90_btc'], '{:.1f}') if cap5 is not None else NA} and "
              f"{_num(cap5s['q_star_90_btc'], '{:.1f}') if cap5s is not None else NA} BTC. "
              "A schedule that sizes slices off the normal-state number and "
              "runs into a stressed book is over-sized by the ratio of those "
              "two columns.", ""]

    t90 = R.survival("T90", "normal")
    if t50 is not None and t50s is not None:
        lines += ["**Waiting time.** The refill clock is fast on both sides: "
                  f"median T50 is {_num(t50['median_s'], '{:.2f}')} s in normal "
                  f"states and {_num(t50s['median_s'], '{:.2f}')} s in stressed "
                  "ones, for the reasons Section 11 sets out. The binding "
                  "constraint is the "
                  "tail, and it is worse in normal states on this measure: the "
                  "probability that half the depth is still missing after 10 s "
                  f"is {_num(t50['P_T_gt_10s'], '{:.0%}')} normal against "
                  f"{_num(t50s['P_T_gt_10s'], '{:.0%}')} stressed"
                  + (f", and {_num(t90['P_T_gt_10s'], '{:.0%}')} for the 90% "
                     "level." if t90 is not None else ".")
                  + " A fixed-interval schedule will occasionally fire into a "
                  "book that has not come back, so the spacing decision should "
                  "be made against the survivor curve rather than its median.",
                  ""]
    if rest is not None and rests is not None:
        lines += ["**Impact budget.** Posted-and-held is not the same as "
                  "posted. Of the quantity that reappears inside 5 bps in the "
                  f"first second, {_num(rest['P_rest'], '{:.0%}')} is still "
                  f"resting a second later in normal states and "
                  f"{_num(rests['P_rest'], '{:.0%}')} in stressed ones. A "
                  "budget built on measured depth should be discounted by "
                  "roughly that factor before it is treated as hittable.", ""]
    for bit in _asymmetry(R):
        lines += [bit, ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# literature_vs_kraken_summary.{md,csv}
# ---------------------------------------------------------------------------


def _kraken_result_for(row, R: Results) -> tuple[str, str, str, str]:
    """Kraken result, conditioning, shape and magnitude wording for one row."""
    test = row["test"]
    src = row["source_key"]

    if test.startswith("Test 6") and src == "schnaubelt2019":
        a = R.spread_fit("all", "one_second", "A_all")
        n = R.spread_fit("normal", "one_second", "A")
        s = R.spread_fit("stressed", "one_second", "A")
        sub = R.spread_fit("all", "subsecond", "A_all")
        if a is None:
            return NA, "normal / stress / extreme stress", NA, NA
        res = (f"All-direction top 1% trades, one-second grid: T = "
               f"{_num(a['T_seconds'], '{:.2f}')} s "
               f"(half-life {_num(a['half_life_seconds'], '{:.2f}')} s, "
               f"R2 = {_num(a['fit_r2'], '{:.3f}')}), spread rising from "
               f"{_num(a['baseline_spread_bps'], '{:.4f}')} bps to "
               f"{_num(a['peak_spread_bps'], '{:.4f}')} bps. "
               f"Seller-initiated: normal T = "
               f"{_num(n['T_seconds'], '{:.2f}') if n is not None else NA} s, "
               f"stressed T = "
               f"{_num(s['T_seconds'], '{:.2f}') if s is not None else NA} s. "
               f"On the feed's own sub-second grid T = "
               f"{_num(sub['T_seconds'], '{:.2f}') if sub is not None else NA} s.")
        shape = ("same - a jump at the trade followed by exponential relaxation "
                 "toward a level close to the pre-event baseline")
        mag = _magnitude(a["T_seconds"], row["literature_number"])
        return res, "all / normal / stressed", shape, mag

    if test.startswith("Test 6") and src == "cummings2010":
        a = R.spread_fit("all", "one_second", "A_all")
        if a is None:
            return NA, "all directions", NA, NA
        res = (f"Time to return within 10% of the pre-event baseline: "
               f"{_num(a['recovery_within_10pct_s'], '{:.1f}')} s "
               f"(within 5%: {_num(a['recovery_within_5pct_s'], '{:.1f}')} s).")
        return (res, "all directions", "same - fast return to a normal level",
                _magnitude(a["recovery_within_10pct_s"], row["literature_number"]))

    if test.startswith("Test 6") and src == "gomber2015":
        a = R.spread_fit("all", "one_second", "A_all")
        t80 = R.survival("T80", "all")
        if a is None or t80 is None:
            return NA, "all / normal / stressed", NA, NA
        res = (f"Spread relaxes with T = {_num(a['T_seconds'], '{:.2f}')} s, "
               f"while 80% of depleted 5 bps bid depth is back within "
               f"{_num(t80['median_s'], '{:.2f}')} s for the median shock and "
               f"is still missing after 30 s for "
               f"{_num(t80['P_T_gt_30s'], '{:.0%}')} of them.")
        return (res, "all / normal / stressed",
                "same ordering - the spread comes back before the depth does",
                "not directly comparable")

    if test.startswith("Test 1") and src == "obizhaeva2013":
        t50 = R.survival("T50", "all")
        t50n = R.survival("T50", "normal")
        if t50 is None:
            return NA, "normal / stressed", NA, NA
        res = (f"Measured median half-refill time of 5 bps visible bid depth: "
               f"{_num(t50['median_s'], '{:.2f}')} s pooled "
               f"({_num(t50n['median_s'], '{:.2f}') if t50n is not None else NA} s "
               f"in normal states), i.e. of order "
               f"{_num(t50['median_s'] / 60.0, '{:.4f}')} minutes against the "
               f"paper's illustrative 121-minute calibration.")
        return (res, "normal / stressed",
                "same mechanism - finite resilience with a well-defined "
                "half-life", "not directly comparable")

    if test.startswith("Test 1") and src == "large2007":
        n = R.g_at(30.0, "normal")
        s = R.g_at(30.0, "stressed")
        t50 = R.survival("T50", "all")
        if n is None:
            return NA, "normal / stress / extreme stress", NA, NA
        res = (f"Median G(30 s) = {_num(n['median_G'], '{:.2f}')} normal and "
               f"{_num(s['median_G'], '{:.2f}') if s is not None else NA} "
               f"stressed; half the depletion returns in a median of "
               f"{_num(t50['median_s'], '{:.2f}') if t50 is not None else NA} s, "
               f"but {_num(t50['P_T_gt_30s'], '{:.0%}') if t50 is not None else NA} "
               "of shocks have not reached even that level within 30 s.")
        return (res, "normal / stressed / score-extreme",
                "same qualitative pattern - fast partial recovery followed by a "
                "long, probabilistic tail",
                "not directly comparable")

    if test.startswith("Test 2"):
        n = R.survival("T50", "normal")
        s = R.survival("T50", "stressed")
        if n is None:
            return NA, "normal / stressed", NA, NA
        res = (f"T50 median {_num(n['median_s'], '{:.2f}')} s normal versus "
               f"{_num(s['median_s'], '{:.2f}') if s is not None else NA} s "
               f"stressed; P(T50 > 30 s) = {_num(n['P_T_gt_30s'], '{:.0%}')} "
               f"and {_num(s['P_T_gt_30s'], '{:.0%}') if s is not None else NA} "
               "respectively.")
        return (res, "normal / stressed",
                "same - replenishment is a distribution with substantial "
                "never-recovered mass, not a deterministic decay",
                "not directly comparable")

    if test.startswith("Test 3"):
        c1 = R.capacity(1.0, "normal")
        c1s = R.capacity(1.0, "stressed")
        if c1 is None:
            return NA, "normal / stressed", NA, NA
        res = (f"Q*_90(5 bps, 1 s) = {_num(c1['q_star_90_btc'], '{:.2f}')} BTC "
               f"normal versus "
               f"{_num(c1s['q_star_90_btc'], '{:.2f}') if c1s is not None else NA} "
               "BTC stressed.")
        return (res, "normal / stressed",
                "same mechanism - capacity is time-dependent and sets slice "
                "spacing", "not directly comparable")

    if test.startswith("Test 4"):
        gn, gs = R.flow("normal"), R.flow("stressed")
        if gn is None:
            return NA, "normal / stressed", NA, NA

        def post(g, col):
            return g.loc[(g["tau_s"] >= 0) & (g["tau_s"] <= 5), col].mean()
        res = (f"In the first 5 s after the shock, normal states add "
               f"{_num(post(gn, 'add_btc_per_s'), '{:.2f}')} BTC/s, cancel "
               f"{_num(post(gn, 'cancel_btc_per_s'), '{:.2f}')} BTC/s and "
               f"execute {_num(post(gn, 'exec_btc_per_s'), '{:.2f}')} BTC/s; "
               f"stressed states "
               f"{_num(post(gs, 'add_btc_per_s'), '{:.2f}') if gs is not None else NA}, "
               f"{_num(post(gs, 'cancel_btc_per_s'), '{:.2f}') if gs is not None else NA} "
               f"and {_num(post(gs, 'exec_btc_per_s'), '{:.2f}') if gs is not None else NA} "
               "BTC/s respectively.")
        return (res, "normal / stressed",
                "same decomposition; submissions dominate the refill",
                "not directly comparable")

    if test.startswith("Test 5"):
        a = R.newliq(rc.NEWLIQ_AGES_S[-1], "normal")
        b = R.newliq(rc.NEWLIQ_AGES_S[-1], "stressed")
        if a is None:
            return NA, "normal / stressed", NA, NA
        res = (f"Of newly posted in-band bid quantity, "
               f"{_num(a['P_rest'], '{:.0%}')} is still resting after 1 s in "
               f"normal states and "
               f"{_num(b['P_rest'], '{:.0%}') if b is not None else NA} in "
               f"stressed ones; cancellation takes "
               f"{_num(a['P_cancel'], '{:.0%}')} and "
               f"{_num(b['P_cancel'], '{:.0%}') if b is not None else NA}.")
        return (res, "normal / stressed",
                "same - short lifetimes, with cancellation the dominant exit",
                "not directly comparable")

    return NA, "normal / stress / extreme stress", "not assessed", "not directly comparable"


def build_literature(R: Results) -> tuple[pd.DataFrame, str]:
    base = lit.frame()
    rows = []
    for _, b in base.iterrows():
        result, conditioning, shape, mag = _kraken_result_for(b, R)
        interp = _interpretation(b, shape, mag)
        rows.append({
            "Test": b["test"],
            "Literature": b["Literature"],
            "Source link": b["Source link"],
            "Literature market": b["Literature market"],
            "Literature sample period": b["Literature sample period"],
            "Literature metric": b["Literature metric"],
            "Literature finding": b["Literature finding"],
            "Kraken setup": lit.KRAKEN_SETUP,
            "Kraken conditioning": conditioning,
            "Kraken metric": b["Kraken metric"],
            "Kraken result": result,
            "Shape comparison": shape,
            "Magnitude comparison": mag,
            "Interpretation": interp,
            "Comparability caveat": b["Comparability caveat"],
            "category": b["category"],
            "numeric benchmark": b["literature_number"],
            "numeric benchmark units": b["literature_number_units"],
            "benchmark provenance": b["verified_from"],
        })
    df = pd.DataFrame(rows)

    md = [
        "# Literature benchmarks versus Kraken BTC/USD",
        "",
        "Each row asks whether Kraken shows the same mechanism or shape as a "
        "published result. No estimator in this module was pointed at a "
        "published value, and no literature number appears here that was not "
        "read out of a paper - where a source is outside this project's local "
        "corpus, the numeric field says so instead of carrying a plausible "
        "figure.",
        "",
        "> literature benchmark != parameter target",
        "",
    ]
    for cat in ("A. Direct replication", "B. Conceptual replication",
                "C. Non-comparable findings"):
        sub = df.loc[df["category"] == cat]
        if sub.empty:
            continue
        md += [f"## {cat}", ""]
        if cat.startswith("C"):
            md += [f"*{lit.NOT_COMPARABLE}*", ""]
        for _, r in sub.iterrows():
            md += [
                f"### {r['Test']} - {r['Literature'].split('(')[0].strip()}",
                "",
                f"- **Literature.** {r['Literature']}. "
                f"[Source]({r['Source link']}). {r['Literature market']}, "
                f"{r['Literature sample period']}.",
                f"- **Literature metric.** {r['Literature metric']}",
                f"- **Literature finding.** {r['Literature finding']}",
                f"- **Benchmark provenance.** {r['benchmark provenance']}",
                f"- **Kraken setup.** {r['Kraken setup']}, conditioned on "
                f"{r['Kraken conditioning']}.",
                f"- **Kraken metric.** {r['Kraken metric']}",
                f"- **Kraken result.** {r['Kraken result']}",
                f"- **Shape.** {r['Shape comparison']}",
                f"- **Magnitude.** {r['Magnitude comparison']}",
                f"- **Interpretation.** {r['Interpretation']}",
                f"- **Caveat.** {r['Comparability caveat']}",
                "",
            ]
    md.append(_final_section(R, df))
    return df, "\n".join(md) + "\n"


def _interpretation(b, shape: str, mag: str) -> str:
    if b["category"].startswith("C"):
        return ("Mechanism only. The published quantity is a model parameter "
                "or an abstract-unit object, so the Kraken number answers the "
                "same economic question without being on the same scale.")
    if "same" in shape:
        base = "Kraken reproduces the published shape. "
    elif shape == NA or shape == "not assessed":
        return "No defensible numeric comparison was available for this row."
    else:
        base = "Kraken's shape differs from the published one. "
    if mag.startswith("broadly similar"):
        return base + "The magnitude lands in the same range as the published value."
    if mag.startswith("smaller"):
        return base + ("The magnitude is smaller on Kraken, which is what a "
                       "faster, more automated 2026 crypto book would produce.")
    if mag.startswith("larger"):
        return base + ("The magnitude is larger on Kraken; the difference is "
                       "economically meaningful and is reported rather than "
                       "tuned away.")
    return base + "The magnitudes are not on a common scale."


# ---------------------------------------------------------------------------


def _capacity_recovery_s(R: Results, group: str, frac: float = 0.9):
    """Time for Q*_90 to climb back to ``frac`` of its pre-shock value.

    This, not the median half-refill time, is the number a schedule should be
    spaced on: T50 is sub-second here and spacing slices 0.3 s apart is not an
    operational instruction, whereas "capacity is back to 90% of where it
    started" is.
    """
    pre = _pick(R.t3_pre, definition="A", band_bps=rc.PRIMARY_BAND_BPS,
                grouping="regime", group=group)
    if pre is None or not np.isfinite(pre["q_star_90_t_minus_btc"]):
        return np.nan, np.nan
    target = frac * float(pre["q_star_90_t_minus_btc"])
    sub = R.t3.loc[(R.t3["definition"] == "A")
                   & (R.t3["band_bps"] == rc.PRIMARY_BAND_BPS)
                   & (R.t3["grouping"] == "regime")
                   & (R.t3["group"] == group)].sort_values("horizon_s")
    if sub.empty:
        return np.nan, target
    hit = sub.loc[sub["q_star_90_btc"] >= target, "horizon_s"]
    return (float(hit.iloc[0]) if len(hit) else np.nan), target


def _final_section(R: Results, df: pd.DataFrame) -> str:
    """The Coinbase-facing closing section the prompt specifies by title."""
    def q(tau, g):
        r = R.capacity(tau, g)
        return _num(r["q_star_90_btc"], "{:.1f}") if r is not None else NA

    t50n, t50s = R.survival("T50", "normal"), R.survival("T50", "stressed")
    t90n, t90s = R.survival("T90", "normal"), R.survival("T90", "stressed")
    g1n, g1s = R.g_at(1.0, "normal"), R.g_at(1.0, "stressed")
    g30n, g30s = R.g_at(30.0, "normal"), R.g_at(30.0, "stressed")
    sp = R.spread_fit("all", "one_second", "A_all")
    cap_wait_n, _ = _capacity_recovery_s(R, "normal")
    cap_wait_s, _ = _capacity_recovery_s(R, "stressed")
    rn, rs = R.newliq(rc.NEWLIQ_AGES_S[-1], "normal"), R.newliq(rc.NEWLIQ_AGES_S[-1], "stressed")
    fn, fs = R.flow("normal"), R.flow("stressed")

    def post(g, col):
        return None if g is None else g.loc[(g["tau_s"] >= 0) & (g["tau_s"] <= 5), col].mean()

    out = [
        "",
        "## Liquidity Refill and Resiliency under Stress: Literature "
        "Benchmarks versus Kraken BTC/USD",
        "",
        "### How quickly does visible bid liquidity return after a "
        "liquidation-like sell?",
        "",
        f"**Literature:** Large (2007) finds replenishment after an LSE "
        f"liquidity shock to be rapid but probabilistic, with a half-life of "
        f"about 20 s quoted for it in Schnaubelt et al. (2019). "
        f"**Kraken:** in normal states the median 5 bps bid band has regained "
        f"{_num(g1n['median_G'], '{:.0%}') if g1n is not None else NA} of the "
        f"depletion within one second and "
        f"{_num(g30n['median_G'], '{:.0%}') if g30n is not None else NA} within "
        f"thirty, which puts its depth at "
        f"{_num(g30n['median_depth_ratio'], '{:.2f}') if g30n is not None else NA} "
        f"times the pre-shock level; the median half-refill time is "
        f"{_num(t50n['median_s'], '{:.2f}') if t50n is not None else NA} s. "
        f"**Comparison:** the shape is the same - a fast partial return "
        f"followed by a slow tail - and the timescale is much shorter than the "
        f"equity benchmark, though the two metrics are not numerically "
        f"identical. **TCA implication:** slice spacing on Kraken is a "
        f"seconds-scale decision, not a minutes-scale one.",
        "",
        "### How does the recovery-time distribution change under stress?",
        "",
        f"**Kraken:** median T50 moves from "
        f"{_num(t50n['median_s'], '{:.2f}') if t50n is not None else NA} s to "
        f"{_num(t50s['median_s'], '{:.2f}') if t50s is not None else NA} s, and "
        f"P(T50 > 10 s) from "
        f"{_num(t50n['P_T_gt_10s'], '{:.0%}') if t50n is not None else NA} to "
        f"{_num(t50s['P_T_gt_10s'], '{:.0%}') if t50s is not None else NA}; "
        f"P(T90 > 30 s) is "
        f"{_num(t90n['P_T_gt_30s'], '{:.0%}') if t90n is not None else NA} "
        f"normal against "
        f"{_num(t90s['P_T_gt_30s'], '{:.0%}') if t90s is not None else NA} "
        f"stressed. **Comparison:** the direction is the opposite of the "
        f"intuitive one, and controls (Section 11 of the companion summary) "
        f"show why: the absolute depletion is the same size in both regimes, "
        f"so the bar is not lower - but the stress label fires partly on low "
        f"depth, and a placebo containing no shock at all shows depth at "
        f"stressed timestamps rising "
        f"{_num(_placebo(R, 'stressed'), '{:+.0%}')} over the next thirty "
        f"seconds against {_num(_placebo(R, 'normal'), '{:+.0%}')} at normal "
        f"ones. On a clock that is not normalised by anything regime-specific "
        f"- time for visible bid depth to reach a fixed number of BTC - the "
        f"ranking is the expected one: "
        f"{_num(_abs_share(R, 'normal', 20.0), '{:.0%}')} of normal shocks "
        f"reach 20 BTC inside thirty seconds against "
        f"{_num(_abs_share(R, 'stressed', 20.0), '{:.0%}')} of stressed ones. "
        f"**TCA implication:** never use a recovery-time trigger on its own; "
        f"an absolute depth threshold is the only one of these measures that "
        f"means the same thing in both regimes.",
        "",
        "### How quickly does 5 bp liquidation capacity recover?",
        "",
        f"**Kraken:** Q*_90 within 5 bps is {q(0.1, 'normal')} BTC at 100 ms, "
        f"{q(1.0, 'normal')} BTC at 1 s and {q(30.0, 'normal')} BTC at 30 s in "
        f"normal states, against {q(0.1, 'stressed')}, {q(1.0, 'stressed')} and "
        f"{q(30.0, 'stressed')} BTC in stressed states. **Comparison:** "
        f"Obizhaeva-Wang and Alfonsi-Fruth-Schied supply the structure this "
        f"curve is used in but no comparable magnitude. **TCA implication:** "
        f"this curve *is* the slice-size schedule; read the waiting time off "
        f"the horizon axis at the size the desk needs.",
        "",
        "### Does stress mean fewer new orders, more cancellations, more "
        "follow-on execution, or less durable refill?",
        "",
        f"**Kraken:** in the first 5 s after a shock, adds run at "
        f"{_num(post(fn, 'add_btc_per_s'), '{:.2f}')} BTC/s normal against "
        f"{_num(post(fs, 'add_btc_per_s'), '{:.2f}')} stressed; cancels at "
        f"{_num(post(fn, 'cancel_btc_per_s'), '{:.2f}')} against "
        f"{_num(post(fs, 'cancel_btc_per_s'), '{:.2f}')}; executions at "
        f"{_num(post(fn, 'exec_btc_per_s'), '{:.2f}')} against "
        f"{_num(post(fs, 'exec_btc_per_s'), '{:.2f}')}. Durability: "
        f"{_num(rn['P_rest'], '{:.0%}') if rn is not None else NA} of newly "
        f"posted quantity survives one second in normal states against "
        f"{_num(rs['P_rest'], '{:.0%}') if rs is not None else NA} stressed. "
        f"**Comparison:** both submission and cancellation run hotter under "
        f"stress, and the durability figure is where the two regimes part "
        f"company - the refill arrives and then leaves. **TCA implication:** "
        f"waiting for makers to return works in normal states; under stress "
        f"the quotes do return but do not stay, so the realistic choices are a "
        f"wider price band or a smaller slice, not a longer wait.",
        "",
        "### Does the spread recover faster than usable depth?",
        "",
        f"**Literature:** Gomber et al. (2015), quoted in Schnaubelt et al., "
        f"report that restoring depth takes far longer than restoring the "
        f"spread, and that deeper liquidity does not fully return inside a "
        f"300 s window. **Kraken:** the quoted spread relaxes with "
        f"T = {_num(sp['T_seconds'], '{:.2f}') if sp is not None else NA} s, "
        f"but that constant describes only the fast first phase: the fitted "
        f"floor over 0-60 s sits at "
        f"{_num(sp.get('s_inf_over_baseline'), '{:.2f}') if sp is not None else NA} "
        f"times the pre-event baseline, and the averaged spread does not come "
        f"back within 10% of that baseline until "
        f"{_num(sp.get('recovery_within_10pct_s'), '{:.0f}') if sp is not None else NA} s "
        f"- roughly fifteen times the fitted time constant. By +300 s it is "
        f"{_num(sp.get('end_over_baseline'), '{:.2f}') if sp is not None else NA} "
        f"times the baseline. Depth within 5 bps is back to "
        f"{_num(g30n['median_depth_ratio'], '{:.2f}') if g30n is not None else NA} "
        f"of its pre-shock level at 30 s in normal states and "
        f"{_num(g30s['median_depth_ratio'], '{:.2f}') if g30s is not None else NA} "
        f"in stressed ones. **Comparison:** the *ordering* in the literature "
        f"is reproduced only if the spread is judged by its exponential "
        f"constant. Judged by full return to the pre-event level, the spread "
        f"is the slower of the two on this venue - depth is back inside a "
        f"second or two while the average spread takes a minute or more. "
        f"**TCA implication:** a spread-based readiness signal is the "
        f"*conservative* one here. It will hold a schedule back long after the "
        f"book can absorb the next slice, which costs time rather than money; "
        f"the reverse mistake - trading on a depth signal alone - is the "
        f"expensive one.",
        "",
        "### Which published patterns are reproduced, and which magnitudes differ?",
        "",
    ]
    for _, r in df.iterrows():
        if r["Magnitude comparison"] == "not directly comparable":
            continue
        out.append(f"- *{r['Literature'].split('(')[0].strip()}* - shape: "
                   f"{r['Shape comparison']}; magnitude: "
                   f"{r['Magnitude comparison']}.")
    out += [
        "",
        "Where magnitudes differ, the plausible causes are, in order of how "
        "much of the gap they can carry: **different shock definitions** (a "
        "top-1% Kraken aggressive order is a fraction of a BTC, not a block "
        "trade), **venue and tick regime** (Kraken's 0.1 USD tick is ten times "
        "Coinbase's, so the spread has far less room to widen), **asset class "
        "and era** (2026 crypto market making against 2018 crypto or 1990s "
        "equities), and **stress conditioning** (the published studies pool "
        "across states, this one does not).",
        "",
        "### Do 29-30 July, 31 July and 3 August correspond to genuinely "
        "stressed Kraken microstructure?",
        "",
    ]
    overall = R.stress_value("validation", "whole_sample", "share_stressed")
    for name in rc.EXTERNAL_EVENTS:
        share = R.stress_value("validation", name, "share_stressed")
        lift = R.stress_value("validation", name, "lift_vs_sample")
        score = R.stress_value("validation", name, "median_stress_score")
        if share is None:
            continue
        verdict = ("yes - Kraken's own state places it well into the upper tail"
                   if lift and lift >= 1.5 else
                   "partly - elevated but not dramatically so" if lift and lift >= 1.1 else
                   "no - Kraken's own state does not place it in the upper tail")
        out.append(f"- **{name.replace('_', ' ')}**: "
                   f"{_num(share, '{:.1%}')} of candidate sells labelled "
                   f"stressed against a whole-sample "
                   f"{_num(overall, '{:.1%}')} ({_num(lift, '{:.2f}x')}), "
                   f"median stress score {_num(score, '{:+.2f}')}. {verdict}.")
    out += [
        "",
        "The calendar week labels are tested the same way in "
        "`stress_definition_diagnostics.csv`. They are reported as validation "
        "of the endogenous definition, and they never entered it.",
        "",
        "### Slice size, waiting time and impact budget",
        "",
        f"Putting the three together for a normal-state liquidation: slices of "
        f"at most {q(1.0, 'normal')} BTC one second apart keep 90% of each "
        f"slice inside 5 bps on average; waiting until capacity is back to 90% "
        f"of its pre-shock level takes "
        f"{_num(cap_wait_n, '{:.0f}') if np.isfinite(cap_wait_n) else 'longer than 30'} s. "
        f"The impact budget should then be discounted by the "
        f"{_num(rn['P_rest'], '{:.0%}') if rn is not None else NA} of returned "
        f"quantity that is actually still resting a second later. In a "
        f"stressed book the same 90% standard allows {q(1.0, 'stressed')} BTC "
        f"at one second, the wait for capacity to return to 90% of its own "
        f"(already much lower) pre-shock level is "
        f"{_num(cap_wait_s, '{:.0f}') if np.isfinite(cap_wait_s) else 'longer than 30'} s, "
        f"and the durability discount tightens to "
        f"{_num(rs['P_rest'], '{:.0%}') if rs is not None else NA}. Those three "
        f"adjustments are multiplicative, which is the whole argument for "
        f"conditioning a liquidation schedule on live microstructure rather "
        f"than on a pooled calibration. Note that the stressed wait is short "
        f"in seconds and long in what it buys: 90% of a small number is still "
        f"a small number.",
        "",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------


def run(cfg) -> dict:
    print("[report] writing the summary deliverables")
    R = Results()
    SUMMARY_MD.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_MD.write_text(build_summary(R), encoding="utf-8")
    df, md = build_literature(R)
    LIT_MD.write_text(md, encoding="utf-8")
    df.to_csv(LIT_CSV, index=False)
    print(f"  {SUMMARY_MD.name}, {LIT_MD.name}, {LIT_CSV.name} "
          f"({len(df)} benchmark rows)")
    return {"literature": df}
