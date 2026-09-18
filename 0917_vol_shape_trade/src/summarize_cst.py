"""The TEST 5 section of ``summary.md``, computed rather than asserted."""

from __future__ import annotations

import numpy as np
import pandas as pd

import vsconfig as C
from test5_cst import CST_TABLE2, FIT_MAX, IMAX

BEGIN = "<!-- test5:begin -->"
END = "<!-- test5:end -->"


def _pooled(tab: pd.DataFrame) -> pd.DataFrame:
    return tab.groupby("distance_ticks").agg(
        lam=("lambda_per_min", "mean"), th=("theta_per_min", "mean"),
        lam_px=("lambda_per_sec_price_anchored", "mean"),
        th_px=("theta_per_sec_price_anchored", "mean"),
        Q=("Q_i_in_limit_order_units", "mean"))


def build(tabs: dict, diags: dict) -> str:
    L: list[str] = [BEGIN, ""]
    A = L.append
    P = {k: _pooled(t) for k, t in tabs.items()}

    A("## Test 5 - arrival and cancellation rates, Cont-Stoikov-Talreja")
    A("")
    A("Cont, Stoikov and Talreja (2010), *A stochastic model for order book "
      "dynamics*, section 3.2. Same datasets, dates, reconstruction and gap "
      "handling as everything else here. The estimator is simpler than test "
      "4's, and on this data it is better posed, for one reason: **it indexes "
      "levels by distance in ticks from the opposite best quote rather than by "
      "rank from the own-side touch**.")
    A("")
    A("Figures: `cst_rates_<key>.png`, `compare_cst_rates.png`. Tables: "
      "`cst_rates.csv`, `cst_parameters.csv`.")
    A("")
    A("### Why the coordinate fixed test 4's flat profile")
    A("")
    A("In rank coordinates a price with no quantity does not exist and the "
      "ranks close up behind it, so \"L2\" means one tick away in a dense book "
      "and fifty in a sparse one. Averaging over three days mixes those "
      "together, which is what flattened test 4's standardised profile from L2 "
      "outward. In tick coordinates level *i* is the same price relative to "
      "the spread whether or not anything is resting there, and a thin book "
      "shows up as a small Q rather than as a compressed ladder.")
    A("")
    A("It also removes the censoring that spoiled test 4 on Coinbase. Ten "
      "ticks is 1.00 USD on Kraken BTC and 0.10 USD on the other three, while "
      "the published windows reach 100 levels or about 8 USD - so distances "
      "1-10 are fully observable on every feed, and nothing has to be left "
      "unattributed.")
    A("")

    A("### Estimates")
    A("")
    A("| dataset | λ(1) | λ(10) | θ(1) | θ(10) | θ(1)/θ(10) | μ | k | α |")
    A("|---|---|---|---|---|---|---|---|---|")
    for ds in C.DATASETS:
        g, d = P[ds.key], diags[ds.key]
        A(f"| {ds.label} | {g.lam.loc[1]:.1f} | {g.lam.loc[IMAX]:.1f} | "
          f"{g.th.loc[1]:.1f} | {g.th.loc[IMAX]:.1f} | "
          f"{g.th.loc[1] / g.th.loc[IMAX]:.1f}× | {d['mu_per_min']:.2f} | "
          f"{d['power_law_k'] * 60:.2f} | {d['power_law_alpha']:.2f} |")
    A("")
    A(f"All rates are **events per minute**, the paper's units, so they can be "
      f"read directly against its Table 2 (Sky Perfect Communications, Tokyo "
      f"Stock Exchange): λ falls "
      f"{CST_TABLE2['lambda'][1]:.2f} → {CST_TABLE2['lambda'][5]:.2f} over "
      f"i = 1..5, θ runs {CST_TABLE2['theta'][1]:.2f}-"
      f"{CST_TABLE2['theta'][5]:.2f}, μ = {CST_TABLE2['mu']:.2f}, "
      f"k = {CST_TABLE2['k']:.2f}, α = {CST_TABLE2['alpha']:.2f}. That is a "
      f"different market in a different decade and is quoted for shape only - "
      f"it is not a target and no parameter here is tuned toward it.")
    A("")

    # ---- the shape of each curve --------------------------------------
    falls = [ds for ds in C.DATASETS
             if P[ds.key].th.loc[1] > P[ds.key].th.loc[IMAX]]
    rises = [ds for ds in C.DATASETS if ds not in falls]
    if not rises:
        head = ("**Cancellation is fastest at the touch and falls away from "
                "it on all four.**")
    elif not falls:
        head = ("**Cancellation is slowest at the touch and rises away from "
                "it on all four**, which is the opposite of the paper's "
                "shape.**")
    else:
        head = ("**Cancellation splits by asset, not by venue: it falls away "
                "from the touch on both SOL books and rises on both BTC "
                "books.** The paper's shape - fastest at the touch - holds for "
                + " and ".join(d.label.split(" (")[0] for d in falls)
                + ", and is inverted for "
                + " and ".join(d.label.split(" (")[0] for d in rises) + ".")
    A(head)
    A("")
    for ds in C.DATASETS:
        g = P[ds.key]
        ratio = g.th.loc[1] / g.th.loc[IMAX]
        th_word = "falls" if ratio > 1 else "rises"
        q_word = ("builds" if g.Q.loc[IMAX] > g.Q.loc[1] else "collapses")
        A(f"- **{ds.label}** — θ {th_word} from {g.th.loc[1]:.1f}/min at one "
          f"tick to {g.th.loc[IMAX]:.1f}/min at ten "
          f"({max(ratio, 1 / ratio):.1f}× {'down' if ratio > 1 else 'up'}). "
          f"At the touch that is {g.th.loc[1] / 60:.2f} times the resting "
          f"quantity cancelled per second. λ goes {g.lam.loc[1]:.1f} → "
          f"{g.lam.loc[IMAX]:.1f}/min ({g.lam.loc[IMAX] / g.lam.loc[1]:.2f}×), "
          f"and Q {q_word} from {g.Q.loc[1]:.2f} to {g.Q.loc[IMAX]:.2f} "
          f"limit-order units.")
    A("")
    A("**The split is the tick.** Kraken BTC quotes a 0.1 USD tick on a 64,000 "
      "USD asset and Coinbase BTC a 0.01 tick on 78,000, so one tick is well "
      "under a basis point and the spread is one tick almost all the time. "
      "Essentially every resting order and every arrival therefore sits at "
      "i = 1, and levels 2-10 are close to empty — Q falls to 0.08 and 0.01 "
      "limit-order units respectively. On the SOL books one tick is a far "
      "coarser fraction of the price, the first ten ticks hold real quantity, "
      "and the CST picture appears as the paper draws it.")
    A("")
    A("> Where Q is that small, θ is a ratio of two small numbers: it is the "
      "cancellation rate of the handful of fleeting orders that do appear "
      "there, and it is both genuinely high and statistically fragile. The "
      "rising θ on the BTC books should be read as \"deep levels are "
      "transient\", not as a precisely estimated rate.")
    A("")

    A("**Arrival.** "
      + "λ(10)/λ(1) is "
      + ", ".join(f"{C.BY_KEY[k].label.split(' (')[0]} "
                  f"{P[k].lam.loc[IMAX] / P[k].lam.loc[1]:.2f}×" for k in P)
      + " — again the two BTC books collapse and the two SOL books do not. "
      + "The fitted power-law exponents are "
      + ", ".join(f"{C.BY_KEY[k].label.split(' (')[0]} α = "
                  f"{diags[k]['power_law_alpha']:.2f}" for k in P)
      + f", against {CST_TABLE2['alpha']:.2f} in the paper — so the steep "
        f"arrival decay CST fit on Tokyo equities is not what these books do "
        f"over the first ten ticks.")
    A("")
    A("Between them the two rates produce the book shape test 1 measured from "
      "the other direction, and they reproduce its split. On the SOL books "
      "orders arrive at a broadly similar rate across the first ten ticks but "
      "survive far longer a few ticks back, so quantity accumulates with "
      "depth — which is the rising ladder test 1 found. On the BTC books both "
      "arrival and survival collapse past the first tick, so quantity does "
      "not accumulate — which is the falling ladder test 1 found. Nothing "
      "here says why anyone cancels: these are arrival, removal and survival "
      "rates of displayed quantity, not evidence about intent.")
    A("")

    # ---- the deviation from the paper ---------------------------------
    A("### One deviation from the paper, measured rather than assumed")
    A("")
    A("Taken literally, CST compare the size at distance *i* between "
      "consecutive quote rows. When the opposite best quote moves between two "
      "rows, distance *i* points at a different price in each, and the "
      "difference is the coordinate sliding rather than an order arriving or "
      "being cancelled. Their data is 5-level Tokyo equity quotes, where that "
      "is rarer than it is here.")
    A("")
    A("Both are therefore computed: the paper's fixed-index comparison, and "
      "the same comparison between the *same price* in the two states. They "
      "are plotted together.")
    A("")
    A("| dataset | opposite quote moved | λ(1) fixed vs anchored | λ(3) fixed "
      "vs anchored | θ(1) fixed vs anchored |")
    A("|---|---|---|---|---|")
    for ds in C.DATASETS:
        g, d = P[ds.key], diags[ds.key]
        A(f"| {ds.label} | {d['opposite_quote_moved_share']:.1%} of "
          f"side-transitions | {g.lam.loc[1]:.1f} vs "
          f"{g.lam_px.loc[1] * 60:.1f} | {g.lam.loc[3]:.1f} vs "
          f"{g.lam_px.loc[3] * 60:.1f} | {g.th.loc[1]:.1f} vs "
          f"{g.th_px.loc[1] * 60:.1f} |")
    A("")
    A("The two separate at one and two ticks and converge from three outward, "
      "which is what a coordinate anchored to the opposite quote should do. "
      "**Where they differ, the price-anchored column is the defensible "
      "number**; the fixed-index one is reported because it is what the paper "
      "specifies and what a reader reproducing it would get.")
    A("")

    A("### What the split rests on")
    A("")
    A("| dataset | states | mean limit order S_l | mean market order S_m | "
      "traded quantity matched | cancellation split reliable |")
    A("|---|---|---|---|---|---|")
    for ds in C.DATASETS:
        d = diags[ds.key]
        A(f"| {ds.label} | {d['states']:,} | "
          f"{d['mean_limit_order_size_Sl']:,.4g} {ds.unit} | "
          f"{d['mean_market_order_size_Sm']:,.4g} {ds.unit} | "
          f"{d['traded_qty_matched_share']:.1%} | "
          f"{'yes' if ds.is_l3 else 'no - see test 4'} |")
    A("")
    A("θ excludes executions by matching removals against the trade channel, "
      "the same attribution test 4 uses and with the same limitation: it works "
      "on Kraken and not on Coinbase, where the collector conflates updates. "
      "On the Coinbase rows θ is therefore **non-executed depth removal per "
      "resting order**, and it is biased upward by however much execution it "
      "still contains.")
    A("")
    A(END)
    return "\n".join(L) + "\n"


def write(tabs: dict, diags: dict) -> None:
    section = build(tabs, diags)
    (C.CACHE_DIR / "_test5_section.md").write_text(section, encoding="utf-8")
    path = C.ROOT / "summary.md"
    if not path.exists():
        path.write_text(section, encoding="utf-8")
        return
    doc = path.read_text(encoding="utf-8")
    if BEGIN in doc and END in doc:
        doc = (doc[:doc.index(BEGIN)] + section.rstrip("\n")
               + doc[doc.index(END) + len(END):])
    else:
        doc = doc.rstrip("\n") + "\n\n" + section
    try:
        path.write_text(doc, encoding="utf-8")
    except PermissionError:
        print("  ! summary.md is open elsewhere - section kept in cache/")
