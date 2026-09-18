"""
Assembling one analysable event set.

Every test starts from the same object: the shocks of one definition, joined to
their post-shock book-state samples, with censoring already applied and the
regime labels attached.  Keeping that in one place is what stops the six tests
from quietly disagreeing about which events they used.

Censoring rules, all decided before any outcome is read:

* the horizon cap (30 s),
* the next shock of the same definition - a second hit restarts the clock, so
  the first one's recovery is no longer observable,
* the first feed gap while the shock is live,
* the first snapshot reset (a reconnect) while it is live,
* the end of the reconstructed segment.

A shock is never dropped for recovering slowly, quickly, or not at all.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from sfcore import book as bk

from . import pass2_windows as p2
from . import rpconfig as rc
from . import rpingest as rg
from . import shocks as sk


@dataclass(slots=True)
class EventSet:
    definition: str
    band_bps: float
    table: pd.DataFrame          # one row per retained shock
    rows: np.ndarray             # their positions in the pass-2 sample arrays
    horizons_s: np.ndarray
    depth: np.ndarray            # (n, n_hz) visible bid depth at each horizon
    valid: np.ndarray            # (n, n_hz) horizon observed and uncensored
    d_minus: np.ndarray
    d_plus: np.ndarray
    samples: p2.Samples

    @property
    def n(self) -> int:
        return len(self.table)

    @property
    def days(self) -> np.ndarray:
        return self.table["date"].to_numpy()

    def path(self, name: str) -> np.ndarray:
        """Any sampled field over the horizon grid, censored horizons NaN."""
        v = self.samples.field(name)[self.rows]
        return np.where(self.valid, v, np.nan)

    def refill_fraction(self) -> np.ndarray:
        """G(tau) = (D(t+tau) - D+) / (D- - D+).  Never clipped."""
        L = (self.d_minus - self.d_plus)[:, None]
        with np.errstate(invalid="ignore", divide="ignore"):
            g = (self.depth - self.d_plus[:, None]) / L
        return np.where(self.valid & np.isfinite(g), g, np.nan)

    def group_masks(self, grouping: str) -> dict[str, np.ndarray]:
        """Regime masks for the requested labelling, plus the pooled set."""
        t = self.table
        out = {"all": np.ones(len(t), dtype=bool)}
        if grouping == "regime":
            for key in rc.REGIME_ORDER:
                out[key] = (t["regime"] == key).to_numpy()
        else:
            out["score_normal"] = (t["score_band"] == "score_normal").to_numpy()
            out["score_stress"] = (t["score_band"] == "score_stress").to_numpy()
            out["score_extreme"] = t["score_extreme"].to_numpy()
        return out


def _segment_end_ns() -> np.ndarray:
    segments, _ = rg.discover_segments(verbose=False)
    return np.asarray([[s.start_ns, s.end_ns] for s in segments], dtype=np.int64)


def censor_time(table: pd.DataFrame, state: np.ndarray, definition: str
                ) -> tuple[np.ndarray, np.ndarray]:
    """Exchange time at which each shock stops being observable, and why."""
    exch = table["exch_ns"].to_numpy(np.int64)
    cap = exch + np.int64(rc.MAX_HORIZON_S * 1e9) + 1

    reasons = np.full(len(table), "horizon_cap", dtype=object)
    censor = cap.copy()

    def _apply(candidate: np.ndarray, label: str) -> None:
        nonlocal censor, reasons
        m = (candidate > 0) & (candidate < censor)
        censor = np.where(m, candidate, censor)
        reasons[m] = label

    _apply(table[f"next_{definition}_exch_ns"].to_numpy(np.int64), "next_shock")
    _apply(state[:, bk.SK_GAP], "feed_gap")
    _apply(state[:, bk.SK_SNAP], "snapshot_reset")

    bounds = _segment_end_ns()
    seg_end = np.zeros(len(table), dtype=np.int64)
    for lo, hi in bounds:
        m = (exch >= lo) & (exch < hi)
        seg_end[m] = hi
    _apply(seg_end, "segment_end")
    return censor, reasons


def build(definition: str, band_bps: float = rc.PRIMARY_BAND_BPS,
          apply_min_depletion: bool = True,
          shock_table: pd.DataFrame | None = None,
          samples: p2.Samples | None = None) -> EventSet:
    """The analysable event set for one shock definition and one depth band."""
    sh = sk.load() if shock_table is None else shock_table
    sm = p2.load_samples() if samples is None else samples

    col = f"depth_bid_{band_bps:g}bps"
    flag = sh[f"is_shock_{definition}"].to_numpy()
    registered = sm.registered

    d_minus_all = sh[col].to_numpy(np.float64)
    d_plus_all = sm.at_plus(col)
    L_all = d_minus_all - d_plus_all

    depleted = L_all > 0
    if apply_min_depletion:
        with np.errstate(invalid="ignore", divide="ignore"):
            frac = L_all / np.where(d_minus_all > 0, d_minus_all, np.nan)
        depleted &= (L_all > rc.MIN_DEPLETION_BTC) | (frac > rc.MIN_DEPLETION_FRAC)

    keep = flag & registered & depleted
    rows = np.flatnonzero(keep)
    table = sh.loc[keep].copy().reset_index(drop=True)

    censor, reasons = censor_time(table, sm.state[rows], definition)
    table["censor_exch_ns"] = censor
    table["censor_reason"] = reasons
    table["observable_s"] = (censor - table["exch_ns"].to_numpy(np.int64)) / 1e9
    table["d_minus"] = d_minus_all[rows]
    table["d_plus"] = d_plus_all[rows]
    table["depletion_btc"] = L_all[rows]
    with np.errstate(invalid="ignore", divide="ignore"):
        table["depletion_frac"] = table["depletion_btc"] / table["d_minus"]
    table["tplus_lag_ms"] = (sm.state[rows, bk.SK_TPLUS]
                             - table["exch_ns"].to_numpy(np.int64)) / 1e6

    # Censoring is judged on the horizon itself, not on the timestamp of the
    # packet that happened to carry it: the sample is always taken at the first
    # coherent close at or after the horizon, so comparing the sample's own
    # clock against a cap at exactly MAX_HORIZON_S would throw away the last
    # horizon on every shock.  A separate tolerance discards a sample that
    # arrives so late it no longer describes its horizon.
    ts = sm.hs_ts[rows]
    nominal = (table["exch_ns"].to_numpy(np.int64)[:, None]
               + np.round(sm.horizons_s * 1e9).astype(np.int64)[None, :])
    lag = ts - nominal
    tol = np.int64(rc.SAMPLE_LAG_TOLERANCE_S * 1e9)
    valid = (ts > 0) & (nominal <= censor[:, None]) & (lag >= 0) & (lag <= tol)
    depth = np.where(valid, sm.field(col)[rows], np.nan)

    return EventSet(definition=definition, band_bps=band_bps, table=table,
                    rows=rows, horizons_s=sm.horizons_s, depth=depth,
                    valid=valid, d_minus=table["d_minus"].to_numpy(),
                    d_plus=table["d_plus"].to_numpy(), samples=sm)


def selection_rows(definition: str, band_bps: float, sh: pd.DataFrame,
                   sm: p2.Samples) -> list[dict]:
    """How many shocks each filter removes, for the diagnostics table."""
    col = f"depth_bid_{band_bps:g}bps"
    flag = sh[f"is_shock_{definition}"].to_numpy()
    reg = sm.registered
    L = sh[col].to_numpy(np.float64) - sm.at_plus(col)
    with np.errstate(invalid="ignore", divide="ignore"):
        frac = L / sh[col].to_numpy(np.float64)
    min_dep = (L > rc.MIN_DEPLETION_BTC) | (frac > rc.MIN_DEPLETION_FRAC)
    tag = f"{definition}@{band_bps:g}bps"
    return [
        {"selection": tag, "step": "selected", "n": int(flag.sum())},
        {"selection": tag, "step": "registered_at_t_plus", "n": int((flag & reg).sum())},
        {"selection": tag, "step": "depleted_L_gt_0",
         "n": int((flag & reg & (L > 0)).sum())},
        {"selection": tag, "step": "above_min_depletion",
         "n": int((flag & reg & (L > 0) & min_dep).sum())},
    ]
