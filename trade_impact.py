"""Per-trade signed price impact over fixed trade-count horizons."""

from __future__ import annotations

import pandas as pd

import config


def enrich_trade_impact(
    trades_df: pd.DataFrame,
    horizons_trades: tuple[int, ...] = config.TRADE_IMPACT_HORIZONS,
) -> pd.DataFrame:
    if trades_df.empty:
        return pd.DataFrame()

    result = trades_df.copy()
    for horizon in horizons_trades:
        future_price = result["trade_price"].shift(-horizon)
        result[f"future_price_{horizon}tr"] = future_price
        result[f"signed_impact_bps_{horizon}tr"] = (
            (future_price - result["trade_price"]) / result["trade_price"] * 10_000 * result["trade_sign"]
        )

    valid_notional = result["trade_notional"].dropna()
    bins = min(10, valid_notional.nunique())
    if bins >= 2:
        result["size_decile"] = pd.qcut(result["trade_notional"], q=bins, labels=False, duplicates="drop") + 1
    return result
