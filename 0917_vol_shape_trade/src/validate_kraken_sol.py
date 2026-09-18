"""
Kraken SOL/USD looked odd, so re-estimate it one day at a time and see what
holds.

Two things about the pooled profile are worth testing rather than explaining
away.  Depth, arrivals and cancellations all spike together around levels 6-8,
and there is a cliff at level 16.  A feature that is real should reappear on
each of the three days on its own; one that comes from a single session, a
single participant or a reconstruction artefact should not.

So: run the same estimator separately over 05, 06 and 07 August, each with the
previous day fed through as warmup so the book is fully built before measurement
starts, and plot the three profiles against the pooled one.  Nothing is averaged
and nothing is smoothed - if the days disagree, that has to be visible.

A second pass asks where the level 6-8 mass actually comes from, using the raw
``add`` rows: which hours, which order sizes, and which prices on the cent grid.
"""

from __future__ import annotations

import dataclasses
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C  # noqa: E402
import v2_santafe as V2  # noqa: E402
from sfcore import plotting as pl  # noqa: E402

KEY = "kraken_sol"
OUT = C.ROOT / "figures" / "v2" / "validation"
# One colour per day plus the pooled reference, from the validated palette.
DAY_COLOURS = ("#2A78D6", "#DE6C06", "#0E9E6E")
POOLED = "#B5179E"


# --------------------------------------------------------------- per-day runs
def day_datasets(ds: C.Dataset) -> list[tuple[str, C.Dataset]]:
    """One ``Dataset`` per evaluation day, each warmed up on the day before.

    Day 1 keeps the configured warmup file; days 2 and 3 use the preceding
    evaluation day, which is exactly what the pooled run feeds the book before
    it reaches them.
    """
    out = []
    prior = ds.warmup_file
    for i, (date, f) in enumerate(zip(ds.dates, ds.files)):
        out.append((date, dataclasses.replace(
            ds, key=f"{ds.key}_{date}", dates=(date,), files=(f,),
            warmup_date=None if prior is None else "prior",
            warmup_file=prior, label=f"{ds.label} {date}")))
        prior = f
    return out


def run_days(ds: C.Dataset, fresh: bool = False):
    """Estimate each day, caching so the plots can be reworked cheaply."""
    tabs, diags = {}, {}
    for date, d1 in day_datasets(ds):
        pt = C.CACHE_DIR / f"{d1.key}__v2.parquet"
        pj = C.CACHE_DIR / f"{d1.key}__v2_diag.json"
        if not fresh and pt.exists() and pj.exists():
            tabs[date] = pd.read_parquet(pt)
            diags[date] = json.loads(pj.read_text())
            print(f"  {date}  cached")
            continue
        t0 = time.time()
        tab, diag = V2.run(d1)
        tab.to_parquet(pt, index=False)
        pj.write_text(json.dumps(diag, indent=2))
        tabs[date], diags[date] = tab, diag
        print(f"  {date}  estimated in {time.time() - t0:.0f} s  "
              f"({diag['states']:,} states)")
    return tabs, diags


# ------------------------------------------------------------------- plotting
def _profile_figure(ds, tabs, pooled, col, ylabel, title, note, fname,
                    logy=True):
    """Three days over the pooled profile, on the levels the feed observes."""
    fig, ax = pl.new_figure()
    lv = pooled.level.to_numpy()
    ax.plot(lv, pooled[col].to_numpy(), color=POOLED, linewidth=2.2,
            alpha=0.55, label="pooled, 3 days", zorder=2)
    for (date, t), c in zip(sorted(tabs.items()), DAY_COLOURS):
        t = t.sort_values("level")
        ax.plot(t.level, t[col], color=c, linewidth=1.3, label=date, zorder=3)
    ax.set_xscale("log")
    if logy:
        ax.set_yscale("log")
    ax.grid(True, which="both", **pl.GRID_KW)
    ax.legend(frameon=False, fontsize=8)
    pl.finish(ax, title=title, xlabel="level (ticks from the mid)",
              ylabel=ylabel, note=note)
    pl.layout(fig)
    return pl.save(fig, OUT / fname)


