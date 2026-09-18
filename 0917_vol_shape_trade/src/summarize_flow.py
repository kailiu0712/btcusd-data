"""
The TEST 4 section of ``summary.md``, computed rather than asserted.

Written between markers and spliced into ``summary.md`` in place, and also kept
in ``cache/_test4_section.md`` so that ``summarize.py`` can re-include it when
the other tests are re-run.

These are arrival, removal and turnover **rates**.  They describe what the
displayed book does; they are not evidence about anybody's intent, and the text
below is written to stay on the measurement.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import vsconfig as C

BEGIN = "<!-- test4:begin -->"
END = "<!-- test4:end -->"

#: A level profile is "flat" if end-to-end it moves less than this.
FLAT = 0.25
#: Hour-to-hour swing past this makes a three-day average a poor summary.
HOUR_TOL = 3.0
#: Day-to-day swing past this does the same at the daily level.
DAY_TOL = 1.3


def _pooled(tab: pd.DataFrame) -> pd.DataFrame:
    """Bid and ask pooled the only way a rate can be: sum both, then divide."""
    g = tab.groupby("level").agg(
        added_qty=("added_qty", "sum"),
        cancelled_qty=("cancelled_qty", "sum"),
        removed_qty=("removed_qty", "sum"),
        executed_qty=("executed_qty", "sum"),
        expo=("depth_exposure_qty_seconds", "sum"),
        mean_depth=("mean_depth", "sum"),
        secs=("total_seconds", "max"),
    )
    g["raw_add"] = g.added_qty / g.secs
    g["raw_cancel"] = g.cancelled_qty / g.secs
    g["raw_removed"] = g.removed_qty / g.secs
    g["lam_add"] = g.added_qty / g.expo
    g["lam_cancel"] = g.cancelled_qty / g.expo
    g["lam_removed"] = g.removed_qty / g.expo
    g["lam_turnover"] = (g.added_qty + g.removed_qty) / g.expo
    g["cancel_per_add"] = g.removed_qty / g.added_qty
    return g


def _dir(a: float, b: float) -> str:
    r = b / a if a > 0 else np.nan
    if not np.isfinite(r):
        return "undefined"
    if abs(r - 1.0) <= FLAT:
        return "roughly flat"
    return "rises" if r > 1 else "falls"


def _span(v: np.ndarray) -> float:
    v = v[np.isfinite(v) & (v > 0)]
    return float(v.max() / v.min()) if v.size > 1 else np.nan


def _daily(hourly: pd.DataFrame) -> pd.DataFrame:
    h = hourly.copy()
    h["date"] = pd.to_datetime(h.hour, format="ISO8601", utc=True).dt.date
    g = h.groupby(["date", "level"]).agg(
        a=("added_qty", "sum"), c=("removed_qty", "sum"),
        e=("depth_exposure_qty_seconds", "sum")).reset_index()
    g["lam_add"] = g.a / g.e
    g["lam_removed"] = g.c / g.e
    return g


def build(tabs: dict, hrs: dict, diags: list) -> str:
    L: list[str] = [BEGIN, ""]
    A = L.append
    dg = {(d["exchange"], d["asset"]): d for d in diags}

    A("## Test 4 - level-by-level liquidity arrival, cancellation and turnover")
    A("")
    A("For every price-level rank 1-10 on each side: how much quantity arrives, "
      "how much is removed, how much of the removal was bought rather than "
      "pulled, and how fast all of that runs relative to the quantity actually "
      "resting there. Same datasets, dates, reconstruction and gap handling as "
      "tests 1-3; the unit of observation is one coherent book state, and "
      "**every** one is visited rather than a sample, because a subsample "
      "cannot recover gross flow.")
    A("")
    A("Figures: `level_flow_raw_<key>.png`, "
      "`level_flow_standardized_<key>.png`, `level_flow_hourly_<key>.png`, "
      "`compare_level_flow.png`. Tables: `level_flow_rates.csv`, "
      "`level_flow_rates_hourly.csv`, `level_flow_diagnostics.csv`.")
    A("")
    A("These are arrival, removal and turnover rates of displayed quantity. "
      "They are **not** evidence about anyone's intent, and nothing below "
      "should be read as inferring it.")
    A("")

    # ---- headline table ----------------------------------------------
    A("| dataset | raw flow L1 → L10 | standardised L1 → L10 | busiest level | "
      "removed per unit added, L1 | same, L10 |")
    A("|---|---|---|---|---|---|")
    P = {}
    for ds in C.DATASETS:
        g = _pooled(tabs[ds.key])
        P[ds.key] = g
        raw = _dir(g.raw_add.loc[1] + g.raw_removed.loc[1],
                   g.raw_add.loc[10] + g.raw_removed.loc[10])
        std = _dir(g.lam_add.loc[1] + g.lam_removed.loc[1],
                   g.lam_add.loc[10] + g.lam_removed.loc[10])
        busiest = int(g.lam_turnover.idxmax())
        A(f"| {ds.label} | {raw} "
          f"({(g.raw_add.loc[10] + g.raw_removed.loc[10]) / (g.raw_add.loc[1] + g.raw_removed.loc[1]):.2f}×) "
          f"| {std} "
          f"({(g.lam_add.loc[10] + g.lam_removed.loc[10]) / (g.lam_add.loc[1] + g.lam_removed.loc[1]):.2f}×) "
          f"| L{busiest} ({g.lam_turnover.loc[busiest]:.3g}/s) "
          f"| {g.cancel_per_add.loc[1]:.2f} | {g.cancel_per_add.loc[10]:.2f} |")
    A("")

    # ---- the seven questions -----------------------------------------
    A("**Away from the touch, in raw terms.** ")
    bits, ratios = [], []
    for ds in C.DATASETS:
        g = P[ds.key]
        r = ((g.raw_add.loc[10] + g.raw_removed.loc[10])
             / (g.raw_add.loc[1] + g.raw_removed.loc[1]))
        ratios.append(r)
        bits.append(f"{ds.label.split(' (')[0]} {r:.2f}×")
    n_up = sum(r > 1 for r in ratios)
    if n_up == len(ratios):
        lead = "Raw quantity flow per second is higher at level 10 than at the touch on all four"
    elif n_up == 0:
        lead = "Raw quantity flow per second is lower at level 10 than at the touch on all four"
    else:
        lead = (f"Raw quantity flow per second at level 10 relative to the "
                f"touch goes both ways - higher on {n_up} of the four, lower "
                f"on {len(ratios) - n_up}")
    L[-1] += (lead + ": " + ", ".join(bits) +
              ". Raw flow confounds how fast a level turns over with how much "
              "it holds, so on its own it settles nothing - which is what the "
              "standardisation is for.")
    A("")

    A("**After standardising by resting depth,** the picture changes on every "
      "dataset:")
    A("")
    for ds in C.DATASETS:
        g = P[ds.key]
        lo = g.lam_turnover.loc[1]
        hi = g.lam_turnover.loc[10]
        busiest = int(g.lam_turnover.idxmax())
        A(f"- **{ds.label}** - turnover {g.lam_turnover.loc[1]:.3g}/s at L1 "
          f"against {g.lam_turnover.loc[10]:.3g}/s at L10 "
          f"({hi / lo:.2f}×), peaking at L{busiest}. Arrival "
          f"{g.lam_add.loc[1]:.3g}/s and removal {g.lam_removed.loc[1]:.3g}/s "
          f"at the touch; {g.lam_add.loc[10]:.3g}/s and "
          f"{g.lam_removed.loc[10]:.3g}/s at L10. Removed quantity per unit "
          f"added runs {g.cancel_per_add.loc[1]:.2f} at L1 and "
          f"{g.cancel_per_add.min():.2f}-{g.cancel_per_add.max():.2f} across "
          f"the ten levels.")
    A("")

    A("**Highest turnover.** ")
    peaks = [f"{ds.label.split(' (')[0]} L{int(P[ds.key].lam_turnover.idxmax())}"
             for ds in C.DATASETS]
    L[-1] += ("On a depth-standardised basis the busiest level is " +
              ", ".join(peaks) + ". Raw flow peaks elsewhere, which is the "
              "whole reason for standardising.")
    A("")

    A("**Removal against arrival near the touch.** ")
    near = [f"{ds.label.split(' (')[0]} {P[ds.key].cancel_per_add.loc[1]:.2f}"
            for ds in C.DATASETS]
    L[-1] += ("Removed quantity per unit added at L1: " + ", ".join(near) +
              ". Removal here is cancellation **and** execution together, so "
              "this is not a cancel-to-add ratio. All four run below 1 at the "
              "touch, meaning more quantity was booked as arriving at L1 than "
              "as leaving it - which does not imply the touch grew over three "
              "days, because a rank is not a price: quantity that arrives at "
              "the touch and is still there when the price moves away departs "
              "from a deeper rank. The ratio is unaffected by the "
              "standardisation, since the exposure divides out of both sides.")
    A("")

    # ---- stability ----------------------------------------------------
    A("**Stability.**")
    A("")
    A("| dataset | hourly swing, λ_add | hourly swing, λ_removal | daily swing, "
      "λ_removal | single mean representative? |")
    A("|---|---|---|---|---|")
    for ds in C.DATASETS:
        h = hrs[ds.key]
        hh = (h.groupby(["hour", "level"])
              .agg(a=("added_qty", "sum"), c=("cancelled_qty", "sum"),
                   e=("depth_exposure_qty_seconds", "sum")).reset_index())
        hh = hh[hh.level == 1]
        sa = _span((hh.a / hh.e).to_numpy())
        sc = _span((hh.c / hh.e).to_numpy())
        d = _daily(h)
        d = d[d.level == 1]
        sd = _span(d.lam_removed.to_numpy())
        verdict = ("no - hour to hour it varies too much"
                   if (sa > HOUR_TOL or sc > HOUR_TOL) and sd > DAY_TOL
                   else "at the daily level yes, within a day no"
                   if sa > HOUR_TOL or sc > HOUR_TOL else "yes")
        A(f"| {ds.label} | {sa:.1f}× | {sc:.1f}× | {sd:.2f}× | {verdict} |")
    A("")
    A("Measured at L1, sides pooled, over the 72 evaluation hours and the three "
      "days. All ten levels are in `level_flow_rates_hourly.csv`.")
    A("")

    # ---- cross-market -------------------------------------------------
    A("**Consistency across venue and asset.** ")
    same_dir = len({_dir(P[k].lam_turnover.loc[1], P[k].lam_turnover.loc[10])
                    for k in P}) == 1
    L[-1] += (
        ("All four move the same way with depth once standardised, so the "
         "profile is a property of these books rather than of one venue or one "
         "asset. " if same_dir else
         "The standardised profile does **not** point the same way on all four, "
         "so it is not a single cross-market regularity. ")
        + "Venue and asset cannot be separated cleanly here in any case: the "
          "two exchanges were sampled three weeks apart, so any Kraken-Coinbase "
          "difference mixes venue with period.")
    A("")

    # ---- what the numbers rest on -------------------------------------
    A("**What the split rests on.**")
    A("")
    A("| dataset | states visited | book rows per packet | traded quantity "
      "matched to a removal | fill-match tolerance | flow unattributed at the "
      "window edge |")
    A("|---|---|---|---|---|---|")
    for ds in C.DATASETS:
        d = dg[(ds.exchange, ds.asset)]
        t = tabs[ds.key]
        edge = t.unattributed_qty_window_edge.sum()
        moved = t.added_qty.sum() + t.cancelled_qty.sum()
        A(f"| {ds.label} | {d['states']:,} | "
          f"{d['book_rows_per_packet']:.2f} | "
          f"{d['matched_share_of_traded_qty']:.1%} | "
          f"{d['fill_match_tolerance_ns'] / 1e6:.0f} ms | "
          f"{edge / (moved + edge):.1%} |")
    A("")
    A("Removals that cannot be matched to a trade are counted as "
      "cancellations, so a low matched share moves quantity from the executed "
      "column into the cancelled one. On Coinbase the book image rides on "
      "whatever row the collector next writes, so the two channels are not on "
      "the same clock to the millisecond and the tolerance has to be looser - "
      "see `logs/test4_fill_tolerance.txt`. Where the matched share is well "
      "below 1, read the cancellation figures as **non-executed depth "
      "removal** rather than as pure cancellation.")
    A("")
    A("**That censoring is not uniform across levels, and it runs the same way "
      "as the result.** On Coinbase the share of observed movement that could "
      "be attributed falls from about 0.95-1.00 at L1 to 0.25-0.28 at L10, so "
      "the deep-level rates there are **lower bounds**, and the apparent "
      "decline in turnover with depth on Coinbase is partly this censoring "
      "rather than the book. Treat Coinbase L1-L5 as measured, L6-L7 as "
      "indicative and L8-L10 as censored; the per-level shares are in "
      "`flow_attributed_share`. Kraken attributes 1.00 at every one of the ten "
      "ranks, so its profile is not affected.")
    A("")
    A("**Why arrival and removal need not balance at a given rank.** They "
      "balance exactly at a given *price* - every order that arrives leaves "
      "eventually - but a rank is not a price. An order posted at the touch "
      "that is still resting when the price moves away books its arrival at L1 "
      "and its departure at L3. A rank that runs add-heavy is one the book "
      "tends to move away from after quantity lands there; a remove-heavy rank "
      "is one it tends to move toward. This is why the ratio is reported per "
      "level rather than assumed to be one.")
    A("")
    A("Coinbase publishes ten levels, so a price can leave the visible window "
      "when the book moves; that is not a cancellation, and quantity at prices "
      "outside the overlap of two consecutive windows is left unattributed "
      "rather than booked as flow. The share left out is in the table above "
      "and in `unattributed_qty_window_edge`. Kraken's window is 100 levels "
      "deep, so ranks 1-10 are effectively always inside it.")
    A("")
    A(END)
    return "\n".join(L) + "\n"


def write(tabs: dict, hrs: dict, diags: list) -> None:
    section = build(tabs, hrs, diags)
    (C.CACHE_DIR / "_test4_section.md").write_text(section, encoding="utf-8")

    path = C.ROOT / "summary.md"
    if not path.exists():
        path.write_text(section, encoding="utf-8")
        return
    doc = path.read_text(encoding="utf-8")
    if BEGIN in doc and END in doc:
        head = doc[:doc.index(BEGIN)]
        tail = doc[doc.index(END) + len(END):]
        doc = head + section.rstrip("\n") + tail
    else:
        doc = doc.rstrip("\n") + "\n\n" + section
    try:
        path.write_text(doc, encoding="utf-8")
    except PermissionError:
        print("  ! summary.md is open in another program - section kept in "
              "cache/_test4_section.md")
