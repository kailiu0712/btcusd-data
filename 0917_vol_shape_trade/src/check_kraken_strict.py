"""
Does the Kraken estimate follow the note's procedure, or only approximate it?

The note wants three per-event streams.  ``v2_santafe`` takes ``q0`` and ``mu``
from the raw event rows, which is exact, but takes ``lambda_l`` and ``nu_l`` from
the **difference between consecutive packet-close states**, which is not the same
thing: two events at one price inside a single packet net out before they are
counted.

For ``lambda`` the strict version is computable, so this measures the gap rather
than arguing about it:

* take every raw ``add`` row - the note's ``{t, s, p, q}`` limit-order stream,
  with each order's own size;
* as-of join it to the reconstruction's quote tape to get ``(b, a)`` prevailing
  at that instant - the note's "orderbook snapshot of the limit order arrival
  event";
* convert price to level exactly as the note does;
* ``lambda_l = sum q 1(d = l) / (T q0)``.

Then compare, level by level, against what the packet-difference produced.

``nu`` cannot be done this way: a ``delete`` row carries no quantity, so the
cancelled size is only knowable from the book state, which is what the
difference already uses.  The gap measured for ``lambda`` is the best available
guide to it, since both are netted by the same mechanism.

One approximation remains on the strict side too: a ``modify`` that raises an
order's quantity is a limit-order arrival of the increment, and the increment is
not in the row.  Modifies are a fraction of a percent of book rows here, and the
count is reported.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C  # noqa: E402


def strict_lambda(ds: C.Dataset) -> tuple[pd.DataFrame, dict]:
    lo_ns, hi_ns = C.day_bounds_ns(ds.dates)
    q = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__quotes.parquet")
    qt = q["exch_ns"].to_numpy(np.int64)
    bid_t = np.rint(q["bid"].to_numpy() / ds.tick_size).astype(np.int64)
    ask_t = np.rint(q["ask"].to_numpy() / ds.tick_size).astype(np.int64)

    L = ds.santafe_L
    vol = np.zeros(L)
    n_add = 0
    add_qty_total = 0.0
    n_modify = 0
    outside = 0.0

    for f in ds.files:
        t = pq.ParquetFile(C.DATA_DIR / f).read(
            columns=["exchange_timestamp", "event_type", "side", "price", "qty"]
        ).to_pandas()
        n_modify += int((t.event_type == "modify").sum())
        t = t[t.event_type == "add"]
        e = t["exchange_timestamp"].astype("int64").to_numpy()
        p = np.rint(t["price"].to_numpy() / ds.tick_size).astype(np.int64)
        w = t["qty"].to_numpy(np.float64)
        m = np.isfinite(w) & (w > 0) & (e >= lo_ns) & (e < hi_ns)
        e, p, w = e[m], p[m], w[m]
        n_add += e.size
        add_qty_total += float(w.sum())

        # The book state in force when the order arrived.
        j = np.searchsorted(qt, e, side="right") - 1
        ok = j >= 0
        j = np.maximum(j, 0)
        b, a = bid_t[j], ask_t[j]
        d = np.maximum(1, (np.abs(2 * p - b - a) + 1) // 2)
        inside = ok & (d <= L)
        outside += float(w[~inside].sum())
        np.add.at(vol, d[inside] - 1, w[inside])

    diag = {"n_add_rows": n_add, "add_qty_total": add_qty_total,
            "add_qty_within_L": float(vol.sum()),
            "add_qty_outside_L": outside, "n_modify_rows": n_modify}
    return pd.DataFrame({"level": np.arange(1, L + 1), "strict_volume": vol}), diag


def main() -> None:
    rows = []
    for ds in C.DATASETS:
        if not ds.is_l3:
            continue
        strict, diag = strict_lambda(ds)
        d = pd.read_csv(C.ROOT / "figures/v2/santafe_scalars.csv")
        d = d[(d.exchange == ds.exchange) & (d.asset == ds.asset)].iloc[0]
        t = pd.read_csv(C.ROOT / "figures/v2/santafe_levels.csv")
        t = t[(t.exchange == ds.exchange) & (t.asset == ds.asset)].sort_values("level")
        m = t.merge(strict, on="level")
        T, q0 = float(d["T_seconds"]), float(d["q0"])
        m["lambda_strict_total"] = m.strict_volume / (T * q0)
        m["lambda_diff_total"] = m.lambda_l_total_per_sec
        m["ratio"] = m.lambda_diff_total / m.lambda_strict_total

        print(f"\n=== {ds.label}")
        print(f"  raw add rows                 {diag['n_add_rows']:>14,}")
        print(f"  modify rows (not in strict)  {diag['n_modify_rows']:>14,} "
              f"({diag['n_modify_rows'] / diag['n_add_rows']:.2%} of adds)")
        print(f"  add volume, all levels       {diag['add_qty_total']:>14,.1f} {ds.unit}")
        print(f"  add volume, within L={ds.santafe_L:<4d}     "
              f"{diag['add_qty_within_L']:>14,.1f} "
              f"({diag['add_qty_within_L'] / diag['add_qty_total']:.1%})")
        print(f"  packet-difference volume     {m.limit_volume.sum():>14,.1f} "
              f"({m.limit_volume.sum() / diag['add_qty_within_L']:.1%} of strict)")
        sel = [1, 2, 3, 5, 7, 10, 20, 50, min(100, ds.santafe_L)]
        print(f"  {'l':>4} {'strict lam':>12} {'diff lam':>12} {'diff/strict':>12}")
        for l in sel:
            r = m[m.level == l]
            if len(r):
                print(f"  {l:>4} {float(r.lambda_strict_total.iloc[0]):>12.5g} "
                      f"{float(r.lambda_diff_total.iloc[0]):>12.5g} "
                      f"{float(r.ratio.iloc[0]):>12.3f}")
        w = m.lambda_strict_total > 0
        print(f"  ratio over levels with strict>0: "
              f"median {m.ratio[w].median():.3f}, "
              f"p10 {m.ratio[w].quantile(.1):.3f}, p90 {m.ratio[w].quantile(.9):.3f}")
        rows.append(m[["exchange", "asset", "level", "lambda_strict_total",
                       "lambda_diff_total", "ratio", "strict_volume",
                       "limit_volume"]])
    out = C.ROOT / "figures/v2/check_kraken_strict_lambda.csv"
    pd.concat(rows, ignore_index=True).to_csv(out, index=False)
    print(f"\nwritten: {out}")


if __name__ == "__main__":
    main()
