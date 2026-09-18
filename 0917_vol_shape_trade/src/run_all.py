"""
Driver.  One command runs the whole comparison:

    python src/run_all.py

Stages, in order:

1. read + reconstruct each dataset (Kraken through the project's L3 kernel,
   Coinbase from its already-reconstructed L2 images), caching the three tapes;
2. the data audit;
3. tests 1, 2 and 3 per dataset, each writing its CSV and its figure;
4. the three cross-market comparison figures and tables;
5. ``summary.md``.

Everything it writes lives under this directory.  Nothing outside it is
modified; ``sfcore`` is imported and never written to.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import vsconfig as C          # noqa: E402
import measures as M          # noqa: E402
import figures as F           # noqa: E402
import krpass                 # noqa: E402
import cbpass                 # noqa: E402


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


#: Outputs that could not be written because something else had them open.
#: Reported at the end of the run rather than raised: these CSVs get opened in
#: a spreadsheet while the pipeline is iterated on, and one locked file is no
#: reason to abandon the other twenty outputs and every figure.
_UNWRITABLE: list[str] = []


def _save(df: pd.DataFrame, name: str) -> Path | None:
    path = C.TAB_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        df.to_csv(path, index=False)
    except PermissionError:
        _UNWRITABLE.append(name)
        log(f"  ! {name} is open in another program - kept the old copy")
        return None
    return path


def _cache_path(key: str, what: str) -> Path:
    return C.CACHE_DIR / f"{key}__{what}.parquet"


def load_dataset(ds: C.Dataset, use_cache: bool = True) -> dict:
    """Reconstruct (or reload) one dataset's three tapes."""
    paths = {w: _cache_path(ds.key, w)
             for w in ("shape", "quotes", "trades", "gaps")}
    meta = C.CACHE_DIR / f"{ds.key}__audit.json"
    if use_cache and all(p.exists() for p in paths.values()) and meta.exists():
        log(f"{ds.key}: cache hit")
        sh = pd.read_parquet(paths["shape"])
        nlev = ds.max_levels if ds.feed == "L2" else C.SHAPE_TOP_N
        shape = {
            "exch_ns": sh["exch_ns"].to_numpy(np.int64),
            "recv_ns": sh["recv_ns"].to_numpy(np.int64),
            "mid": sh["mid"].to_numpy(np.float64),
            "bid": sh[[f"bid_sz_{i + 1}" for i in range(nlev)]].to_numpy(np.float64),
            "ask": sh[[f"ask_sz_{i + 1}" for i in range(nlev)]].to_numpy(np.float64),
            "n_bid_levels": sh["n_bid_levels"].to_numpy(np.int32),
            "n_ask_levels": sh["n_ask_levels"].to_numpy(np.int32),
        }
        q = pd.read_parquet(paths["quotes"])
        t = pd.read_parquet(paths["trades"])
        g = pd.read_parquet(paths["gaps"])
        return {
            "shape": shape,
            "quotes": {c: q[c].to_numpy() for c in q.columns},
            "trades": {c: t[c].to_numpy() for c in t.columns},
            "gaps": g[["start_ns", "end_ns"]].to_numpy(np.int64),
            "audit": json.loads(meta.read_text(encoding="utf-8")),
        }

    log(f"{ds.key}: reading and reconstructing ({ds.feed})")
    t0 = time.time()
    out = krpass.run(ds) if ds.is_l3 else cbpass.run(ds)
    log(f"{ds.key}: done in {time.time() - t0:.0f}s")

    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    sh = out["shape"]
    nlev = sh["bid"].shape[1]
    df = pd.DataFrame({
        "exch_ns": sh["exch_ns"], "recv_ns": sh["recv_ns"], "mid": sh["mid"],
        "n_bid_levels": sh["n_bid_levels"], "n_ask_levels": sh["n_ask_levels"],
    })
    for i in range(nlev):
        df[f"bid_sz_{i + 1}"] = sh["bid"][:, i]
        df[f"ask_sz_{i + 1}"] = sh["ask"][:, i]
    df.to_parquet(paths["shape"], index=False)

    q = out["quotes"]
    if "mid" not in q:
        q = dict(q)
        q["mid"] = 0.5 * (q["bid"] + q["ask"])
    pd.DataFrame(q).to_parquet(paths["quotes"], index=False)
    tr = {k: v for k, v in out["trades"].items() if k != "side"}
    pd.DataFrame(tr).to_parquet(paths["trades"], index=False)
    pd.DataFrame({"start_ns": out["gaps"][:, 0],
                  "end_ns": out["gaps"][:, 1]}).to_parquet(paths["gaps"],
                                                           index=False)
    meta.write_text(json.dumps(out["audit"], indent=2, default=str), encoding="utf-8")
    out["quotes"] = q
    out["trades"] = tr
    return out


