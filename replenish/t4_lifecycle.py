"""
Test 4 - where the refill comes from.

Depth coming back tells you nothing about *why*.  Three different worlds look
identical in Test 1: makers reposting, the shock simply ending so nothing more
is consumed, and the aggressor walking away while cancellations stop.  The L3
tape separates them.  In 500 ms bins from 5 s before to 30 s after the shock,
on the bid side and within 5 bps of the mid:

    A(tau)  quantity added by new and amended passive orders,  BTC/s
    C(tau)  quantity cancelled,                                BTC/s
    M(tau)  quantity executed against,                         BTC/s
    N(tau)  = A - C - M, the net rate at which the band refills

Fill-related removals are attributed to M, never to C - see ``lifecycle.py``
for how, and for the share of traded quantity the attribution accounts for.

Clapham, Gomber, Lausen and Panz (2020) decompose resiliency into exactly this
kind of submission/cancellation balance; Biais, Hillion and Spatt (1995) is the
original event-by-event order-flow taxonomy; Lo and Hall (2015) is the
reference for the survival behaviour of the new orders that A(tau) counts.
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

TEST = "test4"
TITLE = "Order-flow decomposition of the refill"


def _bins() -> tuple[np.ndarray, np.ndarray]:
    n_bin = int(round((rc.LIFECYCLE_PRE_S + rc.LIFECYCLE_POST_S) / rc.LIFECYCLE_BIN_S))
    edges = -rc.LIFECYCLE_PRE_S + rc.LIFECYCLE_BIN_S * np.arange(n_bin + 1)
    centres = 0.5 * (edges[:-1] + edges[1:])
    return edges, centres


def decompose(events: lc.AtomicEvents, table: pd.DataFrame, grouping: str,
              definition: str, band_bps: float) -> pd.DataFrame:
    """Per-shock-average add / cancel / execute rates around the shock."""
    edges, centres = _bins()
    n_bin = len(centres)

    if grouping == "regime":
        names = ["all"] + [g for g in rc.REGIME_ORDER]
        key = table["regime"].to_numpy()
        gid = np.array([names.index(k) if k in names else -1 for k in key])
    else:
        names = ["all", "score_normal", "score_stress", "score_extreme"]
        gid = np.full(len(table), -1)
        gid[(table["score_band"] == "score_normal").to_numpy()] = 1
        gid[(table["score_band"] == "score_stress").to_numpy()] = 2

    acc = np.zeros((len(names), n_bin, 3))
    counts = np.zeros(len(names))
    off = events.off_bps()
    shock_exch = table["exch_ns"].to_numpy(np.int64)

    # "all" first, then each group, so a shock contributes to both.
    for g, name in enumerate(names):
        if name == "all":
            sel = np.ones(len(table), dtype=bool)
        elif name == "score_extreme":
            sel = table["score_extreme"].to_numpy()
        else:
            sel = gid == g
        if sel.sum() < 20:
            continue
        counts[g] = sel.sum()
        lc.bin_events(
            np.ascontiguousarray(shock_exch[sel]),
            np.zeros(int(sel.sum()), dtype=np.int64), 1,
            events.exch, events.kind, events.qty, off, events.side,
            np.int64(rc.LIFECYCLE_PRE_S * 1e9), np.int64(rc.LIFECYCLE_POST_S * 1e9),
            np.int64(rc.LIFECYCLE_BIN_S * 1e9), float(band_bps),
            acc[g:g + 1])

    rows: list[dict] = []
    for g, name in enumerate(names):
        if counts[g] == 0:
            continue
        scale = counts[g] * rc.LIFECYCLE_BIN_S
        a = acc[g, :, lc.KIND_ADD] / scale
        c = acc[g, :, lc.KIND_CANCEL] / scale
        m = acc[g, :, lc.KIND_EXEC] / scale
        net = a - c - m
        cum = np.cumsum(net) * rc.LIFECYCLE_BIN_S
        for b in range(n_bin):
            rows.append({
                "definition": definition, "band_bps": band_bps,
                "grouping": grouping, "group": name,
                "n_shocks": int(counts[g]), "tau_s": float(centres[b]),
                "add_btc_per_s": float(a[b]), "cancel_btc_per_s": float(c[b]),
                "exec_btc_per_s": float(m[b]), "net_btc_per_s": float(net[b]),
                "cumulative_net_btc": float(cum[b]),
            })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------


def figure(tab: pd.DataFrame, definition: str) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(2, 2, width=5.4, height=3.4)
    sub = tab.loc[(tab["definition"] == definition)
                  & (tab["grouping"] == "regime")]

    for ax, group in zip(axes[0], ("normal", "stressed")):
        g = sub.loc[sub["group"] == group].sort_values("tau_s")
        if g.empty:
            continue
        ax.plot(g["tau_s"], g["add_btc_per_s"], "-", lw=1.7, color="#1E8449",
                label="A: added")
        ax.plot(g["tau_s"], g["cancel_btc_per_s"], "-", lw=1.7, color="#C0392B",
                label="C: cancelled")
        ax.plot(g["tau_s"], g["exec_btc_per_s"], "-", lw=1.7, color="#B7950B",
                label="M: executed")
        ax.plot(g["tau_s"], g["net_btc_per_s"], "-", lw=2.1, color="#111827",
                label="N = A - C - M")
        ax.axvline(0.0, **pl.REFERENCE_KW)
        ax.axhline(0.0, color="#9CA3AF", lw=0.8)
        pl.finish(ax, title=f"{group} (n={int(g['n_shocks'].iloc[0]):,} shocks)",
                  xlabel="seconds relative to the shock",
                  ylabel=f"BTC/s within {rc.PRIMARY_BAND_BPS:g} bps of mid, bid side",
                  legend=True,
                  note="Per-shock average rate. Fill-driven removals are in M, "
                       "not in C.")

    ax = axes[1, 0]
    for group in rc.REGIME_ORDER:
        g = sub.loc[sub["group"] == group].sort_values("tau_s")
        if g.empty:
            continue
        ax.plot(g["tau_s"], g["net_btc_per_s"], "-", lw=1.8,
                color=rc.REGIME_COLOR.get(group, "#333"), label=group)
    ax.axvline(0.0, **pl.REFERENCE_KW)
    ax.axhline(0.0, color="#9CA3AF", lw=0.8)
    pl.finish(ax, title="Net refill rate N(tau), by regime",
              xlabel="seconds relative to the shock", ylabel="BTC/s",
              legend=True,
              note="Positive means the band is filling faster than it is "
                   "being drained.")

    ax = axes[1, 1]
    for group in rc.REGIME_ORDER:
        g = sub.loc[sub["group"] == group].sort_values("tau_s")
        if g.empty:
            continue
        ax.plot(g["tau_s"], g["cumulative_net_btc"], "-", lw=1.8,
                color=rc.REGIME_COLOR.get(group, "#333"), label=group)
    ax.axvline(0.0, **pl.REFERENCE_KW)
    ax.axhline(0.0, color="#9CA3AF", lw=0.8)
    pl.finish(ax, title="Cumulative net quantity added since -5 s",
              xlabel="seconds relative to the shock", ylabel="BTC",
              legend=True,
              note="The integral of N. Its drop at zero is the shock; its "
                   "slope afterwards is the refill.")

    fig.suptitle(f"Test 4 - order-flow decomposition, Shock {definition}",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig, hspace=1.05)
    pl.save(fig, rc.FIG_DIR / f"t4_decomposition_{definition}.png", rc.FIG_DPI)


# ---------------------------------------------------------------------------


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    sh = sk.load()
    sm = p2.load_samples()
    events = lc.build()
    print(f"  {events.diagnostics['lifecycle_rows']:,} lifecycle rows -> "
          f"{len(events.exch):,} atomic events; fill matcher placed "
          f"{events.diagnostics['matched_share_in_band']:.1%} of in-band "
          f"traded quantity")

    tabs = []
    for definition in ("A", "B"):
        es = ev.build(definition, rc.PRIMARY_BAND_BPS, shock_table=sh, samples=sm)
        table = es.table.loc[es.table["lifecycle"]].reset_index(drop=True)
        if len(table) < 50:
            continue
        for grouping in ("regime", "score_band"):
            tabs.append(decompose(events, table, grouping, definition,
                                  rc.PRIMARY_BAND_BPS))
        if definition == "B":
            print(f"  Shock B lifecycle subsample: {len(table):,} shocks "
                  f"(capped at {rc.LIFECYCLE_SHOCK_B_CAP:,}, day-stratified)")
        else:
            print(f"  Shock A: {len(table):,} shocks with lifecycle rows")

    tab = pd.concat(tabs, ignore_index=True)
    tab.to_csv(rc.TAB_DIR / "t4_decomposition.csv", index=False)
    pd.DataFrame([events.diagnostics]).to_csv(
        rc.TAB_DIR / "t4_fill_attribution_diagnostics.csv", index=False)
    for definition in ("A", "B"):
        if (tab["definition"] == definition).any():
            figure(tab, definition)
    return {"decomposition": tab, "events": events}
