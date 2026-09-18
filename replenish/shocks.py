"""
Shock selection.

Two definitions, both with a single pooled threshold so that neither regime is
handed its own bar:

Shock A   the largest seller-initiated aggressive orders by BTC, top 1% of the
          candidate sells over the whole Jul 5 - Aug 5 sample.
Shock B   the largest by *normalised* size q = Q / D_5bps(t-), top 5%.  A small
          order into a thin book is a large shock; Shock A cannot see that.

Test 6 additionally uses an all-directions version of Shock A, because
Schnaubelt et al. study spread recovery after large trades without conditioning
on direction.

Censoring is decided here, before any outcome is looked at: a shock is
right-censored at the next same-side shock of the same definition, at the end
of its segment, and (from pass 2) at a feed gap or snapshot reset.  No shock is
ever dropped because of how it recovered.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import rpconfig as rc
from . import stress

SHOCKS = rc.CACHE_DIR / "full" / "shocks.parquet"
WINDOWS = rc.CACHE_DIR / "full" / "windows.npz"
DIAG_CSV = rc.RESULTS_DIR / "shock_sample_diagnostics.csv"

DEFINITIONS = ("A", "B", "A_all")


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def select(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Flag every candidate with the shock definitions it satisfies."""
    cand = df["candidate"].to_numpy()
    sells = cand & (df["sign"].to_numpy() < 0)

    qty = df["qty"].to_numpy(np.float64)
    qd = df["q_over_d5"].to_numpy(np.float64)

    thr = {
        "shock_A_min_btc": float(np.nanquantile(qty[sells], rc.SHOCK_A_QUANTILE)),
        "shock_B_min_q_over_d5": float(np.nanquantile(qd[sells], rc.SHOCK_B_QUANTILE)),
        "shock_A_all_min_btc": float(np.nanquantile(qty[cand], rc.SHOCK_A_ALL_QUANTILE)),
    }

    df = df.copy()
    df["is_shock_A"] = sells & (qty >= thr["shock_A_min_btc"])
    df["is_shock_B"] = sells & np.isfinite(qd) & (qd >= thr["shock_B_min_q_over_d5"])
    df["is_shock_A_all"] = cand & (qty >= thr["shock_A_all_min_btc"])
    return df, thr


def _next_same_side(exch: np.ndarray, flag: np.ndarray) -> np.ndarray:
    """Exchange time of the next shock of the same definition, or 0."""
    out = np.zeros(len(exch), dtype=np.int64)
    idx = np.flatnonzero(flag)
    if idx.size == 0:
        return out
    times = exch[idx]
    nxt = np.empty_like(times)
    nxt[:-1] = times[1:]
    nxt[-1] = 0
    out[idx] = nxt
    return out


def build_shock_table(df: pd.DataFrame) -> pd.DataFrame:
    """One row per shock of any definition, sorted on the exchange clock."""
    keep = (df["is_shock_A"] | df["is_shock_B"] | df["is_shock_A_all"]).to_numpy()
    sh = df.loc[keep].copy()
    sh = sh.sort_values("exch_ns", kind="mergesort").reset_index(drop=True)
    sh["shock_index"] = np.arange(len(sh), dtype=np.int64)

    exch = sh["exch_ns"].to_numpy(np.int64)
    for d in DEFINITIONS:
        sh[f"next_{d}_exch_ns"] = _next_same_side(exch, sh[f"is_shock_{d}"].to_numpy())

    # Size-matching bins, computed over the pooled shock set so that the same
    # bin edges are used for every regime.
    for col, name in (("qty", "bin_qty"), ("q_over_d5", "bin_q_over_d5")):
        v = np.log(np.clip(sh[col].to_numpy(np.float64), 1e-12, None))
        edges = np.nanquantile(v, np.linspace(0, 1, rc.MATCH_BINS + 1))
        edges[0] -= 1e-9
        sh[name] = np.clip(np.searchsorted(edges, v, side="left") - 1,
                           0, rc.MATCH_BINS - 1)
    return sh


# ---------------------------------------------------------------------------
# Pass-2 windows
# ---------------------------------------------------------------------------


