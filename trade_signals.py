"""Trade-clock predictive and contemporaneous diagnostics."""

from __future__ import annotations

import numpy as np
import pandas as pd

import config
from utils import safe_divide, trade_horizon_label


def add_trade_returns(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> pd.DataFrame:
    if trades_df.empty:
        return trades_df

    for horizon in horizons_trades:
        future_price = trades_df["trade_price"].shift(-horizon)
        past_price = trades_df["trade_price"].shift(horizon)
        trades_df[f"future_price_{horizon}tr"] = future_price
        trades_df[f"future_ret_bps_{horizon}tr"] = (future_price - trades_df["trade_price"]) / trades_df["trade_price"] * 10_000
        trades_df[f"future_move_{horizon}tr"] = np.sign(future_price - trades_df["trade_price"])
        trades_df[f"concurrent_ret_bps_{horizon}tr"] = (trades_df["trade_price"] - past_price) / past_price * 10_000
    return trades_df


def add_tfi(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> pd.DataFrame:
    if trades_df.empty:
        return trades_df

    signed_notional = trades_df["trade_sign"] * trades_df["trade_notional"]
    abs_notional = trades_df["trade_notional"].abs()
    cum_signed = signed_notional.cumsum()
    cum_abs = abs_notional.cumsum()
    for horizon in horizons_trades:
        signed_window = cum_signed - cum_signed.shift(horizon, fill_value=0.0)
        abs_window = cum_abs - cum_abs.shift(horizon, fill_value=0.0)
        enough_history = trades_df["trade_idx"] > horizon
        trades_df[f"tfi_{horizon}tr"] = np.where(
            enough_history & (abs_window > 0),
            signed_window / abs_window,
            np.nan,
        )
        trades_df[f"tfi_abs_notional_{horizon}tr"] = abs_window
    return trades_df


def add_pofi(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> pd.DataFrame:
    if trades_df.empty:
        return trades_df

    cum_signed = trades_df["cum_passive_signed_notional"]
    cum_abs = trades_df["cum_passive_abs_notional"]
    for horizon in horizons_trades:
        signed_window = cum_signed - cum_signed.shift(horizon)
        abs_window = cum_abs - cum_abs.shift(horizon)
        enough_history = trades_df["trade_idx"] > horizon
        trades_df[f"pofi_{horizon}tr"] = np.where(
            enough_history & (abs_window > 0),
            signed_window / abs_window,
            np.nan,
        )
        trades_df[f"pofi_abs_notional_{horizon}tr"] = abs_window
    return trades_df


def _signal_metrics_for(
    trades_df: pd.DataFrame,
    signal_prefix: str,
    horizons_trades: tuple[int, ...],
) -> dict[str, dict[str, float]]:
    metrics: dict[str, dict[str, float]] = {}
    total = len(trades_df)
    if trades_df.empty:
        return metrics

    for horizon in horizons_trades:
        label = trade_horizon_label(horizon)
        signal_col = f"{signal_prefix}_{horizon}tr"
        ret_col = f"future_ret_bps_{horizon}tr"
        valid = trades_df[[signal_col, ret_col]].dropna()
        coverage_pct = float(len(valid) / total * 100) if total else np.nan
        if valid.empty or valid[signal_col].var() == 0:
            metrics[label] = {
                "corr": np.nan,
                "slope_bps": np.nan,
                "directional_accuracy": np.nan,
                "coverage_pct": coverage_pct,
                "n_obs": int(len(valid)),
            }
            continue
        direction = np.sign(valid[ret_col])
        nonzero = direction != 0
        metrics[label] = {
            "corr": float(valid[signal_col].corr(valid[ret_col])),
            "slope_bps": float(np.cov(valid[signal_col], valid[ret_col], ddof=0)[0, 1] / np.var(valid[signal_col])),
            "directional_accuracy": float((np.sign(valid[signal_col][nonzero]) == direction[nonzero]).mean())
            if nonzero.any()
            else np.nan,
            "coverage_pct": coverage_pct,
            "n_obs": int(len(valid)),
        }
    return metrics


def compute_tfi_metrics(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> dict[str, dict[str, float]]:
    return _signal_metrics_for(trades_df, "tfi", horizons_trades)


def compute_pofi_metrics(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> dict[str, dict[str, float]]:
    return _signal_metrics_for(trades_df, "pofi", horizons_trades)


def _comovement_metrics_for(
    trades_df: pd.DataFrame,
    signal_prefix: str,
    horizons_trades: tuple[int, ...],
) -> dict[str, dict[str, float]]:
    metrics: dict[str, dict[str, float]] = {}
    if trades_df.empty:
        return metrics
    for horizon in horizons_trades:
        label = trade_horizon_label(horizon)
        signal_col = f"{signal_prefix}_{horizon}tr"
        ret_col = f"concurrent_ret_bps_{horizon}tr"
        valid = trades_df[[signal_col, ret_col]].dropna()
        if valid.empty or valid[signal_col].var() == 0:
            continue
        metrics[label] = {
            "corr": float(valid[signal_col].corr(valid[ret_col])),
            "slope_bps": float(np.cov(valid[signal_col], valid[ret_col], ddof=0)[0, 1] / np.var(valid[signal_col])),
            "n_obs": int(len(valid)),
        }
    return metrics


def compute_tfi_comovement_metrics(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> dict[str, dict[str, float]]:
    return _comovement_metrics_for(trades_df, "tfi", horizons_trades)


def compute_pofi_comovement_metrics(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> dict[str, dict[str, float]]:
    return _comovement_metrics_for(trades_df, "pofi", horizons_trades)


def _decile_table_for(
    trades_df: pd.DataFrame,
    signal_prefix: str,
    horizon_trades: int = config.DECILE_HORIZON_TRADES,
) -> pd.DataFrame:
    signal_col = f"{signal_prefix}_{horizon_trades}tr"
    ret_col = f"future_ret_bps_{horizon_trades}tr"
    if trades_df.empty or signal_col not in trades_df or ret_col not in trades_df:
        return pd.DataFrame()
    valid = trades_df[[signal_col, ret_col]].dropna().copy()
    if valid.empty:
        return pd.DataFrame()
    n_bins = min(10, valid[signal_col].nunique())
    if n_bins < 2:
        return pd.DataFrame()
    valid["decile"] = pd.qcut(valid[signal_col], q=n_bins, labels=False, duplicates="drop") + 1
    valid["up_move"] = (valid[ret_col] > 0).astype(float)
    return (
        valid.groupby("decile")
        .agg(
            signal_mean=(signal_col, "mean"),
            future_ret_bps=(ret_col, "mean"),
            up_move_prob=("up_move", "mean"),
            count=(signal_col, "size"),
        )
        .reset_index()
    )


def compute_tfi_deciles(
    trades_df: pd.DataFrame,
    horizon_trades: int = config.DECILE_HORIZON_TRADES,
) -> pd.DataFrame:
    return _decile_table_for(trades_df, "tfi", horizon_trades)


def compute_pofi_deciles(
    trades_df: pd.DataFrame,
    horizon_trades: int = config.DECILE_HORIZON_TRADES,
) -> pd.DataFrame:
    return _decile_table_for(trades_df, "pofi", horizon_trades)


def compute_obi_value_table(
    trades_df: pd.DataFrame,
    horizon_trades: int = config.OBI_VALUE_PLOT_HORIZON_TRADES,
    n_bins: int = config.OBI_VALUE_PLOT_BINS,
) -> pd.DataFrame:
    signal_col = "visible_bid_share"
    ret_col = f"future_ret_bps_{horizon_trades}tr"
    valid_col = "visible_is_valid"
    if trades_df.empty or signal_col not in trades_df or ret_col not in trades_df:
        return pd.DataFrame()

    valid = trades_df.loc[trades_df[valid_col], [signal_col, ret_col]].dropna().copy()
    if valid.empty:
        return pd.DataFrame()

    edges = np.linspace(0.0, 1.0, n_bins + 1)
    valid["value_bin"] = pd.cut(valid[signal_col].clip(0.0, 1.0), bins=edges, include_lowest=True, labels=False)
    grouped = (
        valid.dropna(subset=["value_bin"])
        .groupby("value_bin")
        .agg(
            bid_share_mean=(signal_col, "mean"),
            future_ret_bps=(ret_col, "mean"),
            count=(signal_col, "size"),
        )
        .reset_index()
    )
    if grouped.empty:
        return grouped
    grouped["bin_left"] = edges[grouped["value_bin"].astype(int)]
    grouped["bin_right"] = edges[grouped["value_bin"].astype(int) + 1]
    return grouped[["value_bin", "bin_left", "bin_right", "bid_share_mean", "future_ret_bps", "count"]]


def build_comparison_table(
    tfi_metrics: dict[str, dict[str, float]],
    pofi_metrics: dict[str, dict[str, float]],
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> pd.DataFrame:
    rows = []
    for horizon in horizons_trades:
        label = trade_horizon_label(horizon)
        tfi = tfi_metrics.get(label, {})
        pofi = pofi_metrics.get(label, {})
        tfi_acc = tfi.get("directional_accuracy", np.nan)
        pofi_acc = pofi.get("directional_accuracy", np.nan)
        rows.append(
            {
                "Horizon": label,
                "TFI corr": tfi.get("corr", np.nan),
                "POFI corr": pofi.get("corr", np.nan),
                "TFI dir acc": tfi_acc * 100 if pd.notna(tfi_acc) else np.nan,
                "POFI dir acc": pofi_acc * 100 if pd.notna(pofi_acc) else np.nan,
                "TFI coverage": tfi.get("coverage_pct", np.nan),
                "POFI coverage": pofi.get("coverage_pct", np.nan),
            }
        )
    return pd.DataFrame(rows)


def compute_return_autocorr(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_HORIZONS,
) -> pd.DataFrame:
    if trades_df.empty:
        return pd.DataFrame()
    log_price = np.log(trades_df["trade_price"])
    rows = []
    for horizon in horizons_trades:
        sampled = log_price.iloc[::horizon]
        returns = sampled.diff().dropna()
        if len(returns) < 3:
            continue
        rows.append(
            {
                "horizon_trades": horizon,
                "horizon_label": trade_horizon_label(horizon),
                "autocorr": float(returns.autocorr(lag=1)),
            }
        )
    return pd.DataFrame(rows)


def build_stress_events(
    trades_df: pd.DataFrame,
    horizon_trades: int = config.STRESS_HORIZON_TRADES,
) -> pd.DataFrame:
    ret_col = f"future_ret_bps_{horizon_trades}tr"
    pofi_col = f"pofi_{min(config.TRADE_HORIZONS)}tr"
    tfi_col = f"tfi_{min(config.TRADE_HORIZONS)}tr"
    if trades_df.empty or ret_col not in trades_df:
        return pd.DataFrame()
    stress = trades_df[["trade_idx", "dt", "trade_price", ret_col, "trade_notional", "trade_sign", pofi_col, tfi_col]].dropna(
        subset=[ret_col]
    )
    if stress.empty:
        return pd.DataFrame()
    top = stress.iloc[stress[ret_col].abs().nlargest(5).index]
    rows = []
    for row in top.itertuples(index=False):
        window = trades_df[(trades_df["trade_idx"] >= row.trade_idx) & (trades_df["trade_idx"] <= row.trade_idx + horizon_trades)]
        rows.append(
            {
                "window_start_trade": int(row.trade_idx),
                "window_end_trade": int(row.trade_idx + horizon_trades),
                "window_start_utc": row.dt.strftime("%Y-%m-%d %H:%M:%S"),
                f"ret_{horizon_trades}tr_bps": float(getattr(row, ret_col)),
                "gross_notional_usd": float(window["trade_notional"].sum()),
                "net_trade_notional_usd": float((window["trade_notional"] * window["trade_sign"]).sum()),
                "mean_abs_tfi_1tr": float(window[tfi_col].abs().mean()) if tfi_col in window else np.nan,
                "mean_abs_pofi_1tr": float(window[pofi_col].abs().mean()) if pofi_col in window else np.nan,
            }
        )
    return pd.DataFrame(rows)
