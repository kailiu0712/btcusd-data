"""
The companion to ``check_kraken_strict``: the same question for ``nu``.

An earlier note claimed this could not be done because a ``delete`` row carries
no quantity.  That is half wrong, and the half that is right is worth stating
precisely, because it is a property of this feed rather than of L3 data:

* a ``delete`` with ``qty > 0`` is a **cancellation**, and ``qty`` is the size
  withdrawn;
* a ``delete`` with ``qty == 0`` is a **full execution**, and the size is not in
  the row - it has to come from the book.

The split is exact, not approximate: 100.0% of zero-qty deletes coincide with a
trade at the same price and resting side within 1 ms, and 0.0% of positive-qty
deletes do.  So the note's cancellation stream is readable directly, and
filtering on ``qty > 0`` already separates cancellations from executions - no
timestamp matching is needed.  ``_claim`` is kept as an assertion of exactly
that: run over the positive-qty removals it should claim ~nothing, and it does.

Strict ``nu_l``, per the note:

* every raw ``delete`` row with ``qty > 0`` is a cancellation of its own ``qty``
  at its own price;
* level from the quote tape prevailing at the cancellation instant;
* ``nu_l = cancelled volume at l / (q0 * integral V_l dt)`` - the exposure
  integral is taken from the estimate so that only the numerator differs, and
  the ``q0`` puts the result in the note's units, a rate per resting order
  rather than per resting unit of volume.

``modify`` rows that lower an order's size are also cancellations of the
decrement.  They are excluded here and their share is reported, exactly as the
increase side was excluded from the lambda check.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C  # noqa: E402

TOL_NS = int(1e6)  # the estimator's fill-match tolerance


def _claim(r_t, r_tick, r_side, r_qty, t_t, t_tick, t_side, t_qty, tol):
    """Drop the executed part of each removal; return what was cancelled.

    Each removal is matched to the nearest trade at the same price and resting
    side within ``tol``, and a trade's volume is claimed at most once - two
    removals cannot both call themselves the same execution.  Removals sharing a
    trade are served in time order, which is what the estimator does too.
    """
    rem = pd.DataFrame({"t": r_t, "tick": r_tick, "side": r_side, "q": r_qty})
    tr = pd.DataFrame({"t": t_t, "tick": t_tick, "side": t_side, "tq": t_qty})
    tr["tid"] = np.arange(len(tr), dtype=np.int64)
    m = pd.merge_asof(rem, tr, on="t", by=["tick", "side"], tolerance=tol,
                      direction="nearest")
    left = m["q"].to_numpy(np.float64).copy()
    hit = m["tid"].notna().to_numpy()
    if hit.any():
        g = m[hit]
        before = g.groupby("tid")["q"].cumsum() - g["q"]
        avail = (g["tq"] - before).clip(lower=0.0)
        left[hit] = (g["q"] - np.minimum(g["q"], avail)).to_numpy()
    return left


def strict_nu(ds: C.Dataset) -> tuple[np.ndarray, dict]:
    lo_ns, hi_ns = C.day_bounds_ns(ds.dates)
    q = pd.read_parquet(C.CACHE_DIR / f"{ds.key}__quotes.parquet")
    qt = q["exch_ns"].to_numpy(np.int64)
    bid_t = np.rint(q["bid"].to_numpy() / ds.tick_size).astype(np.int64)
    ask_t = np.rint(q["ask"].to_numpy() / ds.tick_size).astype(np.int64)

    L = ds.santafe_L
    canc = np.zeros(L)
    d = {"n_delete": 0, "n_delete_zero_qty": 0, "n_modify": 0, "del_qty": 0.0, "executed_qty": 0.0,
         "cancelled_qty": 0.0, "cancelled_within_L": 0.0}

    for f in ds.files:
        t = pq.ParquetFile(C.DATA_DIR / f).read(
            columns=["exchange_timestamp", "event_type", "side", "price", "qty"]
        ).to_pandas()
        e_all = t["exchange_timestamp"].astype("int64").to_numpy()
        keep = (e_all >= lo_ns) & (e_all < hi_ns)
        t, e_all = t[keep], e_all[keep]
        d["n_modify"] += int((t.event_type == "modify").sum())

        tick = np.rint(t["price"].to_numpy() / ds.tick_size).astype(np.int64)
        # 0 = bid, 1 = ask, on the resting side.
        is_ask = (t["side"].to_numpy().astype(str) == "sell").astype(np.int8)

        qv = t["qty"].to_numpy()
        is_del = (t.event_type == "delete").to_numpy()
        d["n_delete_zero_qty"] += int((is_del & (qv == 0)).sum())
        m = is_del.copy()
        m &= np.isfinite(qv) & (qv > 0)
        r_t, r_tick, r_side = e_all[m], tick[m], is_ask[m]
        r_qty = t["qty"].to_numpy(np.float64)[m]
        o = np.argsort(r_t, kind="stable")
        r_t, r_tick, r_side, r_qty = r_t[o], r_tick[o], r_side[o], r_qty[o]
        d["n_delete"] += r_t.size
        d["del_qty"] += float(r_qty.sum())

        # Kraken's trade `side` is the AGGRESSOR, so the resting side consumed
        # is the opposite one.  (Established empirically, not assumed.)
        mt = (t.event_type == "trade").to_numpy()
        t_t, t_tick = e_all[mt], tick[mt]
        t_side = (1 - is_ask[mt]).astype(np.int8)
        t_qty = t["qty"].to_numpy(np.float64)[mt]
        o = np.argsort(t_t, kind="stable")
        t_t, t_tick, t_side, t_qty = t_t[o], t_tick[o], t_side[o], t_qty[o]

        left = _claim(r_t, r_tick, r_side, r_qty, t_t, t_tick, t_side, t_qty,
                      TOL_NS)
        d["executed_qty"] += float(r_qty.sum() - left.sum())
        d["cancelled_qty"] += float(left.sum())

        j = np.maximum(np.searchsorted(qt, r_t, side="right") - 1, 0)
        lev = np.maximum(1, (np.abs(2 * r_tick - bid_t[j] - ask_t[j]) + 1) // 2)
        ok = (lev <= L) & (left > 0)
        np.add.at(canc, lev[ok] - 1, left[ok])
        d["cancelled_within_L"] += float(left[ok].sum())
    return canc, d


def main() -> None:
    rows = []
    for ds in C.DATASETS:
        if not ds.is_l3:
            continue
        canc, d = strict_nu(ds)
        t = pd.read_csv(C.ROOT / "figures/v2/santafe_levels.csv")
        t = t[(t.exchange == ds.exchange) & (t.asset == ds.asset)].sort_values("level")
        m = t.copy()
        m["strict_cancel_volume"] = canc
        sc = pd.read_csv(C.ROOT / "figures/v2/santafe_scalars.csv")
        sc = sc[(sc.exchange == ds.exchange) & (sc.asset == ds.asset)].iloc[0]
        q0 = float(sc["q0"])
        # nu is a rate per resting *order*, so the exposure is divided by q0.
        m["nu_strict_per_sec"] = canc / (m.V_integral_qty_seconds * q0)
        m["nu_diff_per_sec"] = m.nu_l_per_sec
        m["ratio"] = m.nu_diff_per_sec / m.nu_strict_per_sec

        print(f"\n=== {ds.label}")
        print(f"  delete rows, qty > 0 (cancels) {d['n_delete']:>14,}")
        print(f"  delete rows, qty = 0 (executed){d['n_delete_zero_qty']:>14,} "
              f"- size not in the row, excluded")
        print(f"  modify rows (excluded)         {d['n_modify']:>14,} "
              f"({d['n_modify'] / d['n_delete']:.2%} of deletes)")
        print(f"  removal volume                 {d['del_qty']:>14,.1f} {ds.unit}")
        print(f"    of which coincide with a trade{d['executed_qty']:>14,.1f} "
              f"({d['executed_qty'] / d['del_qty']:.2%}) - expected ~0")
        print(f"    cancelled                    {d['cancelled_qty']:>14,.1f}")
        print(f"    cancelled within L={ds.santafe_L:<4d}      "
              f"{d['cancelled_within_L']:>14,.1f}")
        print(f"  packet-difference cancel vol   {m.cancel_volume.sum():>14,.1f} "
              f"({m.cancel_volume.sum() / d['cancelled_within_L']:.1%} of strict)")
        print(f"  {'l':>4} {'strict nu':>12} {'diff nu':>12} {'diff/strict':>12}")
        for l in [1, 2, 3, 5, 7, 10, 20, 50, min(100, ds.santafe_L)]:
            r = m[m.level == l]
            if len(r):
                print(f"  {l:>4} {float(r.nu_strict_per_sec.iloc[0]):>12.5g} "
                      f"{float(r.nu_diff_per_sec.iloc[0]):>12.5g} "
                      f"{float(r.ratio.iloc[0]):>12.3f}")
        w = m.nu_strict_per_sec > 0
        print(f"  ratio over levels with strict>0: "
              f"median {m.ratio[w].median():.3f}, "
              f"p10 {m.ratio[w].quantile(.1):.3f}, p90 {m.ratio[w].quantile(.9):.3f}")
        rows.append(m[["exchange", "asset", "level", "nu_strict_per_sec",
                       "nu_diff_per_sec", "ratio", "strict_cancel_volume",
                       "cancel_volume"]])
    out = C.ROOT / "figures/v2/check_kraken_strict_nu.csv"
    pd.concat(rows, ignore_index=True).to_csv(out, index=False)
    print(f"\nwritten: {out}")


if __name__ == "__main__":
    main()
