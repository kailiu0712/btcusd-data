"""
Shared measurement layer: clock grids, feed-gap segmentation, and the three
tests.  Every dataset goes through exactly this code, which is what makes the
four-way comparison a comparison rather than four separate studies.

Sampling and gaps
-----------------
Both feeds hand this module the same two things: a series of coherent book
observations (exchange time, mid, level sizes) and a series of executions
(exchange time, size).  Everything downstream is built from those.

Clock-time series are built by **previous-tick (as-of) sampling**: the value at
grid point *t* is the value of the last observation at or before *t*.

A **feed gap** is a stretch in which the feed sent no message at all for longer
than that feed's own rate-relative threshold (``Liveness``, below), measured on
the raw row stream.  It is deliberately not defined as "no change in the quoted
value": a book that sits still for ten seconds is perfectly well observed, and
treating that as missing data would discard the quietest - and therefore
lowest-volatility - parts of the sample, which is exactly the wrong bias.  Grid
points strictly inside a gap interval are dropped, nothing is carried into them,
and no return straddles one.  Maximal runs of surviving grid points are
"segments", and every return is formed strictly inside one segment.

That rule also defines the denominator for test 3: a second inside a gap is not
a zero-volume second, it is a second with no data, and it is excluded rather
than counted as zero.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import vsconfig as C


# ---------------------------------------------------------------------------
# Feed liveness
# ---------------------------------------------------------------------------

#: Log-spaced histogram of inter-message times, used to take a high quantile of
#: the arrival process without holding every gap in memory.  400 bins over six
#: decades is ~3.5% resolution per bin, far finer than the threshold needs.
_HB_BINS, _HB_LO, _HB_HI = 400, 1e-6, 1e4


class Liveness:
    """Tracks a feed's message-arrival process and its outages.

    Fed the (monotone) timestamps of every message as they stream past, it
    accumulates the inter-message time distribution and remembers every silence
    longer than ``GAP_MIN_S``.  ``finish`` then keeps only those silences that
    also exceed this feed's own rate-relative threshold - see ``vsconfig`` for
    why a fixed number of seconds cannot serve all four feeds.
    """

    def __init__(self) -> None:
        self.hist = np.zeros(_HB_BINS)
        self.candidates: list[tuple[int, int]] = []
        self.last = -1
        self._loglo = np.log(_HB_LO)
        self._inv = 1.0 / (np.log(_HB_HI) - np.log(_HB_LO))

    def update(self, ts: np.ndarray) -> None:
        if ts.size == 0:
            return
        if self.last >= 0:
            ts = np.concatenate([[self.last], ts])
        d = np.diff(ts)
        self.last = int(ts[-1])
        # Candidate silences are located in ``d`` *before* zero-length steps are
        # dropped: many rows share a timestamp, so filtering first would shift
        # every index and pair the wrong endpoints together.
        for i in np.nonzero(d > C.GAP_MIN_S * 1e9)[0]:
            self.candidates.append((int(ts[i]), int(ts[i + 1])))
        pos = d[d > 0]
        if pos.size == 0:
            return
        b = ((np.log(pos / 1e9) - self._loglo) * self._inv * _HB_BINS).astype(np.int64)
        np.add.at(self.hist, np.clip(b, 0, _HB_BINS - 1), 1)

    def _quantile(self, q: float) -> float:
        tot = self.hist.sum()
        if tot <= 0:
            return np.nan
        c = np.cumsum(self.hist) / tot
        i = int(np.searchsorted(c, q))
        i = min(i, _HB_BINS - 1)
        edge = np.exp(self._loglo + (i + 1) / _HB_BINS / self._inv)
        return float(edge)

    def finish(self) -> dict:
        q = self._quantile(C.GAP_RATE_QUANTILE)
        thr = max(C.GAP_MIN_S, C.GAP_RATE_MULT * q) if np.isfinite(q) else C.GAP_MIN_S
        keep = [(a, b) for a, b in self.candidates if (b - a) > thr * 1e9]
        gaps = (np.asarray(keep, dtype=np.int64) if keep
                else np.zeros((0, 2), np.int64))
        return {
            "gaps": gaps,
            "gap_threshold_s": round(float(thr), 3),
            "inter_message_q9999_s": round(float(q), 4),
            "median_message_gap_s": round(self._quantile(0.5), 5),
            "feed_gaps": int(gaps.shape[0]),
            "seconds_in_feed_gaps": round(float((gaps[:, 1] - gaps[:, 0]).sum() / 1e9), 1)
            if gaps.size else 0.0,
            "silences_over_%gs" % C.GAP_MIN_S: len(self.candidates),
            "seconds_in_silences": round(
                float(sum(b - a for a, b in self.candidates) / 1e9), 1),
        }


# ---------------------------------------------------------------------------
# Grids and segments
# ---------------------------------------------------------------------------


def asof_grid(obs_ts: np.ndarray, obs_val: np.ndarray, lo: int, hi: int,
              step_ns: int, gaps: np.ndarray):
    """Previous-tick sample of ``obs_val`` onto a regular grid.

    ``gaps`` is an ``(n, 2)`` array of half-open intervals during which the feed
    sent nothing.  Returns ``(grid_ns, value, valid)``; ``valid`` is False where
    no observation precedes the grid point at all, and strictly inside a gap.
    """
    grid = np.arange(lo, hi, step_ns, dtype=np.int64)
    if obs_ts.size == 0:
        return grid, np.full(grid.size, np.nan), np.zeros(grid.size, bool)
    j = np.searchsorted(obs_ts, grid, side="right") - 1
    ok = j >= 0
    jj = np.maximum(j, 0)
    value = np.where(ok, obs_val[jj], np.nan)
    if gaps is not None and len(gaps):
        gaps = np.asarray(gaps, dtype=np.int64)
        i = np.searchsorted(gaps[:, 0], grid, side="right") - 1
        ii = np.maximum(i, 0)
        inside = (i >= 0) & (grid > gaps[ii, 0]) & (grid < gaps[ii, 1])
        ok &= ~inside
    return grid, value, ok


def segment_ids(valid: np.ndarray) -> np.ndarray:
    """Label maximal runs of valid grid points; invalid points get -1.

    Two valid points share a label only if every point between them is valid,
    so "same segment" is exactly "no feed gap in between".
    """
    seg = np.cumsum(~valid)
    return np.where(valid, seg, -1)


def overlapping_returns(log_mid: np.ndarray, valid: np.ndarray, seg: np.ndarray,
                        k: int):
    """Log returns over ``k`` grid steps that do not straddle a gap.

    Increments overlap - every grid point starts one - so ``n`` overstates the
    independent sample size at long horizons.  That is the standard estimator
    and it is what the horizon curve needs; the count is reported so nobody
    reads the long-tau standard errors as inferential.
    """
    if k >= log_mid.size:
        return np.zeros(0), np.zeros(0, bool)
    a = slice(0, log_mid.size - k)
    b = slice(k, log_mid.size)
    ok = valid[a] & valid[b] & (seg[a] == seg[b])
    return log_mid[b] - log_mid[a], ok


def price_changes(mid: np.ndarray, valid: np.ndarray, seg: np.ndarray, k: int):
    """The same, in price units, for the price-change estimator (2A)."""
    if k >= mid.size:
        return np.zeros(0), np.zeros(0, bool)
    a = slice(0, mid.size - k)
    b = slice(k, mid.size)
    ok = valid[a] & valid[b] & (seg[a] == seg[b])
    return mid[b] - mid[a], ok


def hour_index(grid_ns: np.ndarray) -> np.ndarray:
    return grid_ns // 3_600_000_000_000


def day_index(grid_ns: np.ndarray) -> np.ndarray:
    return grid_ns // 86_400_000_000_000


def ts_label(ns) -> str:
    return pd.Timestamp(int(ns), tz="UTC").isoformat()


# ---------------------------------------------------------------------------
# Test 1 - average order-book shape
# ---------------------------------------------------------------------------


def shape_table(ds: C.Dataset, shape: dict, n_levels: int) -> pd.DataFrame:
    """Mean / median / quartiles of displayed size at each level rank."""
    rows = []
    for side, key in (("bid", "bid"), ("ask", "ask")):
        arr = shape[key]
        for k in range(n_levels):
            v = arr[:, k]
            v = v[np.isfinite(v)]
            if v.size == 0:
                continue
            rows.append({
                "exchange": ds.exchange, "asset": ds.asset, "unit": ds.unit,
                "side": side, "level": k + 1,
                "mean_size": float(v.mean()),
                "median_size": float(np.median(v)),
                "p25_size": float(np.percentile(v, 25)),
                "p75_size": float(np.percentile(v, 75)),
                "n_states": int(v.size),
            })
    df = pd.DataFrame(rows)
    if not df.empty:
        # The comparison figure's shared-scale panel plots exactly this.
        base = df[df.level == 1].mean_size.mean()
        df["size_over_mean_level1"] = df.mean_size / base
    return df


def shape_clock_comparison(ds: C.Dataset, time_tab: pd.DataFrame,
                           event_tab: pd.DataFrame, n: int) -> pd.DataFrame:
    """Time clock against event clock, level by level.

    Not two estimates of one number: the time clock answers "what is in the
    book at a random moment" and the event clock "what is in the book at a
    random update".  The ratio is the size of the selection effect between the
    two, and the ladder ratio at the bottom is what it does to the shape.
    """
    a = time_tab[time_tab.level <= n].set_index(["side", "level"])
    b = event_tab[event_tab.level <= n].set_index(["side", "level"])
    out = pd.DataFrame({
        "mean_size_time_clock": a.mean_size,
        "mean_size_event_clock": b.mean_size,
        "median_size_time_clock": a.median_size,
        "median_size_event_clock": b.median_size,
        "n_states_time_clock": a.n_states,
        "n_states_event_clock": b.n_states,
    }).reset_index()
    out["event_over_time"] = (out.mean_size_event_clock
                              / out.mean_size_time_clock)
    out.insert(0, "unit", ds.unit)
    out.insert(0, "asset", ds.asset)
    out.insert(0, "exchange", ds.exchange)
    return out


def ladder_ratio(tab: pd.DataFrame, n: int) -> float:
    """Mean size at level n over level 1, both sides pooled."""
    m = tab[tab.level <= n].groupby("level").mean_size.mean()
    return float(m.loc[n]) / float(m.loc[1])


def shape_hourly(ds: C.Dataset, shape: dict, n_levels: int) -> pd.DataFrame:
    """Hourly mean displayed size, per level and side."""
    hours = hour_index(shape["exch_ns"])
    uniq = np.unique(hours)
    rows = []
    for side, key in (("bid", "bid"), ("ask", "ask")):
        arr = shape[key]
        for h in uniq:
            m = hours == h
            for k in range(n_levels):
                v = arr[m, k]
                v = v[np.isfinite(v)]
                if v.size == 0:
                    continue
                rows.append({
                    "hour": ts_label(int(h) * 3_600_000_000_000),
                    "exchange": ds.exchange, "asset": ds.asset, "unit": ds.unit,
                    "side": side, "level": k + 1,
                    "mean_size": float(v.mean()), "n_states": int(v.size),
                })
    return pd.DataFrame(rows)


def shape_daily(ds: C.Dataset, shape: dict, n_levels: int) -> pd.DataFrame:
    """Day-level total top-N depth, to see whether the 3-day average is stable."""
    days = day_index(shape["exch_ns"])
    rows = []
    for d in np.unique(days):
        m = days == d
        b = np.nansum(shape["bid"][m, :n_levels], axis=1)
        a = np.nansum(shape["ask"][m, :n_levels], axis=1)
        rows.append({
            "date": pd.Timestamp(int(d) * 86_400_000_000_000, tz="UTC").date().isoformat(),
            "exchange": ds.exchange, "asset": ds.asset, "unit": ds.unit,
            "n_states": int(m.sum()),
            f"mean_total_bid_top{n_levels}": float(b.mean()),
            f"mean_total_ask_top{n_levels}": float(a.mean()),
            f"median_total_bid_top{n_levels}": float(np.median(b)),
            f"median_total_ask_top{n_levels}": float(np.median(a)),
        })
    df = pd.DataFrame(rows)
    if len(df) > 1:
        tot = df[f"mean_total_bid_top{n_levels}"] + df[f"mean_total_ask_top{n_levels}"]
        df["total_depth_vs_3day_mean"] = tot / tot.mean()
    return df


# ---------------------------------------------------------------------------
# Test 2 - mid-price volatility
# ---------------------------------------------------------------------------


def volatility_by_tau(ds: C.Dataset, grid_ns, mid, valid, seg) -> pd.DataFrame:
    """The three estimators of the prompt, at each horizon.

    2A  sigma_dP(tau)   = sqrt( E[(m_{t+tau}-m_t)^2] / (tau * mbar^2) )
    2B  sigma_R2(tau)   = sqrt( E[R^2] / tau )
    2C  sigma_dem(tau)  = Std(R) / sqrt(tau)

    All three are per sqrt(second) and none of them is annualised.  2A and 2B
    differ only by the difference between a simple and a log return normalised
    by the sample mean price, so they are expected to agree closely; 2B and 2C
    differ by the drift term E[R]^2, which is what makes the pair a drift
    diagnostic rather than a redundancy.
    """
    step_ns = int(round(C.MID_GRID_S * 1e9))
    log_mid = np.where(valid, np.log(np.where(valid, mid, 1.0)), np.nan)
    mbar = float(np.nanmean(np.where(valid, mid, np.nan)))

    rows = []
    for tau in C.TAUS_S:
        k = int(round(tau * 1e9 / step_ns))
        if k < 1 or k >= mid.size:
            continue
        dp, ok_p = price_changes(mid, valid, seg, k)
        r, ok_r = overlapping_returns(log_mid, valid, seg, k)
        dp, r = dp[ok_p], r[ok_r]
        if r.size < 2:
            continue
        rows.append({
            "exchange": ds.exchange, "asset": ds.asset,
            "tau_seconds": tau,
            "sigma_price_change": float(np.sqrt(np.mean(dp ** 2) / (tau * mbar ** 2))),
            "sigma_return_second_moment": float(np.sqrt(np.mean(r ** 2) / tau)),
            "sigma_return_demeaned": float(np.std(r, ddof=1) / np.sqrt(tau)),
            "mean_return": float(np.mean(r)),
            "n_returns": int(r.size),
            "mean_mid": mbar,
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # The two derived series the comparison figure plots, carried here so the
    # figure has no number that is not in its CSV.
    cols = ["sigma_price_change", "sigma_return_second_moment",
            "sigma_return_demeaned"]
    v = df[cols].to_numpy()
    df["estimator_spread_pct"] = 100.0 * (v.max(1) - v.min(1)) / v.mean(1)
    df["sigma_over_sigma_longest_tau"] = (df.sigma_return_demeaned
                                          / df.sigma_return_demeaned.iloc[-1])
    return df


def _three(mid, valid, seg, k, tau, mbar):
    dp, ok_p = price_changes(mid, valid, seg, k)
    log_mid = np.where(valid, np.log(np.where(valid, mid, 1.0)), np.nan)
    r, ok_r = overlapping_returns(log_mid, valid, seg, k)
    dp, r = dp[ok_p], r[ok_r]
    if r.size < 2:
        return None
    return (float(np.sqrt(np.mean(dp ** 2) / (tau * mbar ** 2))),
            float(np.sqrt(np.mean(r ** 2) / tau)),
            float(np.std(r, ddof=1) / np.sqrt(tau)),
            int(r.size))


def volatility_windows(ds: C.Dataset, grid_ns, mid, valid, seg,
                       bucket: str) -> pd.DataFrame:
    """The three estimators at tau = 1 s, recomputed inside each window.

    Windows are hours or days.  A return is assigned to the window its *start*
    falls in; windows are cut on the grid, so a return may reach a few steps
    past the boundary.  At tau = 1 s against a one-hour window that is a 0.03%
    edge effect.
    """
    tau = C.PRIMARY_TAU_S
    step_ns = int(round(C.MID_GRID_S * 1e9))
    k = int(round(tau * 1e9 / step_ns))
    idx = hour_index(grid_ns) if bucket == "hour" else day_index(grid_ns)
    unit_ns = 3_600_000_000_000 if bucket == "hour" else 86_400_000_000_000
    mbar_all = float(np.nanmean(np.where(valid, mid, np.nan)))

    rows = []
    for u in np.unique(idx):
        m = idx == u
        if m.sum() <= k + 2:
            continue
        out = _three(mid[m], valid[m], seg[m], k, tau, mbar_all)
        if out is None:
            continue
        stamp = pd.Timestamp(int(u) * unit_ns, tz="UTC")
        rows.append({
            "exchange": ds.exchange, "asset": ds.asset,
            ("hour" if bucket == "hour" else "date"):
                stamp.isoformat() if bucket == "hour" else stamp.date().isoformat(),
            "tau_seconds": tau,
            "sigma_price_change": out[0],
            "sigma_return_second_moment": out[1],
            "sigma_return_demeaned": out[2],
            "n_returns": out[3],
            "valid_grid_points": int(valid[m].sum()),
        })
    return pd.DataFrame(rows)


def realized_daily_volatility(ds: C.Dataset, grid_ns, mid, valid, seg):
    """Realized volatility of the mid within each UTC day.

    The estimator is the textbook one and deliberately so, because its job is to
    be matched by a simulator rather than to be clever:

        RV_day = sum over the day of r_j^2,  r_j = log m(t_j+h) - log m(t_j)
        sigma_day = sqrt(RV_day)

    over **non-overlapping** intervals of length ``h``.  Nothing is scaled: this
    is the variance actually realised between midnight and midnight, so a
    simulator reproducing it will move the right amount per day by construction.

    Two details that would otherwise bias it:

    * An interval whose endpoints straddle a feed gap is dropped, and the day's
      sum is scaled by ``intervals_expected / intervals_used`` so a day with an
      outage is not reported as a quiet day.  The counts are returned.
    * Returns do not cross midnight, so each day is self-contained.
    """
    out = []
    days = day_index(grid_ns)
    step_ns = int(round(C.MID_GRID_S * 1e9))
    log_mid = np.where(valid, np.log(np.where(valid, mid, 1.0)), np.nan)

    for u in np.unique(days):
        m = days == u
        lm, vv, sg = log_mid[m], valid[m], seg[m]
        row = {"exchange": ds.exchange, "asset": ds.asset,
               "date": pd.Timestamp(int(u) * 86_400_000_000_000,
                                    tz="UTC").date().isoformat()}
        # The simplest thing anyone would try: the standard deviation of the
        # mid itself.  It measures the dispersion of the *level* about its own
        # daily mean, not the diffusion of returns; for a driftless random walk
        # the time-average of that variance is sigma^2 T / 6, so multiplying by
        # sqrt(6) puts it on the same footing.  Kept for comparison only - see
        # logs/daily_vol_methods.txt for why it is not the headline.
        lv = mid[m & valid]
        if lv.size > 100:
            mu = float(lv.mean())
            row["std_of_mid_rel"] = float(lv.std(ddof=1)) / mu
            row["sigma_day_from_level_std"] = np.sqrt(6.0) * row["std_of_mid_rel"]
        for h in C.DAILY_VOL_INTERVALS_S:
            k = int(round(h * 1e9 / step_ns))
            if k < 1 or k >= lm.size:
                continue
            a = np.arange(0, lm.size - k, k)          # non-overlapping starts
            b = a + k
            ok = vv[a] & vv[b] & (sg[a] == sg[b])
            n_exp = a.size
            n_use = int(ok.sum())
            if n_use < 2:
                continue
            rv = float(np.sum((lm[b][ok] - lm[a][ok]) ** 2)) * n_exp / n_use
            tag = f"{h:g}s"
            row[f"sigma_day_{tag}"] = float(np.sqrt(rv))
            row[f"n_intervals_used_{tag}"] = n_use
            row[f"n_intervals_expected_{tag}"] = n_exp
        out.append(row)
    return pd.DataFrame(out)


# ---------------------------------------------------------------------------
# Test 3 - trade volume
# ---------------------------------------------------------------------------


def volume_per_second(ds: C.Dataset, trades: dict, second_valid: np.ndarray,
                      lo: int, hi: int):
    """Executed base volume in each valid 1-second clock bin.

    Zero-trade seconds are kept - the statistic is volume per second, not
    volume per second conditional on trading - but only if the second is inside
    a live data segment.  A second inside a feed gap has no data and is dropped.
    """
    bin_ns = int(round(C.VOLUME_BIN_S * 1e9))
    n_bins = int((hi - lo) // bin_ns)
    v = np.zeros(n_bins)
    ts = trades["exch_ns"]
    qty = trades["qty"]
    m = (ts >= lo) & (ts < hi) & np.isfinite(qty)
    if m.any():
        idx = ((ts[m] - lo) // bin_ns).astype(np.int64)
        np.add.at(v, idx, qty[m])
    keep = second_valid[:n_bins]
    grid = np.arange(lo, hi, bin_ns, dtype=np.int64)[:n_bins]
    return grid[keep], v[keep], int(m.sum())


def volume_summary(ds: C.Dataset, grid, vol, n_trades, sizes=None) -> pd.DataFrame:
    mean = float(vol.mean())
    sd = float(vol.std(ddof=1))
    tr = {}
    if sizes is not None and len(sizes):
        q = np.asarray(sizes, dtype=np.float64)
        q = q[np.isfinite(q) & (q > 0)]
        if q.size:
            tr = {"median_trade_size": float(np.median(q)),
                  "mean_trade_size": float(q.mean()),
                  "p99_trade_size": float(np.percentile(q, 99)),
                  "trades_per_second": float(len(q) / vol.size)}
    return pd.DataFrame([{
        "exchange": ds.exchange, "asset": ds.asset, "unit": f"{ds.unit}/s",
        "valid_seconds": int(vol.size),
        "n_trades": int(n_trades), **tr,
        "mean": mean, "median": float(np.median(vol)), "std": sd,
        "p90": float(np.percentile(vol, 90)),
        "p95": float(np.percentile(vol, 95)),
        "p99": float(np.percentile(vol, 99)),
        "max": float(vol.max()),
        "coefficient_of_variation": sd / mean if mean > 0 else np.nan,
        "fraction_zero_volume_seconds": float((vol == 0).mean()),
        "total_volume_3day": float(vol.sum()),
    }])


#: The headline volatility estimator.  All three were measured and shown to
#: agree to within 0.7% at every horizon on every dataset (test 2, and the
#: "Do the three agree?" panel), so the headline figures and the per-pair
#: summary quote **2A**, the price-change second moment of the prompt:
#:
#:     sigma_dP(tau) = sqrt( E[(m_{t+tau} - m_t)^2] / (tau * mean(m)^2) )
#:
#: 2B and 2C stay in ``volatility_by_tau.csv`` and in the four-panel diagnostic
#: figure; nothing was dropped, one was promoted.
HEADLINE_SIGMA = "sigma_price_change"
HEADLINE_LABEL = "2A"


def pair_summary(ds: C.Dataset, shape: pd.DataFrame, tau: pd.DataFrame,
                 vol: pd.DataFrame, n_levels: int,
                 daily: pd.DataFrame | None = None) -> pd.DataFrame:
    """One tidy summary table for a single exchange x asset pair.

    Long format rather than wide, because the three blocks are indexed by
    different things - a side and a level, a horizon, and nothing at all - and
    forcing them into one row would leave most cells empty.  ``level`` and
    ``tau_seconds`` are blank where they do not apply.
    """
    rows = []

    def add(metric, value, unit, description, side="", level="", tau_s=""):
        rows.append({"exchange": ds.exchange, "asset": ds.asset,
                     "feed": ds.feed, "dates": " ".join(ds.dates),
                     "metric": metric, "side": side, "level": level,
                     "tau_seconds": tau_s, "value": value, "unit": unit,
                     "description": description})

    # ---- book shape: mean displayed size at each level rank, per side ----
    for side in ("bid", "ask"):
        sub = shape[shape.side == side].sort_values("level")
        for r in sub.itertuples():
            if r.level > n_levels:
                continue
            add("mean_displayed_size", float(r.mean_size), ds.unit,
                f"mean size resting at price-level rank {r.level} on the "
                f"{side} side, over {int(r.n_states):,} book states sampled "
                f"at {C.SHAPE_SAMPLE_S:g} s",
                side=side, level=int(r.level))

    # ---- volatility: the headline estimator at each configured horizon ---
    for r in tau.itertuples():
        add("volatility_per_sqrt_s", float(getattr(r, HEADLINE_SIGMA)),
            "return per sqrt(second)",
            f"estimator {HEADLINE_LABEL} (price-change second moment) at "
            f"tau = {r.tau_seconds:g} s, from {int(r.n_returns):,} "
            f"overlapping increments; not annualised",
            tau_s=float(r.tau_seconds))

    # ---- daily volatility, for tuning a simulator ------------------------
    if daily is not None and len(daily):
        hl = f"{C.DAILY_VOL_HEADLINE_S:g}s"
        col = f"sigma_day_{hl}"
        if col in daily:
            mean_sd = float(daily[col].mean())
            add("daily_volatility", mean_sd, "log return per day",
                f"mean over the {len(daily)} evaluation days of the realized "
                f"daily volatility, sqrt of the summed squared "
                f"{C.DAILY_VOL_HEADLINE_S:g}-second log returns inside each UTC "
                f"day. No sqrt-t scaling: this is the move actually realised "
                f"per day, and is the number a simulator should reproduce")
            add("daily_volatility_pct", mean_sd * 100.0, "% per day",
                "the same figure as a percentage, which is how a daily "
                "volatility target is usually quoted")
            add("daily_volatility_min_day", float(daily[col].min()),
                "log return per day",
                f"quietest of the {len(daily)} days - the spread across days "
                f"bounds how much a single target can mean")
            add("daily_volatility_max_day", float(daily[col].max()),
                "log return per day", "busiest of the days")
        for h in C.DAILY_VOL_INTERVALS_S:
            c = f"sigma_day_{h:g}s"
            if c in daily and h != C.DAILY_VOL_HEADLINE_S:
                add(f"daily_volatility_from_{h:g}s_returns",
                    float(daily[c].mean()), "log return per day",
                    f"same estimator at a {h:g}-second sampling interval, to "
                    f"show how little the choice matters")
        if "sigma_day_from_level_std" in daily:
            lvl = float(daily["sigma_day_from_level_std"].mean())
            add("daily_volatility_from_level_std", lvl, "log return per day",
                f"NOT the recommended figure: sqrt(6) x the standard deviation "
                f"of the mid level inside each day. Simple, but it measures the "
                f"dispersion of the price about its daily mean rather than the "
                f"diffusion of returns, and the sqrt(6) holds only for a "
                f"driftless random walk. Here it reads "
                f"{lvl / mean_sd - 1:+.0%} against the measured daily "
                f"volatility, and on simulated random-walk days with the "
                f"assumption holding exactly it is biased -7% and about 10x "
                f"noisier - see logs/daily_vol_methods.txt")

        # What sqrt-t scaling from a short horizon would have given instead.
        # sigma(tau) is not flat, so the shorter the horizon the worse it is -
        # which is the reason the headline is measured rather than scaled.
        for t_s in (1.0, 30.0):
            row = tau[tau.tau_seconds == t_s]
            if len(row) and col in daily:
                scaled = float(row.sigma_price_change.iloc[0]) * np.sqrt(86400.0)
                add(f"daily_volatility_sqrt_t_from_{t_s:g}s", scaled,
                    "log return per day",
                    f"NOT the recommended figure: sigma(tau={t_s:g}s) scaled by "
                    f"sqrt(86400). Shown because it is the obvious shortcut and "
                    f"it is off by {scaled / mean_sd - 1:+.0%} against the "
                    f"measured daily volatility - sigma(tau) is not flat, so "
                    f"scaling inherits that error over five decades of time")

    # ---- trade activity --------------------------------------------------
    v = vol.iloc[0]
    add("trades_per_second", float(v["trades_per_second"]), "executions/s",
        f"executions per valid second: {int(v['n_trades']):,} executions over "
        f"{int(v['valid_seconds']):,} valid seconds")
    add("mean_volume_per_second", float(v["mean"]), f"{ds.unit}/s",
        "mean executed base volume per valid second, zero-trade seconds "
        "included")
    add("median_volume_per_second", float(v["median"]), f"{ds.unit}/s",
        "median executed base volume per valid second, zero-trade seconds "
        "included")
    add("mean_trade_size", float(v["mean_trade_size"]), ds.unit,
        "mean size of a single execution")
    add("median_trade_size", float(v["median_trade_size"]), ds.unit,
        "median size of a single execution")
    add("fraction_zero_volume_seconds",
        float(v["fraction_zero_volume_seconds"]), "share of valid seconds",
        "valid seconds in which nothing traded")
    add("total_volume", float(v["total_volume_3day"]), ds.unit,
        "total executed base volume over the three evaluation days")
    return pd.DataFrame(rows)


def volume_distribution(ds: C.Dataset, vol: np.ndarray,
                        n_bins: int = 60) -> pd.DataFrame:
    """Exact values behind the histogram and the survival curve.

    The histogram covers the seconds that traded, on the log grid the figure
    draws.  The survival column is ``P(V > x)`` over *all* valid seconds -
    including the zero-volume ones - evaluated at the same edges, so the two
    panels of the figure are both reconstructible from this one table.
    """
    pos = vol[vol > 0]
    if pos.size == 0:
        return pd.DataFrame()
    edges = np.logspace(np.log10(pos.min()), np.log10(pos.max()), n_bins + 1)
    counts, _ = np.histogram(pos, bins=edges)
    surv = np.array([(vol > e).mean() for e in edges[:-1]])
    return pd.DataFrame({
        "exchange": ds.exchange, "asset": ds.asset, "unit": f"{ds.unit}/s",
        "bin_lower": edges[:-1], "bin_upper": edges[1:],
        "seconds_in_bin": counts,
        "p_volume_gt_bin_lower": surv,
        "valid_seconds": int(vol.size),
        "zero_volume_seconds": int((vol == 0).sum()),
    })


def volume_windows(ds: C.Dataset, grid, vol, bucket: str) -> pd.DataFrame:
    idx = hour_index(grid) if bucket == "hour" else day_index(grid)
    unit_ns = 3_600_000_000_000 if bucket == "hour" else 86_400_000_000_000
    rows = []
    for u in np.unique(idx):
        m = idx == u
        v = vol[m]
        stamp = pd.Timestamp(int(u) * unit_ns, tz="UTC")
        rows.append({
            "exchange": ds.exchange, "asset": ds.asset, "unit": f"{ds.unit}/s",
            ("hour" if bucket == "hour" else "date"):
                stamp.isoformat() if bucket == "hour" else stamp.date().isoformat(),
            "valid_seconds": int(v.size),
            "mean_volume_per_s": float(v.mean()),
            "median_volume_per_s": float(np.median(v)),
            "p95_volume_per_s": float(np.percentile(v, 95)),
            "p99_volume_per_s": float(np.percentile(v, 99)),
            "total_volume": float(v.sum()),
            "fraction_zero_volume_seconds": float((v == 0).mean()),
        })
    return pd.DataFrame(rows)
