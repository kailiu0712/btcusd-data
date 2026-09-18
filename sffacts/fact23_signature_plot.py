"""
Stylized fact 23 (P1) - mid-price volatility and the signature plot.

Source
    Santa Fe zero-intelligence validation, topic (iii): *the volatility and
    signature plot of the mid-price*.  The signature plot is the standard
    diagnostic for whether a price series is diffusive at a given timescale
    (Bouchaud, Bonart, Donier and Gould, 2018, and the literature it draws on).

Empirical claim, and what this market actually does
    Define

        D(tau) = Var[ m(t + tau) - m(t) ] / tau

    For an exact random walk D is flat in tau.  The textbook equity signature
    plot is *not* flat: bid-ask bounce adds variance that does not compound, so
    D is elevated at short lag and **falls** toward a plateau.

    **Kraken BTC/USD does the opposite, and that is the result.**  D rises
    monotonically, from about half the plateau at 100 ms to the plateau near
    two minutes.  The reason is the tick.  Bounce needs a tick that is coarse
    relative to volatility; Kraken's 0.1 USD tick is 0.0154 bps against a
    one-second volatility of roughly 0.37 bps - about 24 ticks - so there is
    almost no bounce to create excess short-horizon variance.  What is left is
    mild persistence: ``fact18`` measures H = 0.56, and since
    D = sigma^2 / tau ~ tau^(2H-1), any H above 0.5 makes D rise.

    So the short-lag shape here is a signature of *order-flow persistence*, the
    same property facts 10 and 11 measure, rather than of quote discreteness.

Why it matters for the simulator
    Two distinct calibration targets come out of one picture.  The **plateau**
    is the volatility scale that impact is quoted in - get it wrong and every
    cost in sigma units is wrong by the same factor.  The **shape** is a
    falsification test: a zero-intelligence book with Poisson flow produces
    H = 0.5 and a flat D.  A simulator that reproduces the plateau but flattens
    the rise has no persistence in its order flow, and will make sub-second
    execution look more predictable than it is.

    The lag at which D flattens is the horizon beyond which sqrt(t) scaling is
    safe - measured here at roughly 25-40 s, which is well beyond the timescale
    a single liquidation slice lives on.

Relation to facts 11 and 18
    ``fact11_diffusion`` reports Lo-MacKinlay variance ratios - the same
    question at a handful of horizons, expressed as a level against a null.
    ``fact18_return_scaling`` fits a single Hurst slope to sigma(tau).  This
    module plots the object those two summarise, without fitting anything, so
    the shape is visible rather than compressed into one number.  All three use
    the same 100 ms daily grid, so they are directly comparable.

Convention notes
    * The grid is rebuilt per UTC day and increments never cross a day
      boundary, so an overnight gap cannot masquerade as a large return.
    * Increments overlap, so ``n`` overstates the independent sample size at
      long lags.  Error bands are indicative, not inferential.
    * Volatility is reported in basis points, and D in bps^2 per second, so the
      plateau reads directly as a variance rate.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import fits
from sfcore import plotting as pl

from .fact18_return_scaling import _daily_grid

FACT = "fact23"
FACT_ID = 23
PRIORITY = "P1"
TITLE = "Mid-price volatility and signature plot"

#: Same grid as facts 11 and 18, so the three are comparable.
GRID_S = 0.1

#: Lag range, seconds.  Wider than fact 18 at both ends: the short end is where
#: the bounce lives, the long end is where the plateau has to be visible.
LAG_MIN_S, LAG_MAX_S, N_LAGS = 0.1, 300.0, 40

#: Horizons quoted in the summary table.
REPORT_TAUS_S = (1.0, 10.0, 60.0, 300.0)

#: Lags at or above this are averaged to define the diffusive plateau.
PLATEAU_MIN_S = 60.0


def measure(rd) -> dict:
    quotes = rd.quotes
    log_price, starts = _daily_grid(quotes["recv_ns"].to_numpy(np.int64),
                                    rd.q_mid, GRID_S)
    if log_price.size < 1000:
        return {"table": pd.DataFrame(), "plateau": np.nan}

    lags = np.unique(np.round(
        np.logspace(np.log10(LAG_MIN_S), np.log10(LAG_MAX_S), N_LAGS) / GRID_S
    ).astype(np.int64))
    lags = lags[lags >= 1]
    table = fits.volatility_scaling(log_price, lags, segment_starts=starts)
    if table.empty:
        return {"table": table, "plateau": np.nan}

    table["tau_s"] = table["lag_steps"] * GRID_S
    table["sigma_bps"] = table["sigma"] * 1e4
    table["sem_bps"] = table["sem_iid"] * 1e4
    # Signature plot: variance per unit time.  Flat means diffusive.
    table["D_bps2_per_s"] = table["sigma_bps"] ** 2 / table["tau_s"]
    table["sigma_per_sqrt_s"] = table["sigma_bps"] / np.sqrt(table["tau_s"])

    tail = table.loc[table["tau_s"] >= PLATEAU_MIN_S, "D_bps2_per_s"]
    plateau = float(tail.mean()) if len(tail) else np.nan
    table["D_relative_to_plateau"] = table["D_bps2_per_s"] / plateau

    short = table.loc[table["tau_s"] <= 0.5, "D_bps2_per_s"]
    return {
        "table": table,
        "plateau": plateau,
        "bounce_ratio": float(short.mean() / plateau) if len(short) and plateau else np.nan,
        "flattens_at_s": _flatten_lag(table, plateau),
    }


def _flatten_lag(table: pd.DataFrame, plateau: float, tol: float = 1.10) -> float:
    """Shortest lag from which D stays within ``tol`` of the plateau."""
    if not np.isfinite(plateau) or plateau <= 0:
        return np.nan
    t = table.sort_values("tau_s")
    rel = (t["D_bps2_per_s"] / plateau).to_numpy()
    tau = t["tau_s"].to_numpy()
    ok = np.abs(rel - 1.0) <= (tol - 1.0)
    for i in range(len(ok)):
        if ok[i:].all():
            return float(tau[i])
    return np.nan


def _summary_row(name, rd, res) -> dict:
    t = res["table"]
    row = {"regime": name, "label": rd.label,
           "plateau_D_bps2_per_s": res["plateau"],
           "plateau_sigma_bps_per_sqrt_s": (np.sqrt(res["plateau"])
                                            if np.isfinite(res["plateau"]) else np.nan),
           "short_lag_over_plateau": res["bounce_ratio"],
           "diffusive_from_s": res["flattens_at_s"]}
    for tau in REPORT_TAUS_S:
        if t.empty:
            row[f"sigma_bps_{tau:g}s"] = np.nan
            continue
        k = (t["tau_s"] - tau).abs().idxmin()
        row[f"sigma_bps_{tau:g}s"] = float(t.loc[k, "sigma_bps"])
    return row


# ---------------------------------------------------------------------------


def run(ctx) -> dict:
    pl.apply_style()
    metrics: list[dict] = []
    summary_rows: list[dict] = []
    measured: dict[str, dict] = {}

    for name, rd in ctx.each():
        res = measure(rd)
        if res["table"].empty:
            continue
        measured[name] = res
        ctx.out.save_table(
            res["table"][["tau_s", "sigma_bps", "sem_bps", "D_bps2_per_s",
                          "D_relative_to_plateau", "sigma_per_sqrt_s", "n"]],
            FACT, "signature_plot", name,
            caption=f"Mid-price volatility and signature plot - {rd.label}")

        t = res["table"]
        fig, axes = pl.new_figure(1, 2, width=5.6, height=4.2)

        ax = axes[0]
        ax.plot(t["tau_s"], t["D_bps2_per_s"], "o-", ms=4, lw=1.6, color=rd.color)
        if np.isfinite(res["plateau"]):
            ax.axhline(res["plateau"], **pl.REFERENCE_KW)
            ax.text(t["tau_s"].max(), res["plateau"] * 1.04,
                    f"plateau {res['plateau']:.3g}", ha="right", fontsize=8,
                    color="#4B5563")
        ax.set_xscale("log")
        pl.finish(ax, title="Signature plot  D(tau) = Var/tau",
                  xlabel="tau (seconds, log)", ylabel="bps$^2$ per second",
                  note="Flat means diffusive. Here D *rises* to the plateau - "
                       "the opposite of the equity bid-ask-bounce signature - "
                       "because the tick is far too fine to bounce and order "
                       "flow is persistent (H > 0.5). Dashed line is the mean "
                       f"over tau >= {PLATEAU_MIN_S:g} s.")

        ax = axes[1]
        ax.errorbar(t["tau_s"], t["sigma_bps"], yerr=t["sem_bps"], fmt="o",
                    ms=4, lw=1.2, capsize=2, color=rd.color,
                    label=r"$\sigma(\tau)$")
        anchor = t.loc[(t["tau_s"] - LAG_MAX_S).abs().idxmin()]
        grid = np.logspace(np.log10(t["tau_s"].min()), np.log10(t["tau_s"].max()), 80)
        ax.plot(grid, anchor["sigma_bps"] * np.sqrt(grid / anchor["tau_s"]),
                **pl.REFERENCE_KW, label=r"$\sqrt{\tau}$ (diffusive)")
        ax.set_xscale("log")
        ax.set_yscale("log")
        pl.finish(ax, title="Mid-price volatility", xlabel="tau (seconds, log)",
                  ylabel="sigma (bps, log)", legend=True,
                  note="Reference anchored at the longest lag. The points sit "
                       "below it at short tau, i.e. sigma grows faster than "
                       "sqrt(tau): the same persistence the left panel shows, "
                       "seen as a slope rather than a level.")

        fig.suptitle(f"Fact 23 - mid-price volatility and signature plot, {rd.label}",
                     x=0.01, ha="left", fontsize=12, fontweight="semibold")
        pl.layout(fig)
        ctx.out.save_figure(fig, FACT, "signature_plot", name,
                            caption=f"Volatility and signature plot - {rd.label}")
        row = _summary_row(name, rd, res)
        summary_rows.append(row)
        metrics += [
            {"regime": name, "metric": "volatility plateau (bps per sqrt(s))",
             "value": row["plateau_sigma_bps_per_sqrt_s"],
             "detail": f"mean of D(tau) over tau >= {PLATEAU_MIN_S:g} s"},
            {"regime": name, "metric": "short-lag D / plateau",
             "value": row["short_lag_over_plateau"],
             "detail": "bid-ask bounce: excess variance that does not compound"},
            {"regime": name, "metric": "diffusive from (s)",
             "value": row["diffusive_from_s"],
             "detail": "shortest lag from which D stays within 10% of plateau"},
            {"regime": name, "metric": "sigma at 1 s (bps)",
             "value": row["sigma_bps_1s"], "detail": ""},
            {"regime": name, "metric": "sigma at 60 s (bps)",
             "value": row["sigma_bps_60s"], "detail": ""},
        ]

    if len(measured) > 1:
        fig, axes = pl.new_figure(1, 2, width=5.6, height=4.2)
        for n, res in measured.items():
            t, rd = res["table"], ctx.regimes[n]
            axes[0].plot(t["tau_s"], t["D_relative_to_plateau"], "o-", ms=4,
                         lw=1.7, color=rd.color, label=rd.label)
            axes[1].plot(t["tau_s"], t["sigma_bps"], "o-", ms=4, lw=1.7,
                         color=rd.color, label=rd.label)
        axes[0].axhline(1.0, **pl.REFERENCE_KW)
        axes[0].set_xscale("log")
        pl.finish(axes[0], title="Signature plot, normalised to each plateau",
                  xlabel="tau (seconds, log)", ylabel="D(tau) / plateau",
                  legend=True,
                  note="Normalising removes the volatility level, so what is "
                       "left is the shape - how far below the plateau each "
                       "regime starts, and where it becomes diffusive.")
        axes[1].set_xscale("log")
        axes[1].set_yscale("log")
        pl.finish(axes[1], title="Mid-price volatility by regime",
                  xlabel="tau (seconds, log)", ylabel="sigma (bps, log)",
                  legend=True,
                  note="Levels, not shapes: the vertical offset is the "
                       "volatility difference between regimes.")
        fig.suptitle("Fact 23 - volatility and signature plot by regime", x=0.01,
                     ha="left", fontsize=12, fontweight="semibold")
        pl.layout(fig)
        ctx.out.save_figure(fig, FACT, "signature_plot", "comparison",
                            caption="Volatility and signature plot across regimes")

    ctx.out.save_table(pd.DataFrame(summary_rows), FACT, "volatility_summary",
                       "comparison",
                       caption="Volatility plateau and diffusive horizon, by regime")
    return {
        "fact": FACT, "id": FACT_ID, "priority": PRIORITY, "title": TITLE,
        "metrics": metrics,
        "literature": "Santa Fe zero-intelligence validation topic (iii): the "
                      "volatility and signature plot of the mid-price. A flat "
                      "D(tau) is the random-walk null. This market rises to the "
                      "plateau rather than falling to it - no bid-ask bounce at "
                      "a 0.0154 bps tick, and H = 0.56 persistence instead.",
    }
