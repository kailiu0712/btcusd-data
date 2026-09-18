"""
The Kraken SOL depth profile has sharp, repeatable spikes at particular
distances from the mid.  ``validate_kraken_sol`` shows they reproduce on each of
the three days; this asks what they are made of.

For each level, the dominant raw ``add`` size and its share of that level's
arrival volume.  A level built by many participants posting assorted sizes has a
low share; a level that is one algorithm's rung has a share near 1.  Order
lifetimes come from matching each ``add`` to the ``delete`` carrying the same
``order_id``, which this feed supports directly.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C  # noqa: E402
from sfcore import plotting as pl  # noqa: E402

OUT = C.ROOT / "figures" / "v2" / "validation"
POOLED = "#B5179E"


FILL_TOL_NS = int(1e6)


def load(ds: C.Dataset) -> pd.DataFrame:
    """One row per order: its level, size, lifetime, and whether it ever traded.

    Executions are **not** the same thing as a zero-qty delete.  That form marks
    an order fully consumed, which is only how 53% of trades appear; 78%
    coincide with a ``modify`` that reduces a resting order's size, which is a
    partial fill.  Judging execution on the delete alone therefore misses most
    of it, and misses it worst for large orders, which are the least likely to
    be consumed whole.

    So the order is followed properly: every row carrying its ``order_id`` is
    collected, each drop in its size is a removal, and a removal is an execution
    if a trade printed at the same price and resting side within a millisecond.
    Kraken reuses order ids, so a life is delimited by ``add`` rows rather than
    assuming an id appears once.
    """
    lo_ns, hi_ns = C.day_bounds_ns(ds.dates)
    q = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__quotes.parquet")
    qt = q["exch_ns"].to_numpy(np.int64)
    bt = np.rint(q["bid"].to_numpy() / ds.tick_size).astype(np.int64)
    at = np.rint(q["ask"].to_numpy() / ds.tick_size).astype(np.int64)

    parts = []
    for f in ds.files:
        t = pq.ParquetFile(C.DATA_DIR / f).read(
            columns=["exchange_timestamp", "event_type", "side", "price",
                     "qty", "order_id"]).to_pandas()
        t = t.assign(e=t["exchange_timestamp"].astype("int64").to_numpy())
        t = t[(t.e >= lo_ns) & (t.e < hi_ns)]
        t = t.assign(
            tick=np.rint(t["price"].to_numpy() / ds.tick_size).astype(np.int64),
            side_i=(t["side"].to_numpy().astype(str) == "sell").astype(np.int8))

        b = t[t.event_type.isin(["add", "modify", "delete"])]
        b = b.sort_values(["order_id", "e"]).copy()
        b["life"] = (b.event_type == "add").groupby(b.order_id).cumsum()
        b = b[b.life > 0]  # an order whose add predates the window
        g = b.groupby(["order_id", "life"], sort=False)
        b["prev"] = g["qty"].shift()

        # How much size left the book on this row.  A delete removes whatever
        # was still resting, whether it reports that size (a cancel) or 0 (a
        # full fill); a modify removes the decrement.
        b["dec"] = np.where(
            b.event_type == "modify", np.maximum(0.0, b.prev - b.qty),
            np.where(b.event_type == "delete", b.prev.fillna(b.qty), 0.0))

        tr = t[t.event_type == "trade"][["e", "tick", "side_i"]].copy()
        # Kraken's trade side is the aggressor, so the resting side consumed is
        # the opposite one.
        tr["side_i"] = 1 - tr["side_i"]
        tr["is_trade"] = True
        rem = b[(b.dec > 0) & (b.event_type != "add")]
        m = pd.merge_asof(rem.sort_values("e"), tr.sort_values("e"), on="e",
                          by=["tick", "side_i"], tolerance=FILL_TOL_NS,
                          direction="nearest")
        traded = (m.assign(hit=m.is_trade.notna())
                  .groupby(["order_id", "life"]).hit.any())

        # An order still resting when the file ends has no measurable lifetime;
        # taking its last modify would report a floor, not a life.
        closed = (b.assign(d=b.event_type == "delete")
                  .groupby(["order_id", "life"]).d.any())

        a = b[b.event_type == "add"].set_index(["order_id", "life"])
        a = a.assign(e_end=g["e"].last(), ever_traded=traded, closed=closed)
        a["ever_traded"] = a["ever_traded"].fillna(False)
        j = np.maximum(np.searchsorted(qt, a["e"].to_numpy(), side="right") - 1, 0)
        tick = a["tick"].to_numpy()
        a = a.assign(
            level=np.maximum(1, (np.abs(2 * tick - bt[j] - at[j]) + 1) // 2),
            life_s=np.where(
                a["closed"].to_numpy(),
                (a["e_end"].to_numpy() - a["e"].to_numpy()) / 1e9, np.nan))
        bad = a.life_s.notna() & (a.life_s < 0)
        assert not bad.any(), f"{int(bad.sum())} negative lifetimes in {f}"
        parts.append(a.reset_index()[["e", "qty", "level", "life_s",
                                      "ever_traded"]])
    return pd.concat(parts, ignore_index=True)


def fingerprint(a: pd.DataFrame, L: int) -> pd.DataFrame:
    rows = []
    for lv, g in a[a.level <= L].groupby("level"):
        by = g.groupby("qty").qty.sum().sort_values(ascending=False)
        alive = g[g.life_s.notna()]
        rows.append({
            "level": int(lv), "n_adds": len(g), "add_volume": g.qty.sum(),
            "dominant_size": float(by.index[0]),
            "dominant_share": float(by.iloc[0] / g.qty.sum()),
            "top3_share": float(by.iloc[:3].sum() / g.qty.sum()),
            "n_distinct_sizes": int(g.qty.nunique()),
            "median_life_s": float(alive.life_s.median()) if len(alive) else np.nan,
            "share_life_sub_resolution": float((alive.life_s == 0).mean())
            if len(alive) else np.nan,
            "share_life_under_1s": float((alive.life_s < 1.0).mean())
            if len(alive) else np.nan,
            # Any execution, partial or full - not just full consumption.
            "fill_share_of_orders": float(g.ever_traded.mean())})
    return pd.DataFrame(rows).sort_values("level")


def figure(ds, fp, shape):
    """Depth, concentration and churn on one x-axis.

    ``layout`` reserves row spacing from the tallest caption, so each panel
    carries its own short one rather than a single long note on the first.

    The churn panel deliberately avoids median lifetime: a fifth of orders are
    removed at the *same exchange timestamp* they arrived on, which is a zero
    on a log axis and a median of zero at several levels. Two shares on a linear
    axis say the same thing without the artefact.
    """
    fig, axes = pl.new_figure(nrows=3, width=7.2, height=3.1)
    lv = fp.level.to_numpy()

    axes[0].plot(shape.level, shape.Vbar_l, color=POOLED, linewidth=1.4)
    axes[0].set_yscale("log")
    axes[0].set_ylabel(f"mean resting\nsize, {ds.unit} (log)")
    pl.finish(axes[0], title=f"{ds.label} — what the depth spikes are made of",
              note="Mean total resting size at each distance from the mid.")

    axes[1].plot(lv, fp.dominant_share, color="#2A78D6", linewidth=1.4,
                 label="largest single size")
    axes[1].plot(lv, fp.top3_share, color="#DE6C06", linewidth=1.1,
                 label="largest three sizes")
    axes[1].set_ylim(0, 1.02)
    axes[1].set_ylabel("share of arrival\nvolume at that level")
    axes[1].legend(frameon=False, fontsize=7.5)
    pl.finish(axes[1], note=("Share of arrivals at each level carried by one "
                             "repeated order size. Near 1 means the level is a "
                             "single algorithm's rung, not a crowd."))

    axes[2].plot(lv, fp.share_life_sub_resolution, color="#0E9E6E",
                 linewidth=1.4, label="removed on the same exchange timestamp")
    axes[2].plot(lv, fp.share_life_under_1s, color="#B5179E", linewidth=1.1,
                 label="removed within 1 s")
    axes[2].set_ylim(0, 1.02)
    axes[2].set_ylabel("share of orders\nposted at that level")
    axes[2].legend(frameon=False, fontsize=7.5)
    pl.finish(axes[2], xlabel="level (ticks from the mid)",
              note=("How fast liquidity posted there is withdrawn. Median "
                    "lifetimes per level are in the accompanying CSV."))

    for ax in axes:
        ax.set_xscale("log")
        ax.grid(True, which="both", **pl.GRID_KW)
    pl.layout(fig)
    return pl.save(fig, OUT / "kraken_sol_ladder_fingerprint.png")


def main() -> None:
    pl.apply_style()
    OUT.mkdir(parents=True, exist_ok=True)
    ds = C.BY_KEY["kraken_sol"]
    a = load(ds)
    fp = fingerprint(a, ds.santafe_L)
    fp.to_csv(OUT / "kraken_sol_ladder_fingerprint.csv", index=False)

    shape = pd.read_csv(C.ROOT / "figures/v2/santafe_levels.csv")
    shape = shape[(shape.exchange == ds.exchange)
                  & (shape.asset == ds.asset)].sort_values("level")
    p = figure(ds, fp, shape)

    print(f"{ds.label}: {len(a):,} add rows with a level and a lifetime\n")
    show = fp[fp.level.isin([1, 2, 3, 5, 6, 7, 8, 10, 14, 15, 16, 20, 25, 30,
                             40, 50, 60, 85, 100])]
    print(show[["level", "add_volume", "dominant_size", "dominant_share",
                "top3_share", "n_distinct_sizes", "median_life_s",
                "fill_share_of_orders"]].to_string(index=False,
                float_format=lambda v: f"{v:,.4g}"))

    # The dominant size at the depth peak, and how it behaves.  Everything the
    # write-ups say about it is read back from here, so a re-run cannot leave a
    # stale number in the prose.
    peak = int(fp.loc[fp.level.between(2, 20), "add_volume"].idxmax())
    size = float(fp.loc[peak, "dominant_size"])
    big, oth = a[a.qty == size], a[a.qty != size]
    life = float(big.life_s.median())
    stat = {
        "dominant_size": size,
        "n_orders": int(len(big)),
        "share_of_arrival_volume": float(big.qty.sum() / a.qty.sum()),
        "median_life_s": life,
        "n_ever_traded": int(big.ever_traded.sum()),
        "share_ever_traded": float(big.ever_traded.mean()),
        "other_median_life_s": float(oth.life_s.median()),
        "other_share_ever_traded": float(oth.ever_traded.mean()),
        "level_p10": float(big.level.quantile(.1)),
        "level_p50": float(big.level.quantile(.5)),
        "level_p90": float(big.level.quantile(.9)),
        "fill_share_at_level_p50": float(
            fp.loc[fp.level == int(big.level.quantile(.5)),
                   "fill_share_of_orders"].iloc[0]),
    }
    stat.update(_reach(ds, life, int(stat["level_p50"])))
    (OUT / "kraken_sol_flicker.json").write_text(json.dumps(stat, indent=2))

    print(f"\n{size:g} {ds.unit} orders: {len(big):,} adds, "
          f"{stat['share_of_arrival_volume']:.1%} of all arrival volume")
    print(f"  median lifetime      {life:.3f} s")
    print(f"  share ever traded    {stat['share_ever_traded']:.4%} "
          f"({stat['n_ever_traded']:,} of {len(big):,})")
    print(f"  level distribution   p10 {stat['level_p10']:.0f}, "
          f"p50 {stat['level_p50']:.0f}, p90 {stat['level_p90']:.0f}")
    print(f"  all orders at level {stat['level_p50']:.0f} trade at "
          f"{stat['fill_share_at_level_p50']:.4%}")
    print(f"\ncompare, all other sizes: median lifetime "
          f"{stat['other_median_life_s']:.3f} s, "
          f"ever-traded share {stat['other_share_ever_traded']:.4%}")
    print(f"\ncould they have been reached? over a {life:.3f} s window the mid "
          f"moves")
    print(f"  >= {int(stat['level_p50']) - 1} ticks (enough to reach them) "
          f"{stat['p_mid_moves_far']:.4%} of the time, either direction")
    print(f"  p99 move {stat['mid_move_p99_ticks']:.2f} ticks, "
          f"p99.9 {stat['mid_move_p999_ticks']:.2f} ticks")
    print(f"\nfigure: {p}")


def _reach(ds: C.Dataset, life_s: float, level: int) -> dict:
    """Could the price even have reached these orders before they were pulled?

    An order resting ``level`` ticks from the mid has to see the mid travel
    about that far, on its own side, inside its lifetime.  This measures how
    often the mid moves that far over a window of that length - an upper bound
    on the execution probability, since it ignores both direction and queue.
    """
    q = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__quotes.parquet")
    mid = q["mid"].to_numpy().copy()
    qt = q["exch_ns"].to_numpy(np.int64).copy()
    j = np.minimum(np.searchsorted(qt, qt + int(life_s * 1e9)), len(mid) - 1)
    mv = np.abs(mid[j] - mid) / ds.tick_size
    need = max(level - 1, 1)
    return {"mid_move_window_s": life_s,
            "mid_move_p99_ticks": float(np.percentile(mv, 99)),
            "mid_move_p999_ticks": float(np.percentile(mv, 99.9)),
            "ticks_needed_to_reach": int(need),
            "p_mid_moves_far": float((mv >= need).mean())}


if __name__ == "__main__":
    main()