def _dispersion_figure(ds, tabs, pooled, cols, fname):
    """Each day divided by the pooled value - the stability test, directly.

    A parameter that is a property of the market sits near 1 on all three days.
    One that is a property of a particular session does not.
    """
    fig, axes = pl.new_figure(nrows=len(cols), width=7.2, height=3.0)
    axes = np.atleast_1d(axes)
    for ax, (col, lbl) in zip(axes, cols):
        base = pooled.set_index("level")[col]
        for (date, t), c in zip(sorted(tabs.items()), DAY_COLOURS):
            t = t.sort_values("level").set_index("level")
            r = (t[col] / base).replace([np.inf, -np.inf], np.nan)
            ax.plot(r.index, r.to_numpy(), color=c, linewidth=1.2, label=date)
        ax.axhline(1.0, **pl.REFERENCE_KW)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_ylim(0.1, 10)
        ax.grid(True, which="both", **pl.GRID_KW)
        ax.set_ylabel(f"{lbl}\nday / pooled")
        ax.legend(frameon=False, fontsize=7.5, ncol=3)
        # One short caption per panel: `layout` reserves row spacing from the
        # tallest one, so a single long note on the first panel stretches the
        # whole figure.
        pl.finish(ax, note=f"{lbl}: each day divided by the pooled estimate.")
    pl.finish(axes[0], title=f"{ds.label} — day-to-day dispersion",
              note=("Each day divided by the pooled estimate. A band hugging 1 "
                    "means the profile is a property of the market, not of one "
                    "session."))
    pl.finish(axes[-1], xlabel="level (ticks from the mid)",
              note="Excursions mark levels where one day carries the pooled number.")
    pl.layout(fig)
    return pl.save(fig, OUT / fname)


