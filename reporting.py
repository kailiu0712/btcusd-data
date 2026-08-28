"""Table and macro writers for the L3 event-time report."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

import config
from utils import format_ts, latex_escape, trade_horizon_label


def write_latex_table(df: pd.DataFrame, path: Path, caption: str, label: str) -> None:
    table = df.copy()
    columns = list(table.columns)
    aligns = "l" + "r" * (len(columns) - 1)
    lines = [
        "\\begin{table}[H]",
        "\\centering",
        f"\\caption{{{latex_escape(caption)}}}",
        f"\\label{{{label}}}",
        f"\\begin{{tabular}}{{{aligns}}}",
        "\\toprule",
        " & ".join(latex_escape(col) for col in columns) + " \\\\",
        "\\midrule",
    ]
    for row in table.itertuples(index=False, name=None):
        lines.append(" & ".join(latex_escape(value) for value in row) + " \\\\")
    lines.extend(["\\bottomrule", "\\end{tabular}", "\\end{table}", ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def write_report_macros(path: Path, macro_values: dict[str, str]) -> None:
    lines = [f"\\newcommand{{\\{key}}}{{{value}}}" for key, value in macro_values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_tables_and_macros(
    output_dir: Path,
    trades_df: pd.DataFrame,
    snapshots_df: pd.DataFrame,
    completed_orders_df: pd.DataFrame,
    raw_action_counts: Counter[str],
    effective_action_counts: Counter[str],
    issue_counts: Counter[str],
    total_rows: int,
    effective_update_count: int,
    trade_count: int,
    snapshot_block_count: int,
    peak_active_orders: int,
    min_exchange_ts: pd.Timestamp | None,
    max_exchange_ts: pd.Timestamp | None,
    exchange_reversal_count: int,
    event_reversal_count: int,
    tfi_metrics: dict[str, dict[str, float]],
    pofi_metrics: dict[str, dict[str, float]],
    tfi_deciles: pd.DataFrame,
    pofi_deciles: pd.DataFrame,
    comparison_df: pd.DataFrame,
    tfi_comovement: dict[str, dict[str, float]],
    pofi_comovement: dict[str, dict[str, float]],
    return_autocorr: pd.DataFrame,
    trade_impact_df: pd.DataFrame,
    stress_events: pd.DataFrame,
) -> dict[str, str]:
    coverage_hours = (
        (max_exchange_ts - min_exchange_ts).total_seconds() / 3600.0
        if min_exchange_ts is not None and max_exchange_ts is not None
        else np.nan
    )
    noop_upserts = issue_counts.get("idempotent_upserts", 0)
    raw_upserts = raw_action_counts.get("add", 0) + raw_action_counts.get("modify", 0)
    noop_share = (noop_upserts / raw_upserts * 100) if raw_upserts else np.nan
    explicit_delete_coverage = (
        len(completed_orders_df) / (len(completed_orders_df) + issue_counts.get("snapshot_censored_orders", 0) + issue_counts.get("final_censored_orders", 0)) * 100
        if len(completed_orders_df) + issue_counts.get("snapshot_censored_orders", 0) + issue_counts.get("final_censored_orders", 0) > 0
        else np.nan
    )

    summary_df = pd.DataFrame(
        [
            ("Coverage", f"{format_ts(min_exchange_ts)} to {format_ts(max_exchange_ts)}"),
            ("Duration (hours)", f"{coverage_hours:.2f}" if pd.notna(coverage_hours) else "n/a"),
            ("Total rows", f"{total_rows:,}"),
            ("Trade rows", f"{trade_count:,}"),
            ("Raw add / modify / delete", f"{raw_action_counts.get('add', 0):,} / {raw_action_counts.get('modify', 0):,} / {raw_action_counts.get('delete', 0):,}"),
            ("Effective visible updates", f"{effective_update_count:,}"),
            ("Snapshot refresh blocks", f"{snapshot_block_count:,}"),
            ("Peak visible active orders", f"{peak_active_orders:,}"),
            ("Exchange-timestamp reversals", f"{exchange_reversal_count:,}"),
            ("Event-timestamp reversals", f"{event_reversal_count:,}"),
            ("Idempotent add/modify share", f"{noop_share:.2f}%" if pd.notna(noop_share) else "n/a"),
            ("Orphan deletes", f"{issue_counts.get('orphan_deletes', 0):,}"),
            ("Observed explicit-delete coverage", f"{explicit_delete_coverage:.2f}%" if pd.notna(explicit_delete_coverage) else "n/a"),
        ],
        columns=["Metric", "Value"],
    )
    write_latex_table(summary_df, output_dir / "summary_table.tex", "Dataset integrity and row-order-safe analysis summary.", "tab:l3-summary")

    snapshot_table = snapshots_df[["snapshot_block", "dt", "rows", "spread_bps"]].copy() if not snapshots_df.empty else pd.DataFrame()
    if not snapshot_table.empty:
        snapshot_table["dt"] = snapshot_table["dt"].dt.strftime("%Y-%m-%d %H:%M:%S")
        snapshot_table["spread_bps"] = snapshot_table["spread_bps"].map(lambda x: f"{x:.3f}" if pd.notna(x) else "n/a")
        write_latex_table(
            snapshot_table,
            output_dir / "snapshot_table.tex",
            "Clean visible-book snapshot refresh blocks.",
            "tab:l3-snapshots",
        )

    predictive_rows = []
    for horizon in config.TRADE_HORIZONS:
        key = trade_horizon_label(horizon)
        tfi = tfi_metrics.get(key, {})
        pofi = pofi_metrics.get(key, {})
        predictive_rows.append(
            {
                "Horizon": key,
                "TFI corr": f"{tfi.get('corr', np.nan):.3f}" if pd.notna(tfi.get("corr", np.nan)) else "n/a",
                "POFI corr": f"{pofi.get('corr', np.nan):.3f}" if pd.notna(pofi.get("corr", np.nan)) else "n/a",
                "TFI dir acc": f"{tfi.get('directional_accuracy', np.nan) * 100:.2f}%" if pd.notna(tfi.get("directional_accuracy", np.nan)) else "n/a",
                "POFI dir acc": f"{pofi.get('directional_accuracy', np.nan) * 100:.2f}%" if pd.notna(pofi.get("directional_accuracy", np.nan)) else "n/a",
                "TFI coverage": f"{tfi.get('coverage_pct', np.nan):.2f}%" if pd.notna(tfi.get("coverage_pct", np.nan)) else "n/a",
                "POFI coverage": f"{pofi.get('coverage_pct', np.nan):.2f}%" if pd.notna(pofi.get("coverage_pct", np.nan)) else "n/a",
            }
        )
    write_latex_table(
        pd.DataFrame(predictive_rows),
        output_dir / "predictive_table.tex",
        "Head-to-head predictive diagnostics for trade flow imbalance (TFI) and passive order-flow imbalance (POFI).",
        "tab:l3-predictive",
    )

    if not tfi_deciles.empty:
        write_latex_table(
            tfi_deciles.round(3),
            output_dir / "tfi_deciles_table.tex",
            f"Future trade return by TFI decile at the {config.DECILE_HORIZON_TRADES}-trade horizon.",
            "tab:l3-tfi-deciles",
        )
    if not pofi_deciles.empty:
        write_latex_table(
            pofi_deciles.round(3),
            output_dir / "pofi_deciles_table.tex",
            f"Future trade return by POFI decile at the {config.DECILE_HORIZON_TRADES}-trade horizon.",
            "tab:l3-pofi-deciles",
        )

    comovement_rows = []
    for horizon in config.TRADE_HORIZONS:
        key = trade_horizon_label(horizon)
        tfi = tfi_comovement.get(key, {})
        pofi = pofi_comovement.get(key, {})
        comovement_rows.append(
            {
                "Horizon": key,
                "TFI corr": f"{tfi.get('corr', np.nan):.3f}" if pd.notna(tfi.get("corr", np.nan)) else "n/a",
                "POFI corr": f"{pofi.get('corr', np.nan):.3f}" if pd.notna(pofi.get("corr", np.nan)) else "n/a",
                "TFI N": f"{tfi.get('n_obs', 0):,}",
                "POFI N": f"{pofi.get('n_obs', 0):,}",
            }
        )
    write_latex_table(
        pd.DataFrame(comovement_rows),
        output_dir / "comovement_table.tex",
        "Contemporaneous co-movement of TFI and POFI with the trailing trade return.",
        "tab:l3-comovement",
    )

    if not return_autocorr.empty:
        autocorr_table = return_autocorr.copy()
        autocorr_table["autocorr"] = autocorr_table["autocorr"].map(lambda x: f"{x:.3f}")
        write_latex_table(
            autocorr_table[["horizon_label", "autocorr"]],
            output_dir / "return_autocorr_table.tex",
            "Lag-1 autocorrelation of trade-clock returns.",
            "tab:l3-return-autocorr",
        )

    if not completed_orders_df.empty:
        lifetime_table = pd.DataFrame(
            [
                ("Completed visible orders", f"{len(completed_orders_df):,}"),
                ("Median lifetime (updates)", f"{completed_orders_df['lifetime_updates'].median():.1f}"),
                ("Median lifetime (trades)", f"{completed_orders_df['lifetime_trades'].median():.1f}"),
                ("90th pct lifetime (updates)", f"{completed_orders_df['lifetime_updates'].quantile(0.9):.1f}"),
                ("Mean modified-count before delete", f"{completed_orders_df['modified_count'].mean():.2f}"),
                ("Median birth size (BTC)", f"{completed_orders_df['birth_qty'].median():.6f}"),
            ],
            columns=["Metric", "Value"],
        )
        write_latex_table(
            lifetime_table,
            output_dir / "lifetime_table.tex",
            "Observed visible-order lifetime statistics for orders that end with explicit delete rows.",
            "tab:l3-lifetimes",
        )

    if not trade_impact_df.empty and "size_decile" in trade_impact_df:
        impact_agg: dict[str, tuple[str, str]] = {"mean_trade_notional_usd": ("trade_notional", "mean")}
        for horizon in config.TRADE_IMPACT_HORIZONS:
            impact_agg[f"impact_{horizon}tr_bps"] = (f"signed_impact_bps_{horizon}tr", "mean")
        impact_table = (
            trade_impact_df.groupby("size_decile").agg(**impact_agg).reset_index().rename(columns={"size_decile": "Decile"})
        )
        write_latex_table(
            impact_table.round(3),
            output_dir / "trade_impact_table.tex",
            "Signed trade impact by trade-size decile over fixed trade-count horizons.",
            "tab:l3-trade-impact",
        )

    if not stress_events.empty:
        stress_table = stress_events.copy()
        for column in stress_table.columns:
            if stress_table[column].dtype.kind in "f":
                stress_table[column] = stress_table[column].map(lambda x: f"{x:.3f}")
        write_latex_table(
            stress_table,
            output_dir / "stress_events_table.tex",
            f"Largest absolute {config.STRESS_HORIZON_TRADES}-trade returns.",
            "tab:l3-stress",
        )

    primary = trade_horizon_label(config.TRADE_HORIZONS[0])
    secondary = trade_horizon_label(config.TRADE_HORIZONS[1])
    long_h = trade_horizon_label(config.TRADE_HORIZONS[-1])
    snapshot_median_spread = float(snapshots_df["spread_bps"].median()) if not snapshots_df.empty else np.nan
    return {
        "DatasetStartUTC": latex_escape(format_ts(min_exchange_ts)),
        "DatasetEndUTC": latex_escape(format_ts(max_exchange_ts)),
        "DatasetHours": f"{coverage_hours:.2f}" if pd.notna(coverage_hours) else "n/a",
        "TotalRows": f"{total_rows:,}",
        "TradeCount": f"{trade_count:,}",
        "EffectiveUpdateCount": f"{effective_update_count:,}",
        "SnapshotBlockCount": f"{snapshot_block_count:,}",
        "ExchangeBacksteps": f"{exchange_reversal_count:,}",
        "EventBacksteps": f"{event_reversal_count:,}",
        "NoopUpsertShare": f"{noop_share:.2f}\\%" if pd.notna(noop_share) else "n/a",
        "ExplicitDeleteCoverage": f"{explicit_delete_coverage:.2f}\\%" if pd.notna(explicit_delete_coverage) else "n/a",
        "MedianSnapshotSpreadBps": f"{snapshot_median_spread:.3f}" if pd.notna(snapshot_median_spread) else "n/a",
        "PrimaryTradeHorizon": f"{config.TRADE_HORIZONS[0]:,}",
        "SecondaryTradeHorizon": f"{config.TRADE_HORIZONS[1]:,}",
        "LongTradeHorizon": f"{config.TRADE_HORIZONS[-1]:,}",
        "TFICorrPrimary": f"{tfi_metrics.get(primary, {}).get('corr', np.nan):.3f}"
        if pd.notna(tfi_metrics.get(primary, {}).get("corr", np.nan))
        else "n/a",
        "POFICorrPrimary": f"{pofi_metrics.get(primary, {}).get('corr', np.nan):.3f}"
        if pd.notna(pofi_metrics.get(primary, {}).get("corr", np.nan))
        else "n/a",
        "TFIDirAccPrimary": f"{tfi_metrics.get(primary, {}).get('directional_accuracy', np.nan) * 100:.2f}\\%"
        if pd.notna(tfi_metrics.get(primary, {}).get("directional_accuracy", np.nan))
        else "n/a",
        "POFIDirAccPrimary": f"{pofi_metrics.get(primary, {}).get('directional_accuracy', np.nan) * 100:.2f}\\%"
        if pd.notna(pofi_metrics.get(primary, {}).get("directional_accuracy", np.nan))
        else "n/a",
        "TFICorrSecondary": f"{tfi_metrics.get(secondary, {}).get('corr', np.nan):.3f}"
        if pd.notna(tfi_metrics.get(secondary, {}).get("corr", np.nan))
        else "n/a",
        "POFICorrSecondary": f"{pofi_metrics.get(secondary, {}).get('corr', np.nan):.3f}"
        if pd.notna(pofi_metrics.get(secondary, {}).get("corr", np.nan))
        else "n/a",
        "TFICoverageLong": f"{tfi_metrics.get(long_h, {}).get('coverage_pct', np.nan):.2f}\\%"
        if pd.notna(tfi_metrics.get(long_h, {}).get("coverage_pct", np.nan))
        else "n/a",
        "POFICoverageLong": f"{pofi_metrics.get(long_h, {}).get('coverage_pct', np.nan):.2f}\\%"
        if pd.notna(pofi_metrics.get(long_h, {}).get("coverage_pct", np.nan))
        else "n/a",
        "MedianOrderLifetimeUpdates": f"{completed_orders_df['lifetime_updates'].median():.1f}" if not completed_orders_df.empty else "n/a",
        "MedianOrderLifetimeTrades": f"{completed_orders_df['lifetime_trades'].median():.1f}" if not completed_orders_df.empty else "n/a",
    }
