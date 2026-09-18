"""
Pass 2: the same reconstruction again, with the shock list attached.

The kernel is handed the shocks' exchange timestamps and their t- depth.  For
each one it records

* ``t+``   the first coherent packet close whose applied-book exchange clock is
           strictly past the shock's own timestamp, and the full book state
           there;
* a sample of the coherent book state at every horizon on the grid, taken at
  the first coherent close at or after that horizon;
* the **exact** exchange time at which visible bid depth within 5 bps first
  regains 50%, 80% and 90% of what the shock removed - not read off the grid;
* the first feed gap and the first snapshot reset while the shock is live, so
  the recovery clock can be right-censored there.

Alongside that it writes the L3 lifecycle rows inside the shock windows: every
add, modify, delete and trade near the touch, each carrying the resting
quantity before the event (the feed sends qty 0 on a delete, so without this
a cancellation has no size).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sfcore import book as bk
from sfcore import tapes as tp

from . import rpconfig as rc
from . import rpingest as rg
from . import shocks as sk

CACHE = rc.CACHE_DIR / "full"
SAMPLES = CACHE / "horizon_samples.npz"
LIFECYCLE = CACHE / "lifecycle.parquet"
DIAGNOSTICS = CACHE / "pass2_diagnostics.json"

LIFECYCLE_COLUMNS = ["recv_ns", "exch_ns", "order_key", "packet", "etype",
                     "side", "tick", "tick_prev", "qty", "qty_prev",
                     "mid", "bid", "ask"]
LIFECYCLE_DTYPES = {"recv_ns": "int64", "exch_ns": "int64", "order_key": "int64",
                    "packet": "int64", "etype": "int8", "side": "int8",
                    "tick": "int32", "tick_prev": "int32",
                    "qty": "float32", "qty_prev": "float32",
                    "mid": "float32", "bid": "float32", "ask": "float32"}


def outputs_exist() -> bool:
    return SAMPLES.exists() and LIFECYCLE.exists() and DIAGNOSTICS.exists()


def run(cfg) -> dict:
    shock_table = sk.load()
    lo, hi = sk.load_windows()
    segments, _ = rg.discover_segments(verbose=False)

    exch = shock_table["exch_ns"].to_numpy(np.int64)
    if not np.all(np.diff(exch) >= 0):
        raise RuntimeError("shock list is not sorted on the exchange clock")
    d_minus = shock_table[f"depth_bid_{rc.PRIMARY_BAND_BPS:g}bps"].to_numpy(np.float64)

    n_shock = len(exch)
    hz_ns = np.round(rc.HORIZONS_S * 1e9).astype(np.int64)
    n_hz = len(hz_ns)
    bands = tuple(cfg.DEPTH_BANDS_BPS)
    hs_len = bk.HS_FIXED + 2 * len(bands)

    sk_cursor = np.zeros(2, dtype=np.int64)
    sk_state = np.zeros((n_shock, 4), dtype=np.int64)
    sk_thr = np.zeros((n_shock, 3), dtype=np.float64)
    sk_cross = np.zeros((n_shock, 3), dtype=np.int64)
    sk_plus = np.full((n_shock, hs_len), np.nan, dtype=np.float64)
    hs_val = np.full((n_shock * n_hz, hs_len), np.nan, dtype=np.float64)
    hs_ts = np.zeros(n_shock * n_hz, dtype=np.int64)

    cap = int(cfg.READ_BATCH_ROWS)
    ev_i64 = np.zeros((cap, 4), dtype=np.int64)
    ev_f64 = np.zeros((cap, bk.EV_LEN), dtype=np.float64)
    ev_count = np.zeros(1, dtype=np.int64)
    lw_cursor = np.zeros(2, dtype=np.int64)

    extras = (
        exch, d_minus, sk_cursor, sk_state, sk_thr, sk_cross, sk_plus,
        hz_ns, hs_val, hs_ts,
        np.ascontiguousarray(lo), np.ascontiguousarray(hi), lw_cursor,
        ev_i64, ev_f64, ev_count,
        np.int64((rc.MAX_HORIZON_S + rc.HORIZON_DEACTIVATE_PAD_S) * 1e9),
        np.int64(rc.GAP_NS),
        float(rc.LIFECYCLE_BAND_BPS), np.int64(rc.PRIMARY_BAND_INDEX),
    )

    writer = tp.TapeWriter(LIFECYCLE, LIFECYCLE_COLUMNS, LIFECYCLE_DTYPES)

    def _sink(i64: np.ndarray, f64: np.ndarray) -> None:
        writer.write({
            "recv_ns": i64[:, 0].copy(), "exch_ns": i64[:, 1].copy(),
            "order_key": i64[:, 2].copy(), "packet": i64[:, 3].copy(),
            "etype": f64[:, bk.EV_ETYPE].astype(np.int8),
            "side": f64[:, bk.EV_SIDE].astype(np.int8),
            "tick": f64[:, bk.EV_TICK].astype(np.int32),
            "tick_prev": f64[:, bk.EV_TICK_PREV].astype(np.int32),
            "qty": f64[:, bk.EV_QTY].astype(np.float32),
            "qty_prev": f64[:, bk.EV_QTY_PREV].astype(np.float32),
            "mid": f64[:, bk.EV_MID].astype(np.float32),
            "bid": f64[:, bk.EV_BID].astype(np.float32),
            "ask": f64[:, bk.EV_ASK].astype(np.float32),
        })

    out = rg.PassOutputs(on_events=_sink)
    print(f"[pass2] {n_shock:,} shocks, {n_hz} horizons, "
          f"{len(lo):,} lifecycle windows")
    diag = rg.run_pass(cfg, segments, out, extras, desc="[2/2] shock windows")
    writer.close()

    registered = sk_state[:, bk.SK_TPLUS] > 0
    lag_ns = np.where(registered, sk_state[:, bk.SK_TPLUS] - exch, -1)
    diag.update({
        "n_shocks": int(n_shock),
        "n_registered": int(registered.sum()),
        "tplus_lag_ms": {
            "p50": float(np.median(lag_ns[registered]) / 1e6),
            "p90": float(np.quantile(lag_ns[registered], 0.90) / 1e6),
            "p99": float(np.quantile(lag_ns[registered], 0.99) / 1e6),
            "max": float(lag_ns[registered].max() / 1e6),
        },
        "shocks_with_feed_gap": int((sk_state[:, bk.SK_GAP] > 0).sum()),
        "shocks_with_snapshot_reset": int((sk_state[:, bk.SK_SNAP] > 0).sum()),
        "horizon_coverage": {
            f"{rc.HORIZONS_S[k]:g}s": float(
                np.isfinite(hs_val.reshape(n_shock, n_hz, hs_len)[:, k, bk.HS_MID]).mean())
            for k in range(0, n_hz, max(1, n_hz // 8))
        },
        "lifecycle_rows": int(writer.rows),
    })

    np.savez_compressed(
        SAMPLES,
        shock_exch_ns=exch,
        d_minus_5bps=d_minus,
        horizons_s=rc.HORIZONS_S,
        hs_val=hs_val.reshape(n_shock, n_hz, hs_len).astype(np.float32),
        hs_ts=hs_ts.reshape(n_shock, n_hz),
        sk_plus=sk_plus.astype(np.float32),
        sk_state=sk_state,
        sk_thr=sk_thr,
        sk_cross=sk_cross,
        columns=np.asarray(bk.shock_sample_columns(bands)),
    )
    rg.write_json(DIAGNOSTICS, diag)
    print(f"  pass 2 done in {diag['elapsed_seconds']:.0f}s: "
          f"{int(registered.sum()):,}/{n_shock:,} shocks registered, "
          f"{writer.rows:,} lifecycle rows, "
          f"median t+ lag {diag['tplus_lag_ms']['p50']:.1f} ms")
    return diag


# ---------------------------------------------------------------------------


class Samples:
    """Post-shock book-state samples, with named column access."""

    def __init__(self, data: dict) -> None:
        self.shock_exch_ns = data["shock_exch_ns"]
        self.d_minus = data["d_minus_5bps"]
        self.horizons_s = data["horizons_s"]
        self.hs = data["hs_val"]              # (n_shock, n_hz, n_field)
        self.hs_ts = data["hs_ts"]
        self.plus = data["sk_plus"]           # (n_shock, n_field)
        self.state = data["sk_state"]
        self.thr = data["sk_thr"]
        self.cross = data["sk_cross"]
        self.columns = [str(c) for c in data["columns"]]
        self._idx = {c: i for i, c in enumerate(self.columns)}

    def field(self, name: str) -> np.ndarray:
        """Horizon path of one field: shape (n_shock, n_hz)."""
        return self.hs[:, :, self._idx[name]].astype(np.float64)

    def at_plus(self, name: str) -> np.ndarray:
        return self.plus[:, self._idx[name]].astype(np.float64)

    @property
    def registered(self) -> np.ndarray:
        return self.state[:, bk.SK_TPLUS] > 0


def load_samples() -> Samples:
    with np.load(SAMPLES, allow_pickle=False) as d:
        return Samples({k: d[k] for k in d.files})


def load_lifecycle(columns: list[str] | None = None) -> pd.DataFrame:
    import pyarrow.parquet as pq
    return pq.read_table(LIFECYCLE, columns=columns).to_pandas()