# ------------------------------------------------- where the level 6-8 mass is
def bump_anatomy(ds: C.Dataset, lo: int, hi: int) -> tuple[pd.DataFrame, dict]:
    """Hour, size and cent-grid composition of arrivals inside a level band.

    Uses the raw ``add`` rows levelled against the quote tape - the strict
    route already shown to reproduce the estimator's lambda - so this asks about
    the data, not about the reconstruction.
    """
    lo_ns, hi_ns = C.day_bounds_ns(ds.dates)
    q = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__quotes.parquet")
    qt = q["exch_ns"].to_numpy(np.int64)
    bid_t = np.rint(q["bid"].to_numpy() / ds.tick_size).astype(np.int64)
    ask_t = np.rint(q["ask"].to_numpy() / ds.tick_size).astype(np.int64)

    parts = []
    for f in ds.files:
        t = pq.ParquetFile(C.DATA_DIR / f).read(
            columns=["exchange_timestamp", "event_type", "side", "price", "qty"]
        ).to_pandas()
        t = t[t.event_type == "add"]
        e = t["exchange_timestamp"].astype("int64").to_numpy()
        tick = np.rint(t["price"].to_numpy() / ds.tick_size).astype(np.int64)
        w = t["qty"].to_numpy(np.float64)
        m = np.isfinite(w) & (w > 0) & (e >= lo_ns) & (e < hi_ns)
        e, tick, w = e[m], tick[m], w[m]
        j = np.maximum(np.searchsorted(qt, e, side="right") - 1, 0)
        lev = np.maximum(1, (np.abs(2 * tick - bid_t[j] - ask_t[j]) + 1) // 2)
        parts.append(pd.DataFrame({
            "date": f.split("_")[-1][:10], "level": lev, "qty": w,
            "hour": ((e - lo_ns) // 3_600_000_000_000) % 24,
            "cent": tick % 10, "tick": tick}))
    a = pd.concat(parts, ignore_index=True)
    band = a[(a.level >= lo) & (a.level <= hi)]
    rest = a[(a.level < lo) | (a.level > hi)]

    d = {"band_lo": lo, "band_hi": hi,
         "band_rows": int(len(band)), "band_qty": float(band.qty.sum()),
         "all_rows": int(len(a)), "all_qty": float(a.qty.sum())}
    d["band_qty_share"] = d["band_qty"] / d["all_qty"]
    # Is the band one repeated size?
    top = band.groupby("qty").qty.sum().sort_values(ascending=False)
    d["top_size"] = float(top.index[0])
    d["top_size_share_of_band"] = float(top.iloc[0] / band.qty.sum())
    d["top5_size_share_of_band"] = float(top.iloc[:5].sum() / band.qty.sum())
    ref = rest.groupby("qty").qty.sum().sort_values(ascending=False)
    d["top5_size_share_elsewhere"] = float(ref.iloc[:5].sum() / rest.qty.sum())
    # Is it one hour, or one day?
    hr = band.groupby("hour").qty.sum() / band.qty.sum()
    d["busiest_hour"] = int(hr.idxmax())
    d["busiest_hour_share"] = float(hr.max())
    dy = band.groupby("date").qty.sum() / band.qty.sum()
    d["day_shares"] = {k: round(float(v), 4) for k, v in dy.items()}
    # Does it sit on round cents?
    cb = band.groupby("cent").qty.sum() / band.qty.sum()
    cr = rest.groupby("cent").qty.sum() / rest.qty.sum()
    grid = pd.DataFrame({"cent": cb.index, "band_share": cb.to_numpy(),
                         "elsewhere_share": cr.reindex(cb.index).to_numpy()})
    return grid, d


def _grid_figure(ds, grid, d):
    fig, ax = pl.new_figure()
    x = np.arange(len(grid))
    ax.bar(x - 0.2, grid.band_share, width=0.4, color=DAY_COLOURS[0],
           label=f"levels {d['band_lo']}–{d['band_hi']}")
    ax.bar(x + 0.2, grid.elsewhere_share, width=0.4, color=DAY_COLOURS[1],
           label="all other levels")
    ax.axhline(0.1, **pl.REFERENCE_KW)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{c:d}" for c in grid.cent])
    ax.grid(True, axis="y", **pl.GRID_KW)
    ax.legend(frameon=False, fontsize=8)
    pl.finish(ax, title=f"{ds.label} — arrival volume by position on the cent grid",
              xlabel="price mod 10 ticks (0 = a round 10-cent price)",
              ylabel="share of arrival volume",
              note=("If arrivals were indifferent to round prices every bar "
                    "would sit on the dashed 10% line. Clustering on particular "
                    "residues is what turns a preferred *price* grid into a "
                    "bump at a particular *level*, because the mid sits at a "
                    "fairly stable offset from that grid."))
    pl.layout(fig)
    return pl.save(fig, OUT / "kraken_sol_cent_grid.png")


# ----------------------------------------------------------------------- main
def main() -> None:
    pl.apply_style()
    OUT.mkdir(parents=True, exist_ok=True)
    ds = C.BY_KEY[KEY]
    fresh = "--fresh" in sys.argv

    print(f"{ds.label}: per-day estimation")
    tabs, diags = run_days(ds, fresh=fresh)

    pooled = pd.read_csv(C.ROOT / "figures/v2/santafe_levels.csv")
    pooled = pooled[(pooled.exchange == ds.exchange)
                    & (pooled.asset == ds.asset)].sort_values("level")

    # ------------------------------------------------------------- the tables
    rows = []
    for date, t in sorted(tabs.items()):
        t = t.sort_values("level").copy()
        t.insert(0, "date", date)
        rows.append(t)
    by_day = pd.concat(rows, ignore_index=True)
    by_day.to_csv(OUT / "kraken_sol_levels_by_day.csv", index=False)

    sc = pd.DataFrame([{"date": d, **{k: v for k, v in dg.items()
                                      if not isinstance(v, (list, dict))}}
                       for d, dg in sorted(diags.items())])
    sc.to_csv(OUT / "kraken_sol_scalars_by_day.csv", index=False)

    # ------------------------------------------------------------- the plots
    made = []
    made.append(_profile_figure(
        ds, tabs, pooled, "Vbar_l", f"mean resting size, {ds.unit} (log)",
        f"{ds.label} — book shape, each day separately",
        ("Mean total (bid+ask) resting size at each distance from the mid, "
         "estimated on each day on its own with the previous day fed through "
         "as warmup. The pooled three-day profile is underneath in magenta."),
        "kraken_sol_shape_by_day.png"))
    made.append(_profile_figure(
        ds, tabs, pooled, "lambda_l_per_side_per_sec",
        "λ, orders per side per second (log)",
        f"{ds.label} — limit-order arrival rate, each day separately",
        ("Arrival rate in orders of size q₀ per side per second. Each day is "
         "estimated independently; q₀ is re-estimated per day, so the curves "
         "are comparable in the model's own units."),
        "kraken_sol_lambda_by_day.png"))
    made.append(_profile_figure(
        ds, tabs, pooled, "nu_l_per_sec",
        "ν, cancellations per second per resting order (log)",
        f"{ds.label} — cancellation rate, each day separately",
        ("Cancellation rate per resting order. Executions are excluded: on this "
         "feed a delete row with qty > 0 is a cancellation and one with qty = 0 "
         "is a fill, and the split is exact."),
        "kraken_sol_nu_by_day.png"))
    made.append(_dispersion_figure(
        ds, tabs, pooled,
        [("Vbar_l", "V̄"), ("lambda_l_per_side_per_sec", "λ"),
         ("nu_l_per_sec", "ν")],
        "kraken_sol_dispersion.png"))

    # ------------------------------------------------------ the level 6-8 bump
    peak = int(pooled.loc[pooled.level.between(2, 20), "Vbar_l"].idxmax())
    peak = int(pooled.loc[peak, "level"])
    lo, hi = max(1, peak - 1), peak + 1
    grid, d = bump_anatomy(ds, lo, hi)
    grid.to_csv(OUT / "kraken_sol_cent_grid.csv", index=False)
    (OUT / "kraken_sol_bump_anatomy.json").write_text(json.dumps(d, indent=2))
    made.append(_grid_figure(ds, grid, d))

    print(f"\nbump band = levels {lo}-{hi} (pooled peak at {peak})")
    print(f"  share of all arrival volume     {d['band_qty_share']:.1%}")
    print(f"  single most common size         {d['top_size']:g} {ds.unit} "
          f"({d['top_size_share_of_band']:.1%} of band volume)")
    print(f"  top 5 sizes, in band            {d['top5_size_share_of_band']:.1%}")
    print(f"  top 5 sizes, elsewhere          {d['top5_size_share_elsewhere']:.1%}")
    print(f"  busiest hour                    {d['busiest_hour']:02d}:00 UTC "
          f"({d['busiest_hour_share']:.1%} of band volume)")
    print(f"  split across days               {d['day_shares']}")
    print(f"  arrival volume on round 10c     "
          f"{float(grid.loc[grid.cent == 0, 'band_share'].iloc[0]):.1%} in band "
          f"vs {float(grid.loc[grid.cent == 0, 'elsewhere_share'].iloc[0]):.1%} "
          f"elsewhere")

    # --------------------------------------------------- stability, in numbers
    print("\nday-to-day stability of the level profile (ratio to pooled):")
    for col, lbl in [("Vbar_l", "Vbar"), ("lambda_l_per_side_per_sec", "lam"),
                     ("nu_l_per_sec", "nu")]:
        base = pooled.set_index("level")[col]
        r = []
        for date, t in sorted(tabs.items()):
            s = t.sort_values("level").set_index("level")[col] / base
            r.append(s.replace([np.inf, -np.inf], np.nan).dropna())
        r = pd.concat(r)
        print(f"  {lbl:4s}  median {r.median():.2f}   "
              f"p10 {r.quantile(.1):.2f}   p90 {r.quantile(.9):.2f}   "
              f"max |log2| {np.abs(np.log2(r[r > 0])).max():.2f}")

    print("\nper-day scalars:")
    cols = ["date", "states", "q0", "mu_per_side_per_sec", "mean_spread_ticks",
            "trade_rate_per_sec", "mean_trade_size", "traded_qty_matched_share"]
    print(sc[[c for c in cols if c in sc.columns]].to_string(index=False))
    print("\nfigures:")
    for p in made:
        print(f"  {p}")


if __name__ == "__main__":
    main()