def load_shape_event(ds: C.Dataset, use_cache: bool = True) -> dict:
    """The same reconstruction, sampled on the event clock instead.

    Only the book-shape tape differs between the two clocks - quotes, trades
    and gaps are properties of the feed, not of where it is sampled - so only
    the shape is cached here.
    """
    path = _cache_path(ds.key, "shape_event")
    nlev = ds.max_levels if ds.feed == "L2" else C.SHAPE_TOP_N
    if use_cache and path.exists():
        sh = pd.read_parquet(path)
        stride = int(sh["event_stride"].iloc[0]) if len(sh) else 1
    else:
        log(f"{ds.key}: event-clock pass")
        t0 = time.time()
        out = (krpass if ds.is_l3 else cbpass).run(ds, clock="event")
        log(f"{ds.key}: event clock done in {time.time() - t0:.0f}s "
            f"({out['shape']['exch_ns'].size:,} states, stride "
            f"{out['audit']['event_stride']})")
        e = out["shape"]
        stride = int(out["audit"]["event_stride"])
        sh = pd.DataFrame({"exch_ns": e["exch_ns"], "mid": e["mid"],
                           "n_bid_levels": e["n_bid_levels"],
                           "n_ask_levels": e["n_ask_levels"],
                           "event_stride": stride})
        for i in range(nlev):
            sh[f"bid_sz_{i + 1}"] = e["bid"][:, i]
            sh[f"ask_sz_{i + 1}"] = e["ask"][:, i]
        C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        sh.to_parquet(path, index=False)
    return {
        "exch_ns": sh["exch_ns"].to_numpy(np.int64),
        "recv_ns": sh["exch_ns"].to_numpy(np.int64),
        "mid": sh["mid"].to_numpy(np.float64),
        "bid": sh[[f"bid_sz_{i + 1}" for i in range(nlev)]].to_numpy(np.float64),
        "ask": sh[[f"ask_sz_{i + 1}" for i in range(nlev)]].to_numpy(np.float64),
        "n_bid_levels": sh["n_bid_levels"].to_numpy(np.int32),
        "n_ask_levels": sh["n_ask_levels"].to_numpy(np.int32),
        "event_stride": stride,
    }


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def audit_row(ds: C.Dataset, data: dict, grid_valid: np.ndarray,
              grid_ns: np.ndarray) -> dict:
    a = data["audit"]
    q = data["quotes"]
    tr = data["trades"]

    n_gap = int(a["feed_gaps"])
    gap_secs = float(a["seconds_in_feed_gaps"])
    used = data["shape"]["exch_ns"]
    return {
        "exchange": ds.exchange, "asset": ds.asset, "feed": ds.feed,
        "requested_dates": " ".join(ds.dates),
        "first_timestamp_used": M.ts_label(min(used.min(), tr["exch_ns"].min())),
        "last_timestamp_used": M.ts_label(max(used.max(), tr["exch_ns"].max())),
        "raw_rows_total": a["raw_rows"],
        "raw_rows_in_eval_window": a.get("raw_rows_eval", a["raw_rows"]),
        "reconstructed_valid_book_states": a["valid_book_states"],
        "book_sampling_instants": a["sampling_instants"],
        "book_observations": int(a["book_observations"]),
        "mid_changes_observed": int(q["exch_ns"].size),
        "n_trades": int(tr["exch_ns"].size),
        "traded_volume_total": float(np.nansum(tr["qty"])),
        "feed_gaps": n_gap,
        "seconds_lost_to_gaps": round(gap_secs, 1),
        "gap_threshold_s": a["gap_threshold_s"],
        "inter_message_q9999_s": a["inter_message_q9999_s"],
        "silences_over_%gs" % C.GAP_MIN_S: a["silences_over_%gs" % C.GAP_MIN_S],
        "seconds_in_silences": a["seconds_in_silences"],
        "grid_points_dropped_as_gap": int((~grid_valid).sum()),
        "grid_coverage": round(float(grid_valid.mean()), 5),
        "median_message_gap_s": a["median_message_gap_s"],
        "levels_published_per_side": ds.max_levels,
        "warmup_required": ("yes - 2026-08-04 fed through the book, no statistic "
                            "from it reported" if ds.warmup_file else "no"),
        "notes": _audit_note(ds, a),
    }


