"""Figure generation for the L3 event-time report."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import config

plt.style.use("seaborn-v0_8-whitegrid")


def plot_overview(trades_df: pd.DataFrame, output_dir: Path) -> None:
    if trades_df.empty:
        return
    plot_df = trades_df.iloc[:: max(1, len(trades_df) // 4000)].copy()
    fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True, constrained_layout=True)
    axes[0].plot(plot_df["dt"], plot_df["trade_price"], color="#0b3954", lw=1.2)
    axes[0].set_ylabel("Trade price (USD)")
    axes[0].set_title("L3 Trade Stream Overview")

    rolling = trades_df["trade_notional"].rolling(100, min_periods=25).sum()
    axes[1].plot(trades_df["dt"], rolling, color="#c81d25", lw=1.0)
    axes[1].set_ylabel("Rolling 100-trade notional (USD)")
    axes[1].set_xlabel("Time (UTC)")
    fig.savefig(output_dir / "overview_timeseries.png", dpi=180)
    plt.close(fig)


def plot_signal_comparison(comparison_df: pd.DataFrame, output_dir: Path) -> None:
    if comparison_df.empty:
        return
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    axes[0].plot(comparison_df["Horizon"], comparison_df["TFI corr"], marker="o", label="TFI", color="#5f0f40")
    axes[0].plot(comparison_df["Horizon"], comparison_df["POFI corr"], marker="s", label="POFI", color="#0f4c5c")
    axes[0].axhline(0.0, color="black", lw=0.8)
    axes[0].set_ylabel("Correlation")
    axes[0].set_title("Correlation with Future Trade Return")
    axes[0].legend()

    axes[1].plot(comparison_df["Horizon"], comparison_df["TFI dir acc"], marker="o", label="TFI", color="#5f0f40")
    axes[1].plot(comparison_df["Horizon"], comparison_df["POFI dir acc"], marker="s", label="POFI", color="#0f4c5c")
    axes[1].axhline(50.0, color="black", lw=0.8, ls="--")
    axes[1].set_ylabel("Percent correct")
    axes[1].set_title("Directional Accuracy")
    axes[1].legend()
    fig.savefig(output_dir / "signal_comparison.png", dpi=180)
    plt.close(fig)


def plot_signal_deciles(tfi_deciles: pd.DataFrame, pofi_deciles: pd.DataFrame, output_dir: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    if not tfi_deciles.empty:
        axes[0].bar(tfi_deciles["decile"], tfi_deciles["future_ret_bps"], color="#5f0f40")
        axes[0].set_title(f"Future Return by TFI Decile ({config.DECILE_HORIZON_TRADES} trades)")
        axes[0].set_xlabel("TFI decile")
        axes[0].set_ylabel("Mean future return (bps)")
    if not pofi_deciles.empty:
        axes[1].bar(pofi_deciles["decile"], pofi_deciles["future_ret_bps"], color="#0f4c5c")
        axes[1].set_title(f"Future Return by POFI Decile ({config.DECILE_HORIZON_TRADES} trades)")
        axes[1].set_xlabel("POFI decile")
        axes[1].set_ylabel("Mean future return (bps)")
    fig.savefig(output_dir / "signal_deciles.png", dpi=180)
    plt.close(fig)


def plot_obi_value_curve(obi_value_df: pd.DataFrame, output_dir: Path) -> None:
    if obi_value_df.empty:
        return
    fig, ax = plt.subplots(figsize=(10, 5), constrained_layout=True)
    ax.plot(obi_value_df["bid_share_mean"], obi_value_df["future_ret_bps"], marker="o", color="#1d3557", lw=1.8)
    ax.axhline(0.0, color="black", lw=0.8)
    ax.set_title(f"Visible Top-of-Book OBI vs Future Return ({config.OBI_VALUE_PLOT_HORIZON_TRADES} trades)")
    ax.set_xlabel("Visible bid share = bid size / (bid size + ask size)")
    ax.set_ylabel("Mean future return (bps)")
    for row in obi_value_df.itertuples(index=False):
        ax.annotate(
            f"{int(row.count)}",
            (row.bid_share_mean, row.future_ret_bps),
            textcoords="offset points",
            xytext=(0, 6),
            ha="center",
            fontsize=8,
        )
    fig.savefig(output_dir / "obi_value_curve.png", dpi=180)
    plt.close(fig)


def plot_comovement(
    tfi_comovement: dict[str, dict[str, float]],
    pofi_comovement: dict[str, dict[str, float]],
    output_dir: Path,
) -> None:
    if not tfi_comovement and not pofi_comovement:
        return
    tfi_df = pd.DataFrame(tfi_comovement).T.reset_index().rename(columns={"index": "horizon"})
    pofi_df = pd.DataFrame(pofi_comovement).T.reset_index().rename(columns={"index": "horizon"})
    fig, ax = plt.subplots(figsize=(10, 4.8), constrained_layout=True)
    if not tfi_df.empty:
        ax.plot(tfi_df["horizon"], tfi_df["corr"], marker="o", label="TFI", color="#5f0f40")
    if not pofi_df.empty:
        ax.plot(pofi_df["horizon"], pofi_df["corr"], marker="s", label="POFI", color="#0f4c5c")
    ax.axhline(0.0, color="black", lw=0.8)
    ax.set_title("Contemporaneous Co-movement with Trailing Return")
    ax.set_ylabel("Correlation")
    ax.legend()
    fig.savefig(output_dir / "signal_comovement.png", dpi=180)
    plt.close(fig)


def plot_return_autocorr(return_autocorr: pd.DataFrame, output_dir: Path) -> None:
    if return_autocorr.empty:
        return
    fig, ax = plt.subplots(figsize=(10, 4.8), constrained_layout=True)
    ax.plot(return_autocorr["horizon_trades"], return_autocorr["autocorr"], marker="o", color="#2a9d8f")
    ax.axhline(0.0, color="black", lw=0.8)
    ax.set_xscale("log")
    ax.set_xlabel("Return horizon (trades)")
    ax.set_ylabel("Lag-1 autocorrelation")
    ax.set_title("Trade-Clock Return Autocorrelation")
    fig.savefig(output_dir / "return_autocorr.png", dpi=180)
    plt.close(fig)


def plot_trade_impact(trade_impact_df: pd.DataFrame, output_dir: Path) -> None:
    if trade_impact_df.empty or "size_decile" not in trade_impact_df:
        return
    impact = trade_impact_df.groupby("size_decile").agg(mean_notional=("trade_notional", "mean")).reset_index()
    fig, ax = plt.subplots(figsize=(10, 5), constrained_layout=True)
    colors = ["#e36414", "#6f1d1b", "#4361ee"]
    for idx, horizon in enumerate(config.TRADE_IMPACT_HORIZONS):
        series = trade_impact_df.groupby("size_decile")[f"signed_impact_bps_{horizon}tr"].mean().to_numpy()
        impact[f"impact_{horizon}tr"] = series
        ax.plot(
            impact["mean_notional"],
            impact[f"impact_{horizon}tr"],
            marker="o" if idx % 2 == 0 else "s",
            label=f"{horizon}-trade impact",
            color=colors[idx % len(colors)],
        )
    ax.set_xscale("log")
    ax.set_xlabel("Average trade notional in decile (USD, log scale)")
    ax.set_ylabel("Signed future move (bps)")
    ax.set_title("Trade Impact vs Trade Size")
    ax.legend()
    fig.savefig(output_dir / "trade_impact.png", dpi=180)
    plt.close(fig)


def plot_feed_quality(
    raw_action_counts: dict[str, int],
    effective_action_counts: dict[str, int],
    completed_orders_df: pd.DataFrame,
    output_dir: Path,
) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    labels = ["snapshot", "add", "modify", "delete", "trade"]
    raw_vals = [raw_action_counts.get(label, 0) for label in labels]
    eff_vals = [effective_action_counts.get(label, 0) for label in labels]
    x = np.arange(len(labels))
    axes[0].bar(x - 0.2, raw_vals, width=0.4, label="Raw rows", color="#adb5bd")
    axes[0].bar(x + 0.2, eff_vals, width=0.4, label="Effective updates", color="#0f4c5c")
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(labels, rotation=20)
    axes[0].set_title("Raw vs Effective Message Counts")
    axes[0].legend()

    if not completed_orders_df.empty:
        lifetimes = completed_orders_df["lifetime_updates"].clip(upper=completed_orders_df["lifetime_updates"].quantile(0.99))
        axes[1].hist(lifetimes, bins=40, color="#5f0f40", edgecolor="white")
        axes[1].set_title("Observed Visible Order Lifetimes")
        axes[1].set_xlabel("Lifetime (effective updates)")
        axes[1].set_ylabel("Count")
        axes[1].set_yscale("log")
    fig.savefig(output_dir / "feed_quality.png", dpi=180)
    plt.close(fig)


def plot_snapshot_spread(snapshots_df: pd.DataFrame, output_dir: Path) -> None:
    if snapshots_df.empty:
        return
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    axes[0].plot(snapshots_df["dt"], snapshots_df["spread_bps"], marker="o", color="#2d6a4f")
    axes[0].set_title("Clean Snapshot Spread by Refresh Block")
    axes[0].set_ylabel("Spread (bps)")
    axes[0].tick_params(axis="x", rotation=45)

    axes[1].bar(snapshots_df["snapshot_block"], snapshots_df["rows"], color="#40916c")
    axes[1].set_title("Rows per Snapshot Refresh Block")
    axes[1].set_xlabel("Snapshot block")
    axes[1].set_ylabel("Order rows")
    fig.savefig(output_dir / "snapshot_spread.png", dpi=180)
    plt.close(fig)
