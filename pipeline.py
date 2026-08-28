"""Run the full row-order-safe L3 event-time analysis."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Iterable

import config
import plotting
import reporting
import trade_impact
import trade_signals
from discovery import check_continuity, discover_daily_files
from ingest import reconstruct_l3


def run(
    start_date: str | date | None = None,
    end_date: str | date | None = None,
    input_paths: str | Path | Iterable[str | Path] | None = None,
    output_dir: str | Path | None = None,
    chunk_size: int = config.CHUNK_SIZE,
    max_rows: int | None = config.MAX_ROWS,
) -> None:
    output_dir = Path(output_dir) if output_dir is not None else Path(config.OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    if input_paths is not None:
        paths = [Path(input_paths)] if isinstance(input_paths, (str, Path)) else [Path(p) for p in input_paths]
    else:
        start = start_date or config.TEST_START_DATE
        end = end_date or config.TEST_END_DATE
        paths = discover_daily_files(config.DATA_DIR, start, end)
        if not paths:
            raise FileNotFoundError(f"No parquet files found in {config.DATA_DIR} for range [{start}, {end}]")
        warnings = check_continuity(
            paths,
            max_gap_seconds=config.MAX_CROSS_FILE_GAP_SECONDS,
            min_day_hours=config.MIN_DAY_COVERAGE_HOURS,
        )
        if warnings:
            print(f"Data continuity warnings ({len(warnings)}):")
            for warning in warnings:
                print(f"  - {warning}")
            (output_dir / "data_continuity_warnings.txt").write_text("\n".join(warnings) + "\n", encoding="utf-8")

    print(f"Input files ({len(paths)}): {', '.join(p.name for p in paths)}")
    print("Stage 1/3: extracting row-order-safe L3 state...")
    extracted = reconstruct_l3(input_paths=paths, chunk_size=chunk_size, output_dir=output_dir, max_rows=max_rows)

    trades_df = extracted["trades_df"]
    snapshots_df = extracted["snapshots_df"]
    completed_orders_df = extracted["completed_orders_df"]

    print("Stage 2/3: computing trade-clock diagnostics...")
    trades_df = trade_signals.add_trade_returns(trades_df)
    trades_df = trade_signals.add_tfi(trades_df)
    trades_df = trade_signals.add_pofi(trades_df)

    tfi_metrics = trade_signals.compute_tfi_metrics(trades_df)
    pofi_metrics = trade_signals.compute_pofi_metrics(trades_df)
    tfi_comovement = trade_signals.compute_tfi_comovement_metrics(trades_df)
    pofi_comovement = trade_signals.compute_pofi_comovement_metrics(trades_df)
    tfi_deciles = trade_signals.compute_tfi_deciles(trades_df)
    pofi_deciles = trade_signals.compute_pofi_deciles(trades_df)
    obi_value_df = trade_signals.compute_obi_value_table(trades_df)
    comparison_df = trade_signals.build_comparison_table(tfi_metrics, pofi_metrics)
    return_autocorr = trade_signals.compute_return_autocorr(trades_df)
    stress_events = trade_signals.build_stress_events(trades_df)
    trade_impact_df = trade_impact.enrich_trade_impact(trades_df)

    print("Stage 3/3: writing tables, figures, and report macros...")
    trades_df.to_csv(output_dir / "trade_stream.csv", index=False)
    # passive_updates.csv and completed_orders.csv are already streamed to
    # output_dir by reconstruct_l3 (see _BufferedCsvWriter in ingest.py) -
    # both can be tens of millions of rows over a multi-day range, so they
    # are never fully materialized here.
    print(f"  passive_updates.csv: {extracted['passive_row_count']:,} rows (streamed)")
    print(f"  completed_orders.csv: {len(completed_orders_df):,} rows (streamed)")
    if not snapshots_df.empty:
        snapshots_df.to_csv(output_dir / "snapshot_blocks.csv", index=False)
    if not comparison_df.empty:
        comparison_df.to_csv(output_dir / "signal_comparison.csv", index=False)
    if not obi_value_df.empty:
        obi_value_df.to_csv(output_dir / "obi_value_curve.csv", index=False)
    if not return_autocorr.empty:
        return_autocorr.to_csv(output_dir / "return_autocorr.csv", index=False)
    if not stress_events.empty:
        stress_events.to_csv(output_dir / "stress_events.csv", index=False)
    if not trade_impact_df.empty:
        trade_impact_df.to_csv(output_dir / "trade_impact_samples.csv", index=False)

    plotting.plot_overview(trades_df, output_dir)
    plotting.plot_signal_comparison(comparison_df, output_dir)
    plotting.plot_signal_deciles(tfi_deciles, pofi_deciles, output_dir)
    plotting.plot_obi_value_curve(obi_value_df, output_dir)
    plotting.plot_comovement(tfi_comovement, pofi_comovement, output_dir)
    plotting.plot_return_autocorr(return_autocorr, output_dir)
    plotting.plot_trade_impact(trade_impact_df, output_dir)
    plotting.plot_feed_quality(
        extracted["raw_action_counts"],
        extracted["effective_action_counts"],
        completed_orders_df,
        output_dir,
    )
    plotting.plot_snapshot_spread(snapshots_df, output_dir)

    macros = reporting.build_tables_and_macros(
        output_dir=output_dir,
        trades_df=trades_df,
        snapshots_df=snapshots_df,
        completed_orders_df=completed_orders_df,
        raw_action_counts=extracted["raw_action_counts"],
        effective_action_counts=extracted["effective_action_counts"],
        issue_counts=extracted["issue_counts"],
        total_rows=extracted["total_rows"],
        effective_update_count=extracted["effective_update_count"],
        trade_count=extracted["trade_count"],
        snapshot_block_count=extracted["snapshot_block_count"],
        peak_active_orders=extracted["peak_active_orders"],
        min_exchange_ts=extracted["min_exchange_ts"],
        max_exchange_ts=extracted["max_exchange_ts"],
        exchange_reversal_count=extracted["exchange_reversal_count"],
        event_reversal_count=extracted["event_reversal_count"],
        tfi_metrics=tfi_metrics,
        pofi_metrics=pofi_metrics,
        tfi_deciles=tfi_deciles,
        pofi_deciles=pofi_deciles,
        comparison_df=comparison_df,
        tfi_comovement=tfi_comovement,
        pofi_comovement=pofi_comovement,
        return_autocorr=return_autocorr,
        trade_impact_df=trade_impact_df,
        stress_events=stress_events,
    )
    reporting.write_report_macros(output_dir / "report_values.tex", macros)
    print(f"Wrote outputs to {output_dir.resolve()}")


def main() -> None:
    run()


if __name__ == "__main__":
    main()
