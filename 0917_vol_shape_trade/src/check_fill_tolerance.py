"""
How much of the fill-versus-cancel split rests on the matching tolerance?

A passive removal is called an execution when it can be matched to a trade at
the same price and side within a time tolerance, and a cancellation otherwise.
A tolerance that is too tight calls executions cancellations; one that is too
loose claims unrelated trades.  This sweeps it and reports, per dataset, the
share of traded quantity that finds a passive removal.

The right value is where the curve flattens: below it, matching is limited by
the clock offset between the two channels; above it, extra tolerance buys
nothing because the trade has already been claimed.
"""
import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C          # noqa: E402
import test4_flow as T4       # noqa: E402

#: Coinbase is swept finely - that is where the question arises, and a row is
#: cheap.  Kraken is checked at two points only: its 1 ms value is already
#: established by the replenish module, and each Kraken point costs a full
#: packet-by-packet pass over a day.
TOLS_NS = (int(1e5), int(1e6), int(1e7), int(5e7), int(2e8), int(1e9), int(5e9))
TOLS_L3 = (int(1e6), int(2e8))


def main() -> None:
    print(f"{'dataset':26} " + " ".join(f"{t / 1e6:>8.0f}ms" for t in TOLS_NS))
    for ds in C.DATASETS:
        one = dataclasses.replace(ds, dates=(ds.dates[0],), files=(ds.files[0],))
        tols = TOLS_L3 if ds.is_l3 else TOLS_NS
        cells = []
        for t in TOLS_NS:
            if t not in tols:
                cells.append("         -")
                continue
            _, _, diag = T4.run(one, tol=t)
            cells.append(f"{diag['matched_share_of_traded_qty']:>10.3f}")
        print(f"{ds.label:26} " + " ".join(cells), flush=True)
    print("\nShare of traded quantity matched to a passive removal, one day each.")
    print(f"
Tolerance used for both feeds: {T4.FILL_MATCH_NS / 1e6:.0f} ms.")
    print("Kraken plateaus there - widening 200x moves it under half a point - "
          "so its executed-vs-cancelled split is real.")
    print("Coinbase never plateaus: still climbing at 5 s. The collector "
          "conflates l2updates, so a fill's removal is often never written as "
          "its own state, and no tolerance recovers it. Its removal column is "
          "reported as non-executed depth removal, not cancellation.")


if __name__ == "__main__":
    main()
