"""
Estimators shared by the six tests.

Three things recur: a cluster bootstrap over calendar days (the coarsest
dependence the sample can support, and the only honest one when shocks arrive
in bursts), a Kaplan-Meier survival curve with the number still at risk, and an
exponential-relaxation fit done without any non-linear optimiser.

The exponential fit is a one-dimensional grid search over the time constant with
an exact least-squares solve for the two linear parameters at every candidate.
That is deliberate: it cannot fall into a local minimum, it cannot depend on a
starting value, and it therefore cannot be nudged toward a published number.
"""

from __future__ import annotations

import numpy as np


# ---------------------------------------------------------------------------
# Cluster bootstrap
# ---------------------------------------------------------------------------


def day_cluster_bootstrap(stat_fn, days: np.ndarray, n_rep: int, seed: int,
                          level: float = 0.90) -> tuple[float, float, float]:
    """Point estimate and cluster-bootstrap interval, resampling whole days.

    ``stat_fn`` takes an index array into the original observations and returns
    a scalar.  Days are drawn with replacement; a day drawn twice contributes
    its observations twice, which is what keeps within-day dependence out of
    the interval.
    """
    idx_all = np.arange(len(days))
    point = float(stat_fn(idx_all))
    uniq, inverse = np.unique(days, return_inverse=True)
    by_day = [np.flatnonzero(inverse == k) for k in range(len(uniq))]
    if len(uniq) < 3:
        return point, np.nan, np.nan

    rng = np.random.default_rng(seed)
    draws = np.empty(n_rep)
    for b in range(n_rep):
        pick = rng.integers(0, len(uniq), size=len(uniq))
        sel = np.concatenate([by_day[k] for k in pick])
        try:
            draws[b] = stat_fn(sel)
        except Exception:
            draws[b] = np.nan
    draws = draws[np.isfinite(draws)]
    if draws.size < 20:
        return point, np.nan, np.nan
    a = (1.0 - level) / 2.0
    return point, float(np.quantile(draws, a)), float(np.quantile(draws, 1 - a))


def median_with_ci(values: np.ndarray, days: np.ndarray, n_rep: int, seed: int,
                   level: float = 0.90) -> tuple[float, float, float, int]:
    v = np.asarray(values, dtype=np.float64)
    ok = np.isfinite(v)
    v, d = v[ok], np.asarray(days)[ok]
    if v.size == 0:
        return np.nan, np.nan, np.nan, 0
    point, lo, hi = day_cluster_bootstrap(
        lambda ix: np.median(v[ix]), d, n_rep, seed, level)
    return point, lo, hi, int(v.size)


def mean_with_ci(values: np.ndarray, days: np.ndarray, n_rep: int, seed: int,
                 level: float = 0.90) -> tuple[float, float, float, int]:
    v = np.asarray(values, dtype=np.float64)
    ok = np.isfinite(v)
    v, d = v[ok], np.asarray(days)[ok]
    if v.size == 0:
        return np.nan, np.nan, np.nan, 0
    point, lo, hi = day_cluster_bootstrap(
        lambda ix: np.mean(v[ix]), d, n_rep, seed, level)
    return point, lo, hi, int(v.size)


# ---------------------------------------------------------------------------
# Survival
# ---------------------------------------------------------------------------


def kaplan_meier(time: np.ndarray, event: np.ndarray,
                 grid: np.ndarray | None = None) -> dict:
    """Kaplan-Meier survivor function with the number at risk on a grid.

    ``time``  observed duration (event time, or censoring time)
    ``event`` 1 if the recovery level was reached, 0 if right-censored
    """
    time = np.asarray(time, dtype=np.float64)
    event = np.asarray(event, dtype=np.int64)
    ok = np.isfinite(time) & (time >= 0)
    time, event = time[ok], event[ok]
    n = time.size
    if n == 0:
        return {"grid": np.zeros(0), "survival": np.zeros(0),
                "at_risk": np.zeros(0), "n": 0}

    order = np.argsort(time, kind="mergesort")
    time, event = time[order], event[order]
    uniq = np.unique(time[event == 1])

    surv = 1.0
    curve_t, curve_s, curve_r = [0.0], [1.0], [float(n)]
    for t in uniq:
        at_risk = int(np.sum(time >= t))
        d = int(np.sum((time == t) & (event == 1)))
        if at_risk > 0:
            surv *= (1.0 - d / at_risk)
        curve_t.append(float(t))
        curve_s.append(surv)
        curve_r.append(float(at_risk))

    curve_t = np.asarray(curve_t)
    curve_s = np.asarray(curve_s)
    curve_r = np.asarray(curve_r)
    out = {"event_times": curve_t, "event_survival": curve_s,
           "event_at_risk": curve_r, "n": n,
           "n_events": int(event.sum()), "n_censored": int((event == 0).sum())}
    if grid is not None:
        j = np.searchsorted(curve_t, grid, side="right") - 1
        out["grid"] = grid
        out["survival"] = curve_s[np.clip(j, 0, len(curve_s) - 1)]
        out["at_risk"] = np.asarray(
            [int(np.sum(time >= g)) for g in grid], dtype=np.float64)
    return out


