"""
Is the stress rule load-bearing?

The binary stress definition this module uses - stressed when at least two of
{sigma_60s > Q80, spread > Q80, D_5bps < Q20} hold - is specified in
``prompt.md``.  It is a reasonable rule and it is also an arbitrary one: the
three variables are the standard liquidity dimensions, but nothing in the
literature fixes the quantiles at 80/80/20 or the vote at two of three.  The
right answer to "why those numbers" is not an argument, it is a table showing
what happens under other numbers.

This module re-labels the *same* shocks under a grid of alternative rules and
recomputes the three headline results:

    Q*_90(5 bps, 1 s)                      the slice-size number
    share reaching 20 BTC within 30 s      the un-normalised comparison
    P_rest at 1 s                          the durability discount

Nothing upstream depends on the label - Shock A is selected on absolute BTC
size, and the horizon samples were written before any labelling - so a sweep is
pure re-partitioning of a fixed event set.  That is what makes it cheap, and it
is also what makes it a fair test: every variant sees exactly the same shocks.

Four families of variant are run:

*   quantile sweep on volatility and on depth, holding the vote at two of three;
*   the vote itself, at one, two and three of three;
*   leave-one-condition-out, which matters most for the depth condition because
    that is the one that induces the trough selection Control 2 measures;
*   the continuous score, which is an independent labelling rather than a
    perturbation of this one.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import plotting as pl

from . import pass2_windows as p2
from . import rpconfig as rc
from . import rpevents as ev
from . import rpstats as rs
from . import shocks as sk
from . import stress as st
from . import t3_capacity as t3

TEST = "sensitivity"
TITLE = "Sensitivity of the regime result to the stress rule"

#: Absolute depth level for the un-normalised headline, BTC.
HEADLINE_LEVEL_BTC = 20.0
#: Horizon for the slice-size headline, seconds.
HEADLINE_TAU_S = 1.0
#: Order age for the durability headline, seconds.
HEADLINE_AGE_S = 1.0
#: A variant is only reported when both arms clear this many shocks.
MIN_PER_ARM = 40


def _label(vol, spr, dep, thr_vol, thr_spr_ticks, thr_dep, k, use) -> np.ndarray:
    """Regime array under one rule.  ``use`` selects which conditions count."""
    conds = []
    if "vol" in use:
        conds.append(vol > thr_vol)
    if "spread" in use:
        conds.append(spr > thr_spr_ticks)
    if "depth" in use:
        conds.append(dep < thr_dep)
    n_cond = np.sum(conds, axis=0)
    out = np.full(len(vol), "intermediate", dtype=object)
    out[n_cond == 0] = "normal"
    out[n_cond >= k] = "stressed"
    return out


def _variants(pop: pd.DataFrame) -> list[dict]:
    """The grid of rules, each with the thresholds it implies on ``pop``."""
    vol = pop["vol_60s_bps"].to_numpy(np.float64)
    spr = pop["spread_ticks"].to_numpy(np.float64)
    dep = pop["depth_bid_5bps"].to_numpy(np.float64)

    def q(a, p):
        return float(np.nanquantile(a, p))

    out: list[dict] = []
    base = dict(vol_q=0.80, spread_ticks=1.0, depth_q=0.20, k=2,
                use=("vol", "spread", "depth"))

    out.append({"family": "baseline", "name": "as specified", **base})
    for vq in (0.70, 0.75, 0.85, 0.90):
        out.append({"family": "volatility quantile",
                    "name": f"sigma > Q{int(vq*100)}", **{**base, "vol_q": vq}})
    for dq in (0.10, 0.15, 0.30, 0.40):
        out.append({"family": "depth quantile",
                    "name": f"D_5bps < Q{int(dq*100)}", **{**base, "depth_q": dq}})
    out.append({"family": "spread threshold", "name": "spread > 2 ticks",
                **{**base, "spread_ticks": 2.0}})
    out.append({"family": "spread threshold", "name": "spread > 4 ticks",
                **{**base, "spread_ticks": 4.0}})
    for k in (1, 3):
        out.append({"family": "vote", "name": f"at least {k} of 3",
                    **{**base, "k": k}})
    out.append({"family": "leave one out", "name": "drop depth (vol+spread, 2 of 2)",
                **{**base, "use": ("vol", "spread"), "k": 2}})
    out.append({"family": "leave one out", "name": "drop spread (vol+depth, 2 of 2)",
                **{**base, "use": ("vol", "depth"), "k": 2}})
    out.append({"family": "leave one out", "name": "drop volatility (spread+depth, 2 of 2)",
                **{**base, "use": ("spread", "depth"), "k": 2}})

    for v in out:
        v["thr_vol"] = q(vol, v["vol_q"])
        v["thr_dep"] = q(dep, v["depth_q"])
        v["thr_spr"] = v["spread_ticks"]
    return out


def _headlines(es: ev.EventSet, regime_of_shock: np.ndarray,
               orders: pd.DataFrame | None, order_regime: np.ndarray | None,
               ) -> dict:
    """The three headline numbers under one labelling."""
    hz = es.horizons_s
    k_tau = int(np.argmin(np.abs(hz - HEADLINE_TAU_S)))
    out: dict = {}
    for arm in ("normal", "stressed"):
        m = regime_of_shock == arm
        out[f"n_{arm}"] = int(m.sum())
        if m.sum() < MIN_PER_ARM:
            out[f"qstar_{arm}"] = np.nan
            out[f"reach20_{arm}"] = np.nan
            out[f"prest_{arm}"] = np.nan
            continue
        out[f"qstar_{arm}"] = t3._q_star(es.depth[m, k_tau], rc.CAPACITY_TARGET)
        d = es.depth[m]
        hit = np.array([rs.first_crossing(hz, d[i], HEADLINE_LEVEL_BTC)
                        for i in range(len(d))])
        out[f"reach20_{arm}"] = float(np.isfinite(hit).mean())
        if orders is not None and order_regime is not None:
            sel = order_regime == arm
            if sel.sum() >= 200:
                q0 = orders.loc[sel, "q0"].to_numpy()
                rest = orders.loc[sel, f"rest_{HEADLINE_AGE_S:g}"].to_numpy()
                out[f"prest_{arm}"] = float(rest.sum() / q0.sum())
            else:
                out[f"prest_{arm}"] = np.nan
        else:
            out[f"prest_{arm}"] = np.nan

    for key, lo, hi in (("qstar", "stressed", "normal"),
                        ("reach20", "stressed", "normal"),
                        ("prest", "stressed", "normal")):
        a, b = out.get(f"{key}_{lo}"), out.get(f"{key}_{hi}")
        out[f"{key}_ratio_stressed_over_normal"] = (
            a / b if a is not None and b not in (None, 0) and np.isfinite(a)
            and np.isfinite(b) else np.nan)
    return out


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    sh = sk.load()
    sm = p2.load_samples()
    es = ev.build("A", rc.PRIMARY_BAND_BPS, shock_table=sh, samples=sm)
    t = es.table

    # Thresholds are set on the same population the module uses: every
    # candidate seller-initiated aggressive order over the full sample.
    pop = st.load()
    pop = pop.loc[pop["candidate"] & (pop["sign"] < 0)]

    orders_path = rc.CACHE_DIR / "full" / "t5_orders.parquet"
    orders = None
    shock_row = None
    if orders_path.exists():
        import pyarrow.parquet as pq
        orders = pq.read_table(orders_path).to_pandas()
        lifecycle_table = t.loc[t["lifecycle"]].reset_index(drop=True)
        shock_row = orders["shock_row"].to_numpy()
        # Map a lifecycle-table row back to its position in the event set.
        life_pos = np.flatnonzero(t["lifecycle"].to_numpy())

    vol = t["vol_60s_bps"].to_numpy(np.float64)
    spr = t["spread_ticks"].to_numpy(np.float64)
    dep = t["depth_bid_5bps"].to_numpy(np.float64)

    rows: list[dict] = []
    for v in _variants(pop):
        lab = _label(vol, spr, dep, v["thr_vol"], v["thr_spr"], v["thr_dep"],
                     v["k"], v["use"])
        ord_lab = None
        if orders is not None:
            ord_lab = lab[life_pos][shock_row]
        h = _headlines(es, lab, orders, ord_lab)
        rows.append({
            "family": v["family"], "rule": v["name"],
            "conditions": "+".join(v["use"]), "vote_k": v["k"],
            "thr_vol_bps": v["thr_vol"], "thr_spread_ticks": v["thr_spr"],
            "thr_depth_btc": v["thr_dep"],
            "share_stressed_in_population": float(np.mean(
                _label(pop["vol_60s_bps"].to_numpy(np.float64),
                       pop["spread_ticks"].to_numpy(np.float64),
                       pop["depth_bid_5bps"].to_numpy(np.float64),
                       v["thr_vol"], v["thr_spr"], v["thr_dep"], v["k"],
                       v["use"]) == "stressed")),
            **h,
        })

    # The continuous score is an independent labelling, not a perturbation.
    score_lab = np.where(t["score_band"].to_numpy() == "score_stress", "stressed",
                         np.where(t["score_band"].to_numpy() == "score_normal",
                                  "normal", "intermediate"))
    ord_lab = score_lab[life_pos][shock_row] if orders is not None else None
    h = _headlines(es, score_lab, orders, ord_lab)
    rows.append({"family": "independent labelling",
                 "rule": "continuous score, bottom 50% vs top 20%",
                 "conditions": "z(log sigma)+z(log spread)-z(log depth)",
                 "vote_k": np.nan, "thr_vol_bps": np.nan,
                 "thr_spread_ticks": np.nan, "thr_depth_btc": np.nan,
                 "share_stressed_in_population": 0.20, **h})

    out = pd.DataFrame(rows)
    out.to_csv(rc.TAB_DIR / "sensitivity_stress_rule.csv", index=False)
    figure(out)

    base = out.loc[out["rule"] == "as specified"].iloc[0]
    ok = out.dropna(subset=["qstar_ratio_stressed_over_normal"])
    print(f"  {len(out)} rules; baseline Q*_90 ratio stressed/normal = "
          f"{base['qstar_ratio_stressed_over_normal']:.3f}")
    print(f"  across all rules: Q*_90 ratio in "
          f"[{ok['qstar_ratio_stressed_over_normal'].min():.3f}, "
          f"{ok['qstar_ratio_stressed_over_normal'].max():.3f}], "
          f"reach-20BTC ratio in "
          f"[{ok['reach20_ratio_stressed_over_normal'].min():.3f}, "
          f"{ok['reach20_ratio_stressed_over_normal'].max():.3f}]")
    return {"sensitivity": out}


def figure(out: pd.DataFrame) -> None:
    pl.apply_style()
    sub = out.dropna(subset=["qstar_ratio_stressed_over_normal"]).copy()
    sub = sub.sort_values(["family", "share_stressed_in_population"])
    fig, axes = pl.new_figure(1, 3, width=4.6, height=4.6)

    y = np.arange(len(sub))
    labels = [f"{r.rule}" for r in sub.itertuples()]
    base_mask = (sub["rule"] == "as specified").to_numpy()

    for ax, col, title, xlab, ref in (
            (axes[0], "qstar_ratio_stressed_over_normal",
             f"Q*_90 at {HEADLINE_TAU_S:g} s", "stressed / normal", 1.0),
            (axes[1], "reach20_ratio_stressed_over_normal",
             f"reaches {HEADLINE_LEVEL_BTC:g} BTC in 30 s",
             "stressed / normal", 1.0),
            (axes[2], "prest_ratio_stressed_over_normal",
             f"still resting at {HEADLINE_AGE_S:g} s", "stressed / normal", 1.0)):
        vals = sub[col].to_numpy(float)
        colours = np.where(base_mask, "#111827", "#2C6FBB")
        ax.barh(y, vals, color=list(colours), alpha=0.85, height=0.72)
        ax.axvline(ref, **pl.REFERENCE_KW)
        ax.set_yticks(y)
        ax.set_yticklabels(labels if ax is axes[0] else [""] * len(y),
                           fontsize=7)
        ax.invert_yaxis()
        pl.finish(ax, title=title, xlabel=xlab,
                  note="Black bar is the rule as specified. Every bar uses the "
                       "same shocks, re-partitioned. Left of the dashed line "
                       "means the stressed book is worse.")
    fig.suptitle("Sensitivity - does the regime result depend on the stress rule?",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig)
    pl.save(fig, rc.FIG_DIR / "sensitivity_stress_rule.png", rc.FIG_DPI)
