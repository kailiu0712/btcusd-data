"""
Emit ``figures/v2/Kraken_Sol.md`` - the Kraken SOL/USD parameter set on its own,
for whoever is wiring up the simulator.

Generated rather than written by hand so the numbers cannot drift from
``santafe_levels.csv`` / ``santafe_scalars.csv``.  Re-run after any re-estimate.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vsconfig as C  # noqa: E402

KEY = "kraken_sol"
OUT = C.ROOT / "figures" / "v2" / "Kraken_Sol.md"
SHOW = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 25, 30, 40, 50, 75, 100)


def _arr(name: str, vals, fmt: str = "{:.6g}", per_line: int = 10) -> list[str]:
    out = [f"{name} = ["]
    for i in range(0, len(vals), per_line):
        chunk = ", ".join(fmt.format(v) for v in vals[i:i + per_line])
        out.append(f"    {chunk},")
    out.append("]")
    return out


def main() -> None:
    ds = C.BY_KEY[KEY]
    t = pd.read_csv(C.ROOT / "figures/v2/santafe_levels.csv")
    t = t[(t.exchange == ds.exchange) & (t.asset == ds.asset)].sort_values("level")
    d = pd.read_csv(C.ROOT / "figures/v2/santafe_scalars.csv")
    d = d[(d.exchange == ds.exchange) & (d.asset == ds.asset)].iloc[0]
    sg = pd.read_csv(C.ROOT / "figures/v2/santafe_volatility.csv")
    sg = sg[(sg.exchange == ds.exchange) & (sg.asset == ds.asset)]
    dv = pd.read_csv(C.TAB_DIR / "daily_volatility_realized.csv")
    dv = dv[(dv.exchange == ds.exchange) & (dv.asset == ds.asset)]

    def _ratio(name: str, got: str, want: str) -> float:
        c = pd.read_csv(C.ROOT / f"figures/v2/{name}")
        c = c[(c.exchange == ds.exchange) & (c.asset == ds.asset)]
        return float(c[got].sum() / c[want].sum())

    lam_ratio = _ratio("check_kraken_strict_lambda.csv", "limit_volume",
                       "strict_volume")
    nu_ratio = _ratio("check_kraken_strict_nu.csv", "cancel_volume",
                      "strict_cancel_volume")
    _val = C.ROOT / "figures/v2/validation"
    bump = json.loads((_val / "kraken_sol_bump_anatomy.json").read_text())
    flick = json.loads((_val / "kraken_sol_flicker.json").read_text())

    L = int(d["L"])
    q0 = float(d["q0"])
    pk = int(t.loc[t.Vbar_l.idxmax(), "level"])
    A: list[str] = []
    w = A.append

    w("# Kraken SOL/USD — Extended Santa Fe parameters")
    w("")
    w(f"Estimated from Kraken L3 order events over "
      f"**{ds.dates[0]} to {ds.dates[-1]} UTC** "
      f"({d['T_seconds'] / 86400:.2f} days, {int(d['states']):,} coherent book "
      f"states), following `santa-fe.pdf` §Parameter Estimation.")
    w("")
    w(f"- Tick size **{ds.tick_size:g} USD**; mean mid over the sample "
      f"**{d['mean_mid']:,.2f} USD** (1 tick ≈ "
      f"{ds.tick_size / d['mean_mid'] * 1e4:.2f} bps).")
    w(f"- **Level `l` = ticks from the mid**, closest = 1: "
      f"`l = max(1, (|2p − b − a| + 1) // 2)`. Level 1 is the touch when the "
      f"spread is one tick, which it is {d['frac_time_spread_1_tick']:.0%} of "
      f"the time.")
    w(f"- **L = {L}**, chosen so the depth hump and its far side are both "
      f"inside it. All {L} levels are fully observed: the 100-level feed window "
      f"reaches {d['published_window_depth_ticks']:.0f} ticks.")
    w("")

    # ---------------------------------------------------------------- scalars
    w("## Scalars")
    w("")
    w("| parameter | value | meaning |")
    w("|---|---|---|")
    w(f"| `q0` | **{q0:.6g} SOL** | unit order size — median size of a raw "
      f"limit order |")
    w(f"| `mu` | **{d['mu_per_side_per_sec']:.6g} / s** | market-order arrival, "
      f"**per side**, in orders of size `q0` |")
    w(f"| `L` | {L} | levels, in ticks from the mid |")
    w(f"| `tick_size` | {ds.tick_size:g} USD | |")
    w("")
    w(f"`mu` counts orders **of size q0**: it is traded volume ÷ q0 ÷ T, not "
      f"the raw execution count ({d['trade_rate_per_sec']:.4g}/s). The note's "
      f"estimators sum over both sides while its `Λ(t)` carries explicit "
      f"factors of 2, so the per-side value is the one to use.")
    w("")

    # ---------------------------------------------------------------- levels
    w("## Per-level parameters")
    w("")
    w("| l | V̄_l (SOL) | V̄_l / q0 | λ_l per side (/s) | ν_l (/s per SOL) |")
    w("|---|---|---|---|---|")
    for r in t[t.level.isin(SHOW)].itertuples():
        star = " ←peak" if r.level == pk else ""
        w(f"| {r.level}{star} | {r.Vbar_l:,.4g} | {r.Vbar_l_in_q0:,.3g} | "
          f"{r.lambda_l_per_side_per_sec:.4g} | {r.nu_l_per_sec:.4g} |")
    w("")
    w(f"Selected rows; the full {L} are in the code block below and in "
      f"`santafe_levels.csv`.")
    w("")
    w(f"**Book shape.** Depth rises from {float(t.Vbar_l.iloc[0]):,.0f} SOL at "
      f"level 1 to **{float(t.Vbar_l.max()):,.0f} SOL at level {pk}** "
      f"({pk * ds.tick_size:.2f} USD from the mid, "
      f"{pk * ds.tick_size / d['mean_mid'] * 1e4:.1f} bps), then falls to "
      f"{float(t.Vbar_l.iloc[-1]):,.0f} by level {L}. That hump is the main "
      f"thing to reproduce.")
    w("")

    # ------------------------------------------------------------- the block
    w("## Drop-in")
    w("")
    w("```python")
    w(f"# Kraken SOL/USD, {ds.dates[0]}..{ds.dates[-1]} UTC")
    w(f"tick_size = {ds.tick_size:g}          # USD")
    w(f"L         = {L}             # levels, ticks from the mid")
    w(f"q0        = {q0:.8g}    # SOL, unit order size")
    w(f"mu        = {d['mu_per_side_per_sec']:.8g}   # per side, orders/s")
    w("")
    w("# limit-order arrival, per side, orders/s, level 1..L")
    A.extend(_arr("lam", t.lambda_l_per_side_per_sec.to_numpy()))
    w("")
    w("# cancellation, 1/(s * SOL), level 1..L")
    A.extend(_arr("nu", t.nu_l_per_sec.to_numpy()))
    w("")
    w("# mean TOTAL (bid+ask) resting size, SOL, level 1..L - the shape to match.")
    w("# Initialise each side at Vbar/2.")
    A.extend(_arr("Vbar", t.Vbar_l.to_numpy()))
    w("```")
    w("")

    # ---------------------------------------------------------------- wiring
    w("## Wiring")
    w("")
    w("```")
    w("Lambda(t) = 2*mu + 2*sum_l lam[l] + sum_l nu[l] * (V_bid[l] + V_ask[l])")
    w("")
    w("next event at t + Exp(Lambda(t)), then pick:")
    w("  market order            prob 2*mu / Lambda                 random side, size q0")
    w("  limit order at level l  prob 2*lam[l] / Lambda             random side, size q0")
    w("  cancel at level l       prob nu[l]*(V_bid[l]+V_ask[l]) / Lambda")
    w("                                                            one order, side drawn")
    w("                                                            in proportion to V")
    w("```")
    w("")
    w("`nu[l]` multiplies the **combined** bid+ask size at level `l`, which is "
      "how it was estimated — do not apply it per side. `lam` and `mu` are "
      "per-side and carry the explicit factor 2 above.")
    w("")

    # --------------------------------------------------------------- targets
    w("## Sanity targets")
    w("")
    w("| target | value |")
    w("|---|---|")
    w(f"| mean spread | {d['mean_spread_ticks']:.3f} ticks |")
    w(f"| P(spread = 1 tick) | {d['frac_time_spread_1_tick']:.1%} |")
    w(f"| trade rate | {d['trade_rate_per_sec']:.4g} executions/s "
      f"({int(d['n_market_orders']):,} over the sample) |")
    w(f"| mean trade size | {d['mean_trade_size']:.4g} SOL |")
    w(f"| median trade size | {d['median_trade_size']:.4g} SOL |")
    w(f"| daily volatility | {float(dv.sigma_day_300s.mean()) * 100:.2f}% per day "
      f"(realized, 5-min returns) |")
    w(f"| σ(1 s) | {float(sg.loc[sg.tau_seconds == 1, 'sigma_per_sqrt_s'].iloc[0]):.3g} "
      f"per √s |")
    w(f"| σ(300 s) | {float(sg.loc[sg.tau_seconds == 300, 'sigma_per_sqrt_s'].iloc[0]):.3g} "
      f"per √s |")
    w(f"| return ACF, lag 1 (1 s returns) | {d['acf_lag1']:+.3f} |")
    w("")
    lo = float(sg.sigma_per_sqrt_s.iloc[0])
    hi = float(sg.sigma_per_sqrt_s.iloc[-1])
    w(f"σ(τ) rises {lo:.3g} → {hi:.3g} between 0.1 s and 300 s "
      f"({hi / lo:.2f}×), so the price is not exactly diffusive — the lag-1 "
      f"autocorrelation of 1-second returns is {d['acf_lag1']:+.3f} against a "
      f"white-noise band of ±{d['acf_white_noise_band']:.4f}. The model will "
      f"produce a flat signature plot and a zero ACF; that gap is expected and "
      f"is not a calibration failure.")
    w("")

    # --------------------------------------------------------------- caveats
    w("## Caveats")
    w("")
    w(f"1. **ν excludes executions.** Removals are matched against the trade "
      f"channel; {d['traded_qty_matched_share']:.1%} of traded volume finds a "
      f"passive removal, so the cancellation/execution split is sound here.")
    w("2. **λ and ν come from differencing consecutive book states**, not from "
      "reading the raw event rows one at a time, so an arrival and a "
      "cancellation at the same price inside one packet net out. Both were "
      "cross-checked against the raw event stream "
      f"(`check_kraken_strict_lambda.csv`, `check_kraken_strict_nu.csv`): "
      f"λ agrees to {abs(1 - lam_ratio) * 100:.2f}% and ν to "
      f"{abs(1 - nu_ratio) * 100:.2f}% in total volume, and both agree to three "
      f"decimal places level by level. The netting is not material here.")
    w("3. **Both sides share parameters**, as the model assumes. λ and ν were "
      "estimated with bid and ask pooled; the note's model does the same.")
    w(f"4. **The peak at level {pk} is one algorithm, not a crowd.** "
      f"{bump['band_qty_share']:.0%} of all arrival volume lands in levels "
      f"{bump['band_lo']}–{bump['band_hi']}, and "
      f"{bump['top_size_share_of_band']:.0%} of that is a single repeated "
      f"{bump['top_size']:,.0f} SOL order that rests for "
      f"{flick['median_life_s']:.2f} s and is executed "
      f"{flick['share_ever_traded']:.4%} of the time "
      f"({flick['n_ever_traded']} fills in {flick['n_orders']:,} orders), "
      f"against {flick['other_share_ever_traded']:.2%} for every other size. "
      f"It sits {flick['ticks_needed_to_reach']}+ ticks behind the touch and "
      f"the mid travels that far inside its lifetime only "
      f"{flick['p_mid_moves_far']:.4%} of the time, so this is geometry, not "
      f"an anomaly. The same signature makes the spikes at levels 15 and 40. "
      f"The profile "
      f"reproduces on all three days, so it is safe to calibrate to — but λ "
      f"and ν there describe quote churn, and V̄ there will overstate depth "
      f"that a marketable order could actually reach. See "
      f"`validation/Kraken_Sol_validation.md`.")
    w("5. **One three-day sample.** Daily volatility ranged "
      f"{float(dv.sigma_day_300s.min()) * 100:.2f}%–"
      f"{float(dv.sigma_day_300s.max()) * 100:.2f}% across the three days, so "
      f"treat the numbers as a central case rather than a tolerance.")
    w("")
    w("Full estimation, all four markets and the method: `santafe_v2.md`.")
    w("")

    OUT.write_text("\n".join(A) + "\n", encoding="utf-8")
    print(f"written: {OUT}  ({len(A)} lines)")


if __name__ == "__main__":
    main()
