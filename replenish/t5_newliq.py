"""
Test 5 - is the liquidity that comes back real?

Depth that reappears and is pulled again a quarter of a second later is not
liquidity a liquidation can use.  This test follows the individual orders that
arrive in the first second after a shock - new passive bids posted within 5 bps
of the mid - and asks what has become of the quantity they posted after 50 ms,
100 ms, 500 ms and 1 s:

    P_rest    still resting
    P_exec    traded against
    P_cancel  cancelled, or amended away from the price it was posted at

The three shares are of the order's **original** quantity and sum to one, so a
partial fill splits across them rather than forcing a single label.

Lo and Hall (2015) model limit-order lifetimes as a survival problem and find
short expected lives with heavy tails; Clapham et al. (2020) read the
submission/cancellation balance after a shock the same way this test does.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from numba import njit

from sfcore import plotting as pl

from . import lifecycle as lc
from . import pass2_windows as p2
from . import rpconfig as rc
from . import rpevents as ev
from . import shocks as sk

TEST = "test5"
TITLE = "Fate of the liquidity posted right after a shock"


@njit(cache=True, nogil=True)
def _follow(cand_key, cand_t0, cand_q0,
            rem_key_sorted, rem_exch, rem_qty, rem_kind,
            key_start, key_end, ages_ns, out_exec, out_cancel):
    """Cumulative executed and cancelled quantity of each order, by age."""
    n = cand_key.shape[0]
    n_age = ages_ns.shape[0]
    for i in range(n):
        lo = key_start[i]
        hi = key_end[i]
        if lo < 0:
            continue
        for a in range(n_age):
            limit = cand_t0[i] + ages_ns[a]
            e = 0.0
            c = 0.0
            for j in range(lo, hi):
                t = rem_exch[j]
                if t <= cand_t0[i] or t > limit:
                    continue
                if rem_kind[j] == 2:
                    e += rem_qty[j]
                else:
                    c += rem_qty[j]
            if e + c > cand_q0[i]:
                scale = cand_q0[i] / (e + c)
                e *= scale
                c *= scale
            out_exec[i, a] = e
            out_cancel[i, a] = c


def candidates(tape: pd.DataFrame, events: lc.AtomicEvents,
               shock_exch: np.ndarray) -> pd.DataFrame:
    """New in-band bid orders posted in the first second after each shock."""
    etype = tape["etype"].to_numpy(np.int8)
    side = tape["side"].to_numpy(np.int8)
    qty = tape["qty"].to_numpy(np.float64)
    qty_prev = tape["qty_prev"].to_numpy(np.float64)
    tick = tape["tick"].to_numpy(np.int32)
    mid = tape["mid"].to_numpy(np.float64)
    exch = tape["exch_ns"].to_numpy(np.int64)
    key = tape["order_key"].to_numpy(np.int64)

    px = tick.astype(np.float64) * rc.TICK_SIZE
    with np.errstate(invalid="ignore", divide="ignore"):
        off = (mid - px) / mid * 1e4

    fresh = ((etype == lc.ET_ADD) & (side == lc.SIDE_BID) & (qty_prev == 0.0)
             & (qty > 0) & np.isfinite(off) & (off >= 0.0)
             & (off <= rc.PRIMARY_BAND_BPS))

    # An order qualifies if it lands inside some shock's first second.  Windows
    # overlap, so it is attributed to the nearest preceding shock.
    idx = np.searchsorted(shock_exch, exch, side="right") - 1
    ok = fresh & (idx >= 0)
    lag = np.full(len(exch), np.inf)
    lag[ok] = (exch[ok] - shock_exch[idx[ok]]) / 1e9
    ok &= (lag > 0) & (lag <= rc.NEWLIQ_POST_WINDOW_S)

    out = pd.DataFrame({
        "order_key": key[ok], "t0_ns": exch[ok], "q0": qty[ok],
        "off_bps": off[ok], "shock_row": idx[ok], "lag_s": lag[ok],
    })
    return out.drop_duplicates(subset=["order_key", "t0_ns"]).reset_index(drop=True)


def classify(cand: pd.DataFrame, events: lc.AtomicEvents) -> pd.DataFrame:
    """Attach cumulative executed / cancelled / resting shares by age."""
    rem = events.kind != lc.KIND_ADD
    r_key = events.order_key[rem]
    r_exch = events.exch[rem]
    r_qty = events.qty[rem]
    r_kind = events.kind[rem]
    order = np.lexsort((r_exch, r_key))
    r_key, r_exch, r_qty, r_kind = (np.ascontiguousarray(r_key[order]),
                                    np.ascontiguousarray(r_exch[order]),
                                    np.ascontiguousarray(r_qty[order]),
                                    np.ascontiguousarray(r_kind[order]))

    ck = cand["order_key"].to_numpy(np.int64)
    start = np.searchsorted(r_key, ck, side="left")
    end = np.searchsorted(r_key, ck, side="right")
    start = np.where(end > start, start, -1)

    ages_ns = np.round(np.asarray(rc.NEWLIQ_AGES_S) * 1e9).astype(np.int64)
    n, n_age = len(cand), len(ages_ns)
    out_exec = np.zeros((n, n_age))
    out_cancel = np.zeros((n, n_age))
    _follow(ck, cand["t0_ns"].to_numpy(np.int64), cand["q0"].to_numpy(np.float64),
            r_key, r_exch, r_qty, r_kind,
            start.astype(np.int64), end.astype(np.int64), ages_ns,
            out_exec, out_cancel)

    res = cand.copy()
    for a, age in enumerate(rc.NEWLIQ_AGES_S):
        res[f"exec_{age:g}"] = out_exec[:, a]
        res[f"cancel_{age:g}"] = out_cancel[:, a]
        res[f"rest_{age:g}"] = np.maximum(
            cand["q0"].to_numpy() - out_exec[:, a] - out_cancel[:, a], 0.0)
    return res


def summarise(res: pd.DataFrame, table: pd.DataFrame, definition: str,
              grouping: str) -> pd.DataFrame:
    """Quantity- and count-weighted shares by group and age."""
    lab = (table["regime"] if grouping == "regime" else table["score_band"])
    lab = lab.to_numpy()
    extreme = table["score_extreme"].to_numpy()
    row_lab = lab[res["shock_row"].to_numpy()]
    row_ext = extreme[res["shock_row"].to_numpy()]

    groups = {"all": np.ones(len(res), dtype=bool)}
    if grouping == "regime":
        for g in rc.REGIME_ORDER:
            groups[g] = row_lab == g
    else:
        groups["score_normal"] = row_lab == "score_normal"
        groups["score_stress"] = row_lab == "score_stress"
        groups["score_extreme"] = row_ext

    rows: list[dict] = []
    for gname, m in groups.items():
        if m.sum() < 50:
            continue
        sub = res.loc[m]
        q0 = sub["q0"].to_numpy()
        for age in rc.NEWLIQ_AGES_S:
            e = sub[f"exec_{age:g}"].to_numpy()
            c = sub[f"cancel_{age:g}"].to_numpy()
            r = sub[f"rest_{age:g}"].to_numpy()
            tot = q0.sum()
            rows.append({
                "definition": definition, "grouping": grouping, "group": gname,
                "age_s": float(age), "n_orders": int(len(sub)),
                "total_q0_btc": float(tot),
                "median_order_btc": float(np.median(q0)),
                "median_distance_bps": float(np.median(sub["off_bps"])),
                "P_rest": float(r.sum() / tot) if tot > 0 else np.nan,
                "P_exec": float(e.sum() / tot) if tot > 0 else np.nan,
                "P_cancel": float(c.sum() / tot) if tot > 0 else np.nan,
                "P_rest_by_count": float(np.mean(r >= q0 * 0.999)),
                "P_fully_gone_by_count": float(np.mean(r <= q0 * 0.001)),
            })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------


def figure(tab: pd.DataFrame, definition: str) -> None:
    pl.apply_style()
    fig, axes = pl.new_figure(1, 3, width=4.3, height=3.6)
    sub = tab.loc[(tab["definition"] == definition) & (tab["grouping"] == "regime")]
    groups = [g for g in ("normal", "stressed") if (sub["group"] == g).any()]

    ax = axes[0]
    width = 0.8 / max(len(groups), 1)
    x = np.arange(len(rc.NEWLIQ_AGES_S))
    for i, g in enumerate(groups):
        s = sub.loc[sub["group"] == g].sort_values("age_s")
        bottom = np.zeros(len(s))
        for field, colour, lab in (("P_rest", "#1E8449", "resting"),
                                   ("P_exec", "#B7950B", "executed"),
                                   ("P_cancel", "#C0392B", "cancelled")):
            ax.bar(x + i * width - 0.4 + width / 2, s[field], bottom=bottom,
                   width=width * 0.9, color=colour, alpha=0.85,
                   label=lab if i == 0 else None)
            bottom = bottom + s[field].to_numpy()
    ax.set_xticks(x)
    ax.set_xticklabels([f"{a*1000:g} ms" for a in rc.NEWLIQ_AGES_S])
    ax.set_ylim(0, 1.28)
    ax.legend(loc="upper center", ncol=3, fontsize=7.5, frameon=False)
    pl.finish(ax, title="Fate of newly posted bid quantity",
              xlabel="age of the order", ylabel="share of original quantity",
              note=f"Left bar of each pair is {groups[0] if groups else '-'}, "
                   f"right is {groups[-1] if len(groups) > 1 else '-'}.")

    for ax, field, lab in ((axes[1], "P_rest", "still resting"),
                           (axes[2], "P_cancel", "cancelled")):
        for g in rc.REGIME_ORDER:
            s = sub.loc[sub["group"] == g].sort_values("age_s")
            if s.empty:
                continue
            ax.plot(s["age_s"] * 1000, s[field], "o-", lw=1.8, ms=5,
                    color=rc.REGIME_COLOR.get(g, "#333"),
                    label=f"{g} (n={int(s['n_orders'].iloc[0]):,})")
        ax.set_xscale("log")
        ax.set_ylim(0, 1.0)
        pl.finish(ax, title=f"Share {lab}, by regime",
                  xlabel="age of the order (ms, log)",
                  ylabel=f"share {lab}", legend=True,
                  note="Quantity-weighted over the original size, so partial "
                       "fills split across the three shares.")
    fig.suptitle(f"Test 5 - does the refilled liquidity stay? Shock {definition}",
                 x=0.01, ha="left", fontsize=12, fontweight="semibold")
    pl.layout(fig)
    pl.save(fig, rc.FIG_DIR / f"t5_new_liquidity_{definition}.png", rc.FIG_DPI)


# ---------------------------------------------------------------------------


def run(cfg) -> dict:
    print(f"[{TEST}] {TITLE}")
    sh = sk.load()
    sm = p2.load_samples()
    tape = p2.load_lifecycle(lc.LIFECYCLE_LOAD_COLUMNS)
    events = lc.build(tape)

    tabs = []
    for definition in ("A", "B"):
        es = ev.build(definition, rc.PRIMARY_BAND_BPS, shock_table=sh, samples=sm)
        table = es.table.loc[es.table["lifecycle"]].reset_index(drop=True)
        if len(table) < 50:
            continue
        cand = candidates(tape, events, table["exch_ns"].to_numpy(np.int64))
        if cand.empty:
            print(f"  Shock {definition}: no qualifying new orders")
            continue
        res = classify(cand, events)
        for grouping in ("regime", "score_band"):
            tabs.append(summarise(res, table, definition, grouping))
        if definition == "A":
            res.to_parquet(rc.CACHE_DIR / "full" / "t5_orders.parquet", index=False)
        print(f"  Shock {definition}: {len(cand):,} new in-band bid orders "
              f"({len(cand)/len(table):.1f} per shock), median size "
              f"{cand['q0'].median():.4f} BTC")

    tab = pd.concat(tabs, ignore_index=True)
    tab.to_csv(rc.TAB_DIR / "t5_new_liquidity.csv", index=False)
    for definition in ("A", "B"):
        if (tab["definition"] == definition).any():
            figure(tab, definition)
    return {"new_liquidity": tab}
