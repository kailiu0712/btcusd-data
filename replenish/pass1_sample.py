"""
Pass 1: one reconstruction of the whole Jul 5 - Aug 5 sample.

Writes the two tapes the rest of the module needs:

``trades.parquet``  one row per aggressive order, carrying the coherent
                    pre-trade (t-) book state: best quotes, spread, and
                    cumulative visible depth in every band including 5 bps.
``quotes.parquet``  one row per change in the top of book, on the exchange
                    clock - the mid path for realised volatility and returns,
                    the spread path for Test 6, and the input to OFI.

No shock is selected here.  Selection needs thresholds taken over the full
sample, which is exactly what this pass makes available.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import book as bk
from sfcore import tapes as tp

from . import rpconfig as rc
from . import rpingest as rg

CACHE = rc.CACHE_DIR / "full"
TRADES = CACHE / "trades.parquet"
QUOTES = CACHE / "quotes.parquet"
SNAPVAL = CACHE / "snapshot_validation.parquet"
MANIFEST = CACHE / "manifest.json"
DIAGNOSTICS = CACHE / "diagnostics.json"


def outputs_exist() -> bool:
    return all(p.exists() for p in (TRADES, QUOTES, MANIFEST, DIAGNOSTICS))


def run(cfg) -> dict:
    """Reconstruct the full sample and write the pass-1 tapes."""
    segments, manifest = rg.discover_segments()
    CACHE.mkdir(parents=True, exist_ok=True)

    bands = tuple(cfg.DEPTH_BANDS_BPS)
    sizes = tuple(cfg.VIRTUAL_ORDER_SIZES_BTC)
    trade_cols = tp.trade_columns(bands, sizes)
    trade_dtypes = {"recv_ns": "int64", "exch_ns": "int64"}
    quote_dtypes = {"recv_ns": "int64", "exch_ns": "int64",
                    "bid_tick": "int32", "ask_tick": "int32",
                    "bid_qty": "float32", "ask_qty": "float32",
                    "bid_depth": "float32", "ask_depth": "float32",
                    "bid_tick2": "int32", "ask_tick2": "int32"}

    out = rg.PassOutputs(
        trades=tp.TapeWriter(TRADES, trade_cols, trade_dtypes),
        quotes=tp.TapeWriter(QUOTES, tp.QUOTE_COLUMNS, quote_dtypes),
    )
    diag = rg.run_pass(cfg, segments, out, bk.null_extras(),
                       desc="[1/2] full-sample book")
    out.trades.close()
    out.quotes.close()

    if out.snapshot_rows:
        pd.DataFrame(np.vstack(out.snapshot_rows),
                     columns=tp.SNAPSHOT_VALIDATION_COLUMNS).to_parquet(SNAPVAL,
                                                                       index=False)

    diag["tape_rows"] = {"trades": out.trades.rows, "quotes": out.quotes.rows}
    diag["manifest"] = manifest
    rg.write_json(MANIFEST, manifest)
    rg.write_json(DIAGNOSTICS, diag)
    print(f"  pass 1 done in {diag['elapsed_seconds']:.0f}s: "
          f"{out.trades.rows:,} aggressive orders, {out.quotes.rows:,} quote updates")
    return diag


def read_trades(columns: list[str] | None = None) -> pd.DataFrame:
    import pyarrow.parquet as pq
    return pq.read_table(TRADES, columns=columns).to_pandas()


def read_quotes(columns: list[str] | None = None) -> pd.DataFrame:
    import pyarrow.parquet as pq
    return pq.read_table(QUOTES, columns=columns).to_pandas()