def lifecycle_shock_mask(sh: pd.DataFrame) -> np.ndarray:
    """Which shocks get L3 lifecycle rows written for them.

    Shock A is carried whole.  Shock B is five times larger and the lifecycle
    tape is the expensive output, so it is carried as a day-stratified uniform
    random subsample, drawn on the shock's position in time only - never on any
    property of its recovery.
    """
    mask = sh["is_shock_A"].to_numpy().copy()
    b_only = sh["is_shock_B"].to_numpy() & ~mask
    n_b = int(b_only.sum())
    if n_b > rc.LIFECYCLE_SHOCK_B_CAP:
        rng = np.random.default_rng(rc.LIFECYCLE_SUBSAMPLE_SEED)
        idx = np.flatnonzero(b_only)
        days = sh["date"].to_numpy()[idx]
        chosen: list[int] = []
        per_day = max(1, rc.LIFECYCLE_SHOCK_B_CAP // max(len(np.unique(days)), 1))
        for day in np.unique(days):
            pool = idx[days == day]
            take = min(per_day, len(pool))
            chosen.extend(rng.choice(pool, size=take, replace=False).tolist())
        mask[np.asarray(sorted(chosen), dtype=np.int64)] = True
    else:
        mask |= b_only
    return mask


def merged_windows(exch: np.ndarray, pre_s: float, post_s: float
                   ) -> tuple[np.ndarray, np.ndarray]:
    """Union of [t - pre, t + post] windows, as disjoint ascending intervals."""
    if exch.size == 0:
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    lo = exch - int(pre_s * 1e9)
    hi = exch + int(post_s * 1e9)
    order = np.argsort(lo, kind="mergesort")
    lo, hi = lo[order], hi[order]
    out_lo = [lo[0]]
    out_hi = [hi[0]]
    for a, b in zip(lo[1:], hi[1:]):
        if a <= out_hi[-1]:
            if b > out_hi[-1]:
                out_hi[-1] = b
        else:
            out_lo.append(a)
            out_hi.append(b)
    return np.asarray(out_lo, np.int64), np.asarray(out_hi, np.int64)


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

DIAG_FIELDS = [
    ("n_shocks", None, "count"),
    ("qty", "median_shock_btc", "median"),
    ("q_over_d5", "median_q_over_d5bps", "median"),
    ("spread_bps", "median_spread_bps_at_tminus", "median"),
    ("depth_bid_5bps", "median_depth_bid_5bps_at_tminus", "median"),
    ("vol_60s_bps", "median_vol_60s_bps", "median"),
    ("ret_60s_bps", "median_ret_60s_bps", "median"),
    ("abs_ret_60s_bps", "median_abs_ret_60s_bps", "median"),
    ("abs_ofi_10s_btc", "median_abs_ofi_10s_btc", "median"),
    ("notional", "median_notional_usd", "median"),
    ("n_fills", "median_maker_orders_consumed", "median"),
]


def _diag_block(sh: pd.DataFrame, definition: str, grouper: str) -> list[dict]:
    sub = sh.loc[sh[f"is_shock_{definition}"]]
    rows: list[dict] = []
    groups: list[tuple[str, pd.DataFrame]] = [("all", sub)]
    if grouper == "regime":
        for key in rc.REGIME_ORDER:
            groups.append((key, sub.loc[sub["regime"] == key]))
    else:
        groups.append(("score_normal", sub.loc[sub["score_band"] == "score_normal"]))
        groups.append(("score_stress", sub.loc[sub["score_band"] == "score_stress"]))
        groups.append(("score_extreme", sub.loc[sub["score_extreme"]]))

    for key, grp in groups:
        rows.append({"definition": definition, "grouping": grouper, "group": key,
                     "metric": "n_shocks", "value": float(len(grp))})
        if grp.empty:
            continue
        rows.append({"definition": definition, "grouping": grouper, "group": key,
                     "metric": "n_days", "value": float(grp["date"].nunique())})
        for col, name, _ in DIAG_FIELDS[1:]:
            rows.append({"definition": definition, "grouping": grouper,
                         "group": key, "metric": name,
                         "value": float(grp[col].median())})
        for col, name in (("qty", "p90_shock_btc"), ("q_over_d5", "p90_q_over_d5bps")):
            rows.append({"definition": definition, "grouping": grouper,
                         "group": key, "metric": name,
                         "value": float(grp[col].quantile(0.90))})
    return rows


# ---------------------------------------------------------------------------


def run(cfg) -> pd.DataFrame:
    print("[shocks] selecting shocks")
    df = stress.load()
    df, thr = select(df)
    sh = build_shock_table(df)
    sh["lifecycle"] = lifecycle_shock_mask(sh)

    lo, hi = merged_windows(
        sh.loc[sh["lifecycle"], "exch_ns"].to_numpy(np.int64),
        rc.LIFECYCLE_PRE_S, rc.LIFECYCLE_POST_S)

    SHOCKS.parent.mkdir(parents=True, exist_ok=True)
    sh.to_parquet(SHOCKS, index=False)
    np.savez_compressed(WINDOWS, lo=lo, hi=hi,
                        thresholds=np.asarray(list(thr.values())),
                        threshold_names=np.asarray(list(thr.keys())))

    rows: list[dict] = [
        {"definition": "-", "grouping": "-", "group": "-", "metric": k, "value": v}
        for k, v in thr.items()]
    for d in DEFINITIONS:
        for g in ("regime", "score_band"):
            rows += _diag_block(sh, d, g)
    rows.append({"definition": "-", "grouping": "-", "group": "-",
                 "metric": "lifecycle_shocks", "value": float(sh["lifecycle"].sum())})
    rows.append({"definition": "-", "grouping": "-", "group": "-",
                 "metric": "lifecycle_window_seconds",
                 "value": float((hi - lo).sum() / 1e9)})
    pd.DataFrame(rows).to_csv(DIAG_CSV, index=False)

    print(f"  Shock A: {int(sh['is_shock_A'].sum()):,} "
          f"(>= {thr['shock_A_min_btc']:.3f} BTC)")
    print(f"  Shock B: {int(sh['is_shock_B'].sum()):,} "
          f"(q >= {thr['shock_B_min_q_over_d5']:.4f})")
    print(f"  Shock A all-directions: {int(sh['is_shock_A_all'].sum()):,} "
          f"(>= {thr['shock_A_all_min_btc']:.3f} BTC)")
    print(f"  pass-2 shock list: {len(sh):,} rows; lifecycle windows: "
          f"{len(lo):,} spanning {float((hi-lo).sum()/1e9)/3600:.1f} h")
    return sh


def load() -> pd.DataFrame:
    import pyarrow.parquet as pq
    return pq.read_table(SHOCKS).to_pandas()


def load_windows() -> tuple[np.ndarray, np.ndarray]:
    with np.load(WINDOWS, allow_pickle=True) as d:
        return d["lo"], d["hi"]