def _audit_note(ds: C.Dataset, a: dict) -> str:
    bits = []
    if ds.is_l3:
        bits.append(f"kernel: {a['kernel_rows']:,} rows consumed = raw rows; "
                    f"{a['kernel_crossed_packets']} crossed packets after repair; "
                    f"{a['kernel_repairs']} ghost repairs; "
                    f"{a['kernel_snapshot_blocks']} snapshot blocks")
        if a.get("flush_skipped_snapshot"):
            bits.append(f"{a['flush_skipped_snapshot']} sampling instants skipped "
                        f"inside a snapshot block")
    else:
        bits.append(f"{a['incoherent_book_rows']:,} rows rejected by the "
                    f"coherence filter; {a['book_only_rows']:,} book-only rows "
                    f"vs {a['trade_rows']:,} trade rows, both carrying a book "
                    f"image; {a['duplicate_trade_ids']} duplicate trade ids")
        bits.append("top-20 book shape not available: this feed publishes 10 "
                    "levels per side")
    return "; ".join(bits)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main(use_cache: bool = True) -> None:
    for d in (C.FIG_DIR, C.TAB_DIR, C.LOG_DIR, C.CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)

    step_ns = int(round(C.MID_GRID_S * 1e9))
    sec_ns = 1_000_000_000

    data, audit_rows = {}, []
    shape10, shape20, vol_tau, vol_hourly, vol_daily = {}, {}, {}, {}, {}
    shape10_ev, shape20_ev, clock_cmp, ev_stride = {}, {}, {}, {}
    day_vol = {}
    vol_summ, vol_hr, vol_dy, vol_series, vol_dist = {}, {}, {}, {}, {}
    hourly_shape = {}
    obs_gap = {}

    for ds in C.DATASETS:
        d = load_dataset(ds, use_cache)
        data[ds.key] = d
        lo, hi = C.day_bounds_ns(ds.dates)
        q = d["quotes"]

        grid_ns, mid, valid = M.asof_grid(q["exch_ns"], q["mid"], lo, hi,
                                          step_ns, d["gaps"])
        seg = M.segment_ids(valid)
        _, _, sec_valid = M.asof_grid(q["exch_ns"], q["mid"], lo, hi, sec_ns,
                                      d["gaps"])
        audit_rows.append(audit_row(ds, d, valid, grid_ns))
        obs_gap[ds.key] = d["audit"]["median_message_gap_s"]

        # ---- test 1 ---------------------------------------------------
        nlev = min(10, ds.max_levels)
        shape10[ds.key] = M.shape_table(ds, d["shape"], nlev)
        hourly_shape[ds.key] = M.shape_hourly(ds, d["shape"], nlev)
        if ds.max_levels >= 20:
            shape20[ds.key] = M.shape_table(ds, d["shape"], 20)

        # The same book on the event clock, for comparison.
        ev = load_shape_event(ds, use_cache)
        ev_stride[ds.key] = ev["event_stride"]
        shape10_ev[ds.key] = M.shape_table(ds, ev, nlev)
        if ds.max_levels >= 20:
            shape20_ev[ds.key] = M.shape_table(ds, ev, 20)
        clock_cmp[ds.key] = M.shape_clock_comparison(
            ds, shape10[ds.key], shape10_ev[ds.key], nlev)
        log(f"{ds.key}: test 1 shape done (both clocks)")

        # ---- test 2 ---------------------------------------------------
        vol_tau[ds.key] = M.volatility_by_tau(ds, grid_ns, mid, valid, seg)
        vol_hourly[ds.key] = M.volatility_windows(ds, grid_ns, mid, valid, seg, "hour")
        vol_daily[ds.key] = M.volatility_windows(ds, grid_ns, mid, valid, seg, "day")
        day_vol[ds.key] = M.realized_daily_volatility(ds, grid_ns, mid, valid, seg)
        log(f"{ds.key}: test 2 volatility done")

        # ---- test 3 ---------------------------------------------------
        g, v, nt = M.volume_per_second(ds, d["trades"], sec_valid, lo, hi)
        vol_series[ds.key] = (g, v)
        vol_summ[ds.key] = M.volume_summary(ds, g, v, nt, d["trades"]["qty"])
        vol_dist[ds.key] = M.volume_distribution(ds, v)
        vol_hr[ds.key] = M.volume_windows(ds, g, v, "hour")
        vol_dy[ds.key] = M.volume_windows(ds, g, v, "day")
        log(f"{ds.key}: test 3 volume done")

    # ---- tables -------------------------------------------------------
    _save(pd.DataFrame(audit_rows), "data_audit.csv")
    _save(pd.concat(shape10.values(), ignore_index=True), "book_shape_top10.csv")
    _save(pd.concat(shape20.values(), ignore_index=True), "book_shape_top20.csv")
    _save(pd.concat(hourly_shape.values(), ignore_index=True),
          "book_shape_hourly_top10.csv")
    _save(pd.concat(shape10_ev.values(), ignore_index=True),
          "book_shape_top10_event_clock.csv")
    _save(pd.concat(shape20_ev.values(), ignore_index=True),
          "book_shape_top20_event_clock.csv")
    _save(pd.concat(clock_cmp.values(), ignore_index=True),
          "book_shape_clock_comparison.csv")
    _save(pd.concat([M.shape_daily(C.BY_KEY[k], data[k]["shape"],
                                   min(10, C.BY_KEY[k].max_levels))
                     for k in data], ignore_index=True), "book_shape_daily_top10.csv")
    _save(pd.concat(vol_tau.values(), ignore_index=True), "volatility_by_tau.csv")
    _save(pd.concat(vol_hourly.values(), ignore_index=True), "volatility_hourly_1s.csv")
    _save(pd.concat(vol_daily.values(), ignore_index=True), "volatility_daily.csv")
    _save(pd.concat(day_vol.values(), ignore_index=True),
          "daily_volatility_realized.csv")
    _save(pd.concat(vol_summ.values(), ignore_index=True), "trade_volume_summary.csv")
    _save(pd.concat(vol_hr.values(), ignore_index=True), "trade_volume_hourly.csv")
    _save(pd.concat(vol_dist.values(), ignore_index=True),
          "trade_volume_distribution.csv")
    for ds in C.DATASETS:
        k = ds.key
        _save(M.pair_summary(ds, shape10[k], vol_tau[k], vol_summ[k],
                             min(10, ds.max_levels), day_vol[k]),
              f"summary_{k}.csv")
    _save(pd.concat(vol_dy.values(), ignore_index=True), "trade_volume_daily.csv")
    log("tables written")

    # ---- per-dataset figures -----------------------------------------
    for ds in C.DATASETS:
        k = ds.key
        nlev = min(10, ds.max_levels)
        F.shape_figure(ds, shape10[k], nlev, C.FIG_DIR / f"book_shape_top10_{k}.png")
        if k in shape20:
            F.shape_figure(ds, shape20[k], 20, C.FIG_DIR / f"book_shape_top20_{k}.png")
        F.shape_hourly_figure(ds, hourly_shape[k], nlev,
                              C.FIG_DIR / f"book_shape_hourly_{k}.png")
        F.shape_clock_figure(ds, shape10[k], shape10_ev[k], nlev,
                             C.FIG_DIR / f"book_shape_clocks_{k}.png")
        if k in shape20_ev:
            F.shape_figure(ds, shape20_ev[k], 20,
                           C.FIG_DIR / f"book_shape_top20_event_clock_{k}.png",
                           clock="event", stride=ev_stride[k])
        F.shape_figure(ds, shape10_ev[k], nlev,
                       C.FIG_DIR / f"book_shape_top10_event_clock_{k}.png",
                       clock="event", stride=ev_stride[k])
        # Headline pair: one estimator (2A), one line each.
        F.sigma_tau_figure(ds, vol_tau[k], C.FIG_DIR / f"sigma2A_vs_tau_{k}.png",
                           obs_gap[k])
        F.sigma_hourly_figure(ds, vol_hourly[k], vol_daily[k], vol_tau[k],
                              C.FIG_DIR / f"sigma2A_over_time_{k}.png")
        # Kept as the evidence behind quoting a single estimator.
        F.volatility_figure(ds, vol_tau[k], C.FIG_DIR / f"volatility_tau_{k}.png",
                            obs_gap[k])
        F.volatility_hourly_figure(ds, vol_hourly[k], vol_tau[k],
                                   C.FIG_DIR / f"volatility_hourly_1s_{k}.png")
        F.volume_distribution_figure(ds, vol_series[k][1], vol_summ[k],
                                     C.FIG_DIR / f"trade_volume_distribution_{k}.png")
        F.volume_hourly_figure(ds, vol_hr[k], vol_summ[k],
                               C.FIG_DIR / f"trade_volume_hourly_{k}.png")
        log(f"{k}: figures written")

    # ---- comparison ---------------------------------------------------
    F.shape_compare_figure(shape10, 10, C.FIG_DIR / "compare_book_shape_top10.png")
    F.shape_clock_compare_figure(shape10, shape10_ev, 10,
                                 C.FIG_DIR / "compare_book_shape_clocks.png")
    F.volatility_compare_figure(vol_tau, C.FIG_DIR / "compare_volatility.png", obs_gap)
    F.volume_compare_figure(vol_hr, vol_summ, C.FIG_DIR / "compare_trade_volume.png")
    log("comparison figures written")

    if _UNWRITABLE:
        log(f"WARNING: {len(_UNWRITABLE)} table(s) could not be rewritten "
            f"because they are open elsewhere, and still hold their previous "
            f"contents: {', '.join(_UNWRITABLE)}. Close them and re-run.")

    import summarize
    summarize.write(data, shape10, shape20, hourly_shape, vol_tau, vol_hourly,
                    vol_daily, vol_summ, vol_hr, vol_dy, vol_series,
                    pd.DataFrame(audit_rows), obs_gap)
    if _UNWRITABLE:
        log(f"run finished with {len(_UNWRITABLE)} stale table(s): "
            f"{', '.join(_UNWRITABLE)}")
    else:
        log("summary.md written")


if __name__ == "__main__":
    main(use_cache="--fresh" not in sys.argv)
