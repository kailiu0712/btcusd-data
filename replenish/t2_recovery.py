"""
Test 2 - how long the refill takes, as a survival problem.

T_k is the elapsed exchange time from the shock until visible bid depth within
5 bps first regains a fraction k of what the shock removed, for k = 50%, 80%
and 90%.  Most shocks do not reach every level inside the observation window,
so the quantity is right-censored and has to be treated as a duration, not as
an average: taking the mean of the ones that did recover would report the fast
half of the sample as if it were the whole.

Censoring is at 30 s, at the next shock of the same definition, at a feed gap,
at a snapshot reset, or at the end of the reconstructed segment - whichever
comes first.  The Kaplan-Meier estimate uses all of them, and the number still
at risk is reported at every horizon so a curve drawn on thin data is visible
as such.

The crossing times themselves are exact.  The reconstruction kernel watches
depth at every coherent packet close while a shock is live and records the
exchange time of the first crossing, so T_k is not quantised onto the sampling
grid.  Large (2007) is the reference point for this object.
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
from . import shocks as sk

TEST = "test2"
TITLE = "Recovery times and their survival curves"

LEVEL_NAMES = {0: "T50", 1: "T80", 2: "T90"}


# ---------------------------------------------------------------------------


def durations(es: ev.EventSet) -> pd.DataFrame:
    """Observed duration and event indicator for each shock and level."""
    exch = es.table["exch_ns"].to_numpy(np.int64)
    censor = es.table["censor_exch_ns"].to_numpy(np.int64)
    cross = es.samples.cross[es.rows]

    out = es.table[["date", "regime", "score_band", "score_extreme", "qty",
                    "q_over_d5", "bin_qty", "bin_q_over_d5", "depletion_btc",
                    "depletion_frac", "censor_reason"]].copy()
    obs_limit = (censor - exch) / 1e9
    for k, level in enumerate(rc.RECOVERY_LEVELS):
        name = LEVEL_NAMES[k]
        t = cross[:, k]
        reached = (t > 0) & (t <= censor)
        dur = np.where(reached, (t - exch) / 1e9, obs_limit)
        out[f"{name}_s"] = dur
        out[f"{name}_event"] = reached.astype(np.int8)
    out["observable_s"] = obs_limit
    return out


def _grid_crossing(es: ev.EventSet) -> pd.DataFrame:
    """Grid-interpolated crossing times, used for the 10 bps robustness band.

    The kernel's exact crossing watch is wired to the primary band only, so the
    robustness band is read off the sampling grid instead.  Reported separately
    and labelled, never mixed into the primary numbers.
    """
    G = es.refill_fraction()
    out = es.table[["date", "regime", "score_band", "score_extreme"]].copy()
    for k, level in enumerate(rc.RECOVERY_LEVELS):
        name = LEVEL_NAMES[k]
        t = np.asarray([rs.first_crossing(es.horizons_s, G[i], level)
                        for i in range(es.n)])
        reached = np.isfinite(t)
        out[f"{name}_s"] = np.where(reached, t, es.table["observable_s"])
        out[f"{name}_event"] = reached.astype(np.int8)
    return out


def survival_table(dur: pd.DataFrame, definition: str, band: float,
                   grouping: str, exact: bool) -> tuple[pd.DataFrame, dict]:
    """Kaplan-Meier summaries, plus the fitted curves for plotting."""
    groups = {"all": np.ones(len(dur), dtype=bool)}
    if grouping == "regime":
        for key in rc.REGIME_ORDER:
            groups[key] = (dur["regime"] == key).to_numpy()
    else:
        groups["score_normal"] = (dur["score_band"] == "score_normal").to_numpy()
        groups["score_stress"] = (dur["score_band"] == "score_stress").to_numpy()
        groups["score_extreme"] = dur["score_extreme"].to_numpy()

    grid = np.unique(np.concatenate([
        np.exp(np.linspace(np.log(0.01), np.log(rc.MAX_HORIZON_S), 60)),
        np.asarray(rc.SURVIVAL_REPORT_S)]))

    rows: list[dict] = []
    curves: dict[tuple[str, str], dict] = {}
    for gname, m in groups.items():
        if m.sum() < 20:
            continue
        sub = dur.loc[m]
        for k in range(len(rc.RECOVERY_LEVELS)):
            name = LEVEL_NAMES[k]
            km = rs.kaplan_meier(sub[f"{name}_s"].to_numpy(),
                                 sub[f"{name}_event"].to_numpy(), grid)
            curves[(gname, name)] = km
            row = {"definition": definition, "band_bps": band,
                   "crossing": "exact" if exact else "grid_interpolated",
                   "grouping": grouping, "group": gname, "level": name,
                   "recovery_level": rc.RECOVERY_LEVELS[k],
                   "n_shocks": int(m.sum()), "n_days": int(sub["date"].nunique()),
                   "n_reached": int(sub[f"{name}_event"].sum()),
                   "share_reached": float(sub[f"{name}_event"].mean())}
            for t in rc.SURVIVAL_REPORT_S:
                row[f"P_T_gt_{t:g}s"] = rs.survival_at(km, t)
                row[f"at_risk_{t:g}s"] = float(
                    (sub[f"{name}_s"].to_numpy() >= t).sum())
            # Median and quartiles read off the survivor function; NaN when the
            # curve never falls that far inside the window.
            for q, lab in ((0.75, "q25"), (0.50, "median"), (0.25, "q75")):
                row[f"{lab}_s"] = rs.first_crossing(
                    km["event_times"], km["event_survival"], q, rising=False)
            # Conditional mean among those that did reach the level, for
            # comparison with papers that report exactly that.
            reached = sub.loc[sub[f"{name}_event"] == 1, f"{name}_s"]
            row["mean_s_given_reached"] = float(reached.mean()) if len(reached) else np.nan
            row["median_s_given_reached"] = float(reached.median()) if len(reached) else np.nan
            rows.append(row)
    return pd.DataFrame(rows), curves


# ---------------------------------------------------------------------------


def figure_survival(curves: dict, definition: str, grouping: str) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(2, 3, width=4.0, height=3.2)
    order = ([g for g in rc.REGIME_ORDER] if grouping == "regime"
             else list(rc.SCORE_ORDER))
    for j, k in enumerate(range(3)):
        name = LEVEL_NAMES[k]
        ax = axes[0, j]
        for gname in order:
            km = curves.get((gname, name))
            if km is None:
                continue
            ax.step(km["event_times"], km["event_survival"], where="post",
                    color=rc.REGIME_COLOR.get(gname, "#333"), lw=1.7,
                    label=f"{gname} (n={km['n']:,})")
        ax.set_xscale("log")
        ax.set_ylim(0, 1.02)
        ax.set_xlim(0.01, rc.MAX_HORIZON_S)
        pl.finish(ax, title=f"S(t) for {name} ({rc.RECOVERY_LEVELS[k]:.0%} refilled)",
                  xlabel="seconds since the shock (log)",
                  ylabel="P(not yet recovered)", legend=True,
                  note="Kaplan-Meier. Curves flatten where every remaining "
                       "shock has been censored.")

        ax = axes[1, j]
        for gname in order:
            km = curves.get((gname, name))
            if km is None or "at_risk" not in km:
                continue
            ax.plot(km["grid"], km["at_risk"], "-",
                    color=rc.REGIME_COLOR.get(gname, "#333"), lw=1.5,
                    label=gname)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlim(0.01, rc.MAX_HORIZON_S)
        pl.finish(ax, title=f"Number still at risk, {name}",
                  xlabel="seconds since the shock (log)", ylabel="shocks",
                  legend=True,
                  note="Both axes log. Read the curve above only where this "
                       "line is still high.")
    fig.suptitle(f"Test 2 - time to refill, Shock {definition}, "
                 f"{rc.PRIMARY_BAND_BPS:g} bps bid depth", x=0.01, ha="left",
                 fontsize=12, fontweight="semibold")
    pl.layout(fig, hspace=1.05)
    pl.save(fig, rc.FIG_DIR / f"t2_survival_{definition}_{grouping}.png", rc.FIG_DPI)


def figure_probabilities(tab: pd.DataFrame) -> None:
    sub = tab.loc[(tab["definition"] == "A") & (tab["grouping"] == "regime")
                  & (tab["crossing"] == "exact")
                  & (tab["band_bps"] == rc.PRIMARY_BAND_BPS)]
    if sub.empty:
        return
    pl.apply_style()
    fig, axes = pl.new_figure(1, 3, width=4.3, height=3.4)
    ts = [f"P_T_gt_{t:g}s" for t in rc.SURVIVAL_REPORT_S]
    x = np.arange(len(ts))
    for ax, level in zip(axes, ("T50", "T80", "T90")):
        s = sub.loc[sub["level"] == level]
        width = 0.8 / max(len(s), 1)
        for i, (_, row) in enumerate(s.iterrows()):
            ax.bar(x + i * width - 0.4 + width / 2,
                   [row[t] for t in ts], width=width * 0.92,
                   color=rc.REGIME_COLOR.get(row["group"], "#333"),
                   label=f"{row['group']} (n={int(row['n_shocks']):,})")
        ax.set_xticks(x)
        ax.set_xticklabels([f"{t:g}s" for t in rc.SURVIVAL_REPORT_S])
        ax.set_ylim(0, 1.02)
        pl.finish(ax, title=f"P(T > t) for {level}", xlabel="elapsed time t",
                  ylabel="probability not yet recovered", legend=True,
                  note="Kaplan-Meier survivor probabilities, so censored "
                       "shocks contribute up to the moment they were lost.")
    fig.suptitle("Test 2 - probability that the book has not refilled yet",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, hspace=1.05)
    pl.save(fig, rc.FIG_DIR / "t2_survival_probabilities.png", rc.FIG_DPI)


# ---------------------------------------------------------------------------


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    sh = sk.load()
    sm = p2.load_samples()
    tables, censor_rows = [], []

    for definition in ("A", "B"):
        for band in (rc.PRIMARY_BAND_BPS, rc.ROBUST_BAND_BPS):
            es = ev.build(definition, band, shock_table=sh, samples=sm)
            if es.n < 50:
                continue
            exact = band == rc.PRIMARY_BAND_BPS
            dur = durations(es) if exact else _grid_crossing(es)
            if not exact:
                dur["qty"] = es.table["qty"].to_numpy()
                dur["censor_reason"] = es.table["censor_reason"].to_numpy()
                dur["observable_s"] = es.table["observable_s"].to_numpy()
            for grouping in ("regime", "score_band"):
                tab, curves = survival_table(dur, definition, band, grouping, exact)
                tables.append(tab)
                if exact and definition in ("A", "B"):
                    figure_survival(curves, definition, grouping)
            for gname in ("all",) + rc.REGIME_ORDER:
                sub = dur if gname == "all" else dur.loc[dur["regime"] == gname]
                if sub.empty:
                    continue
                for key, v in sub["censor_reason"].value_counts().items():
                    censor_rows.append({
                        "definition": definition, "band_bps": band,
                        "group": gname, "censor_reason": str(key),
                        "n": int(v), "share": float(v) / len(sub)})
                # How long the group stays observable at all.
                censor_rows.append({
                    "definition": definition, "band_bps": band, "group": gname,
                    "censor_reason": "median_observable_s",
                    "n": int(len(sub)),
                    "share": float(sub["observable_s"].median())})
            if exact:
                med = tab.loc[(tab["group"] == "all") & (tab["level"] == "T50"),
                              "median_s"]
                print(f"  {definition}@{band:g}bps: {es.n:,} shocks, "
                      f"median T50 = "
                      f"{float(med.iloc[0]) if len(med) and np.isfinite(med.iloc[0]) else float('nan'):.3g} s")

    out = pd.concat(tables, ignore_index=True)
    out.to_csv(rc.TAB_DIR / "t2_recovery_survival.csv", index=False)
    pd.DataFrame(censor_rows).to_csv(rc.TAB_DIR / "t2_censoring.csv", index=False)
    figure_probabilities(out)
    return {"survival": out}
