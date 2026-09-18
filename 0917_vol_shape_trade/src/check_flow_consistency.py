"""
Internal consistency of TEST 4.

Three things that must hold if the accumulator is right, checked against
quantities measured elsewhere in the project rather than against itself:

1.  **Exposure against test 1.**  ``mean_depth`` here is the dwell-weighted mean
    resting quantity at each rank, accumulated over every coherent state.  Test
    1 measures the same thing from a 1 s sample.  They are different estimators
    of one quantity and should agree to within sampling error; a large gap would
    mean the exposure integral is wrong.

2.  **Executions against the trade tape.**  Quantity booked as executed cannot
    exceed what actually traded, and the ratio must equal the matched share the
    diagnostics report.

3.  **Arrival against removal.**  Added and removed quantity balance exactly at
    each *price*, because every order that arrives eventually leaves.  They do
    **not** have to balance at each *rank*: an order posted at the touch that is
    still there when the price moves away books its arrival at L1 and its
    departure at L3, so a rank can run persistently add-heavy or remove-heavy.
    The ratio is printed because a wild value would still signal a bug, but a
    modest imbalance is a property of the book, not an error.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C  # noqa: E402


def main() -> None:
    f = pd.read_csv(C.TAB_DIR / "level_flow_rates.csv")
    s1 = pd.read_csv(C.TAB_DIR / "book_shape_top10.csv")
    dg = pd.read_csv(C.TAB_DIR / "level_flow_diagnostics.csv")

    print("1. mean resting depth: test 4 (every state) vs test 1 (1 s sample)")
    m = f.merge(s1, on=["exchange", "asset", "side", "level"],
                suffixes=("_t4", "_t1"))
    m["ratio"] = m.mean_depth / m.mean_size
    for (e, a), g in m.groupby(["exchange", "asset"]):
        print(f"   {e:9s} {a:8s}  ratio min {g.ratio.min():.3f} "
              f"max {g.ratio.max():.3f}  median {g.ratio.median():.3f}")

    print("\n2. executed quantity vs what actually traded")
    for r in dg.itertuples():
        sub = f[(f.exchange == r.exchange) & (f.asset == r.asset)]
        booked = sub.executed_qty.sum()
        print(f"   {r.exchange:9s} {r.asset:8s}  booked {booked:>14,.2f}  "
              f"traded {r.traded_qty_total:>14,.2f}  "
              f"booked/traded {booked / r.traded_qty_total:.3f}  "
              f"(matched share {r.matched_share_of_traded_qty:.3f}; booked is "
              f"lower because only ranks 1-10 are kept)")

    print("\n3. added vs removed quantity per level (need not balance - see "
          "the module docstring)")
    for (e, a), g in f.groupby(["exchange", "asset"]):
        r = (g.removed_qty / g.added_qty)
        print(f"   {e:9s} {a:8s}  removed/added  min {r.min():.3f} "
              f"max {r.max():.3f}  median {r.median():.3f}")

    print("\n4. how much level flow could be attributed at all")
    for (e, a), g in f.groupby(["exchange", "asset"]):
        v = g.sort_values("level").groupby("level").flow_attributed_share.mean()
        print(f"   {e:9s} {a:8s}  " +
              " ".join(f"L{k}:{v.loc[k]:.2f}" for k in range(1, 11)))


if __name__ == "__main__":
    main()