def survival_at(km: dict, t: float) -> float:
    """S(t) read off a Kaplan-Meier fit."""
    ct, cs = km.get("event_times"), km.get("event_survival")
    if ct is None or len(ct) == 0:
        return np.nan
    j = int(np.searchsorted(ct, t, side="right") - 1)
    return float(cs[max(j, 0)])


# ---------------------------------------------------------------------------
# Exponential relaxation
# ---------------------------------------------------------------------------


def fit_exponential(tau: np.ndarray, y: np.ndarray,
                    t_grid: np.ndarray | None = None,
                    weights: np.ndarray | None = None) -> dict:
    """Least-squares fit of ``y(tau) = y_inf + A exp(-tau / T)``.

    One grid search over ``T`` with the exact weighted least-squares solution
    for ``(y_inf, A)`` at each candidate, so the result is the global optimum on
    the grid and depends on no starting value.
    """
    tau = np.asarray(tau, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    ok = np.isfinite(tau) & np.isfinite(y)
    tau, y = tau[ok], y[ok]
    w = np.ones_like(y) if weights is None else np.asarray(weights, np.float64)[ok]
    if tau.size < 4:
        return {"T": np.nan, "half_life": np.nan, "y_inf": np.nan, "A": np.nan,
                "r2": np.nan, "rmse": np.nan, "n": int(tau.size)}

    if t_grid is None:
        span = max(tau.max(), 1e-3)
        t_grid = np.exp(np.linspace(np.log(span / 5000.0), np.log(span * 5.0), 1200))

    ybar = np.average(y, weights=w)
    ss_tot = float(np.sum(w * (y - ybar) ** 2))
    best = None
    for T in t_grid:
        X = np.column_stack([np.ones_like(tau), np.exp(-tau / T)])
        WX = X * w[:, None]
        try:
            beta = np.linalg.solve(X.T @ WX, WX.T @ y)
        except np.linalg.LinAlgError:
            continue
        resid = y - X @ beta
        sse = float(np.sum(w * resid ** 2))
        if best is None or sse < best[0]:
            best = (sse, T, beta)
    if best is None:
        return {"T": np.nan, "half_life": np.nan, "y_inf": np.nan, "A": np.nan,
                "r2": np.nan, "rmse": np.nan, "n": int(tau.size)}

    sse, T, beta = best
    at_edge = bool(T <= t_grid[0] * 1.001 or T >= t_grid[-1] * 0.999)
    return {
        "T": float(T),
        "half_life": float(T * np.log(2.0)),
        "y_inf": float(beta[0]),
        "A": float(beta[1]),
        "r2": 1.0 - sse / ss_tot if ss_tot > 0 else np.nan,
        "rmse": float(np.sqrt(sse / len(y))),
        "n": int(tau.size),
        "T_at_grid_edge": at_edge,
    }


def first_crossing(x: np.ndarray, y: np.ndarray, level: float,
                   rising: bool = True) -> float:
    """First ``x`` at which ``y`` crosses ``level``, linearly interpolated."""
    x = np.asarray(x, np.float64)
    y = np.asarray(y, np.float64)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if x.size < 2:
        return np.nan
    hit = (y >= level) if rising else (y <= level)
    if not hit.any():
        return np.nan
    k = int(np.argmax(hit))
    if k == 0:
        return float(x[0])
    x0, x1, y0, y1 = x[k - 1], x[k], y[k - 1], y[k]
    if y1 == y0:
        return float(x1)
    return float(x0 + (level - y0) * (x1 - x0) / (y1 - y0))


def quantile_band(mat: np.ndarray, qs=(0.25, 0.50, 0.75)) -> np.ndarray:
    """Column-wise quantiles of a (n_event, n_horizon) matrix, NaNs ignored."""
    with np.errstate(invalid="ignore"):
        return np.nanquantile(mat, qs, axis=0)
