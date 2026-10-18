"""
Build ``inputs/`` for the SmartMM experiments (Coinbase SOL only).

    python tools/make_inputs.py

Copies the calibrated tables of ``../simulator-SantaFe/inputs`` and adds what
the SmartMM market and the stylized-fact comparison need:

    params.csv, rates_coinbase_sol.csv,   from simulator-SantaFe/inputs (q0, mu,
    acf_empirical.csv                     real book shape Vbar and real ACFs)
    ref_mid_coinbase_sol.csv              real Coinbase SOL mid, one row per change:
                                          t_s = seconds since REF_T0 (UTC), mid
    real_acf_coinbase_sol.csv             real ACF of 1 s mid log returns and |returns|
                                          (full precision; acf_empirical.csv has gaps here)
    real_daily_vol_coinbase_sol.csv       real per-day 5-min RV scaled to 24 h
    real_spread_coinbase_sol.csv          real share of time at each spread (ticks)

Sources: the calibration pipeline ``0917_vol_shape_trade`` (quotes cache and
v3 daily volatility; Coinbase L2, 2026-08-24..26) and, for the real spread
distribution, the archived SantaFe stylized-fact table (its only copy).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CALM = ROOT.parent
SANTAFE = CALM / "simulator-SantaFe"
CAL = CALM / "0917_vol_shape_trade"
OUT = ROOT / "inputs"
PAIR = "coinbase_sol"
REF_T0 = np.datetime64("2026-08-24T00:00:00", "ns")   # t_s = 0 of the reference mid file


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name in ("params.csv", f"rates_{PAIR}.csv", "acf_empirical.csv"):
        shutil.copy2(SANTAFE / "inputs" / name, OUT / name)

    q = pd.read_parquet(CAL / "cache" / f"{PAIR}__quotes.parquet")   # exch_ns (UTC), mid
    t_s = (q.exch_ns.to_numpy() - REF_T0.astype(np.int64)) / 1e9
    keep = np.r_[True, np.diff(q.mid.to_numpy()) != 0]
    pd.DataFrame({"t_s": np.round(t_s[keep], 6), "mid": q.mid.to_numpy()[keep]}).to_csv(
        OUT / f"ref_mid_{PAIR}.csv", index=False)

    acf = pd.read_csv(CAL / "figures" / "v3" / PAIR / f"acf_{PAIR}.csv")
    acf[["lag_s", "acf_return", "acf_abs_return"]].to_csv(OUT / f"real_acf_{PAIR}.csv", index=False)

    daily = pd.read_csv(CAL / "figures" / "v3" / PAIR / f"volatility_daily_{PAIR}.csv")
    daily[["date", "valid_hours", "rv_300s", "rv_300s_24h_scaled", "open_mid", "close_mid"]].to_csv(
        OUT / f"real_daily_vol_{PAIR}.csv", index=False)

    sp = pd.read_csv(SANTAFE / "results" / "archive" / "stylized_facts_24h" / PAIR / "spread_distribution.csv")
    sp = sp[["spread_ticks", "time_share_real"]]
    sp = sp[sp.time_share_real > 0].rename(columns={"time_share_real": "time_share"})
    sp.to_csv(OUT / f"real_spread_{PAIR}.csv", index=False)
    print(f"wrote {OUT}: {keep.sum()} reference mids from "
          f"{REF_T0 + np.timedelta64(int(t_s[0] * 1e9), 'ns')} to {REF_T0 + np.timedelta64(int(t_s[-1] * 1e9), 'ns')}")


if __name__ == "__main__":
    main()
