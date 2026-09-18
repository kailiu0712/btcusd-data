"""``figures/v2/santafe_v2.md`` - the calibration hand-off, computed."""

from __future__ import annotations

import numpy as np
import pandas as pd

import v2_santafe as V2
import vsconfig as C

MIN_ATTRIB = 0.95


def _daily_vol(ds) -> float:
    """The realized daily volatility, so the hand-off carries a price target."""
    path = C.TAB_DIR / "daily_volatility_realized.csv"
    if not path.exists():
        return float("nan")
    d = pd.read_csv(path)
    d = d[(d.exchange == ds.exchange) & (d.asset == ds.asset)]
    col = f"sigma_day_{C.DAILY_VOL_HEADLINE_S:g}s"
    return float(d[col].mean()) if len(d) and col in d else float("nan")


def _pk(t, d) -> int:
    from run_v2 import shape_points
    return shape_points(t, d)["peak_level"]


def _shape(t, d):
    from run_v2 import shape_points
    return shape_points(t, d)


def build(tabs, diags, sigs, vds) -> str:
    L: list[str] = []
    A = L.append

    A("# Extended Santa Fe calibration — v2")
    A("")
    A("Estimated exactly as `santa-fe.pdf` §Parameter Estimation specifies, "
      "which is **not** how tests 1-5 in this project did it. Same datasets, "
      "dates, reconstruction, coherence filter and gap handling as everything "
      "else here.")
    A("")
    A("Levels are **ticks from the mid**, closest = 1: "
      "`d = max(1, (|2p − b − a| + 1) // 2)`. Level 1 may be a tick *inside* "
      "the spread and therefore empty — that is the model's geometry.")
    A("")
    A("**L is per dataset**, as the note allows ('not estimated but manually "
      "chosen'). One tick is 0.0155 bps on Kraken BTC and 1.35 bps on Kraken "
      "SOL, so a single L would either truncate the depth hump or run past the "
      "data. Each L is set from two measurements on that feed's own snapshots: "
      "where 90% of the resting size sits, and how far the published window "
      "reaches.")
    A("")
    A("| dataset | L | 90% of resting size within | window reaches | "
      "V̄ peaks at |")
    A("|---|---|---|---|---|")
    for ds in C.DATASETS:
        t, d = tabs[ds.key], diags[ds.key]
        sp = _shape(t, d)
        hump = sp["hump_level"]
        cum = t.Vbar_l.cumsum() / t.Vbar_l.sum()
        p90 = int(t.level[cum.searchsorted(0.9)]) if len(t) else 0
        A(f"| {ds.label} | {ds.santafe_L} | {p90} ticks | "
          f"{d['published_window_depth_ticks']:.0f} ticks | "
          f"**level {hump}** ({hump * ds.tick_size:.4g} USD, "
          f"{hump * ds.tick_size / d['mean_mid'] * 1e4:.2f} bps) |")
    A("")

    # ---------------------------------------------------------------- scalars
    A("## Scalar parameters")
    A("")
    A("| dataset | q₀ | μ total /s | μ per side /s | T (s) | states | "
      "mean spread (ticks) | P(spread = 1 tick) |")
    A("|---|---|---|---|---|---|---|---|")
    for ds in C.DATASETS:
        d = diags[ds.key]
        A(f"| {ds.label} | {d['q0']:.6g} {ds.unit} | "
          f"{d['mu_total_per_sec']:.4g} | {d['mu_per_side_per_sec']:.4g} | "
          f"{d['T_seconds']:,.0f} | {d['states']:,} | "
          f"{d['mean_spread_ticks']:.3f} | {d['frac_time_spread_1_tick']:.1%} |")
    A("")
    A("`μ` counts orders **of size q₀**, so it is traded volume ÷ q₀ ÷ T, not "
      "the raw execution count. The note's estimators sum over both sides "
      "while its simulation writes `Λ(t) = 2μ + 2Σλ_l + Σν_l(V_l^b + V_l^a)`, "
      "so **the per-side column is what goes into the simulator**.")
    A("")

    # ---------------------------------------------------------------- levels
    A("## Per-level parameters")
    A("")
    for ds in C.DATASETS:
        t, d = tabs[ds.key], diags[ds.key]
        A(f"**{ds.label}** — q₀ = {d['q0']:.6g} {ds.unit}, "
          f"published window reaches {d['published_window_depth_ticks']:.0f} ticks")
        A("")
        A("| l | V̄_l (" + ds.unit + ") | V̄_l / q₀ | λ_l per side /s | "
          "ν_l /s | attributable |")
        A("|---|---|---|---|---|---|")
        want = sorted({1, 2, 3, 4, 5, 7, 10, 15, 20, 30, 50, 75, 100, 150, 200,
                       300, 400, int(t.level.max()), _pk(t, d),
                       _shape(t, d)["hump_level"],
                       _shape(t, d)["trough_level"]} & set(t.level))
        for r in t[t.level.isin(want)].itertuples():
            flag = "" if r.attributed_share >= MIN_ATTRIB else " ⚠"
            A(f"| {r.level} | {r.Vbar_l:,.4g} | {r.Vbar_l_in_q0:,.3g} | "
              f"{r.lambda_l_per_side_per_sec:.4g} | {r.nu_l_per_sec:.4g} | "
              f"{r.attributed_share:.1%}{flag} |")
        A("")
        A(f"*Selected levels; all {int(t.level.max())} are in "
          f"`santafe_levels.csv`. The peak row is included.*")
        A("")
        bad = t[t.attributed_share < MIN_ATTRIB]
        if len(bad):
            A(f"> ⚠ Levels {', '.join(str(int(x)) for x in bad.level)} lie at or "
              f"beyond this feed's published window, so part of the flow there "
              f"is unobserved and λ and ν are **lower bounds**. Use levels "
              f"1–{int(t[t.attributed_share >= MIN_ATTRIB].level.max())} for "
              f"calibration.")
            A("")

    # ---------------------------------------------------------------- facts
    A("## The three facts")
    A("")
    A("**Fact 1 — mean book shape.** V̄_l above, and "
      "`fact1_book_shape_<key>.png`. In q₀ units it is literally the "
      "simulation's state vector at rest.")
    A("")
    for ds in C.DATASETS:
        from run_v2 import _shape_sentence
        t, d = tabs[ds.key], diags[ds.key]
        sp = _shape(t, d)
        A(f"- **{ds.label}** ({sp['shape'].replace('_', ' ')}) — "
          + _shape_sentence(ds, t, d, sp)
          + (f" In q₀ units that is {sp['peak_Vbar'] / d['q0']:.2f} at the "
             f"peak and {sp['hump_Vbar'] / d['q0']:.2f} at level "
             f"{sp['hump_level']}."))
    A("")

    A("**Fact 2 — diffusivity and volatility.** `fact2_volatility_<key>.png`, "
      "`santafe_volatility.csv`, `santafe_return_acf.csv`.")
    A("")
    A("| dataset | σ(0.1 s) | σ(300 s) | ratio | ACF lag 1 | max |ACF| lags 1-20 | "
      "white-noise band |")
    A("|---|---|---|---|---|---|---|")
    for ds in C.DATASETS:
        s, v = sigs[ds.key], vds[ds.key]
        lo = float(s.sigma_per_sqrt_s.iloc[0])
        hi = float(s.sigma_per_sqrt_s.iloc[-1])
        A(f"| {ds.label} | {lo:.4g} | {hi:.4g} | {hi / lo:.2f}× | "
          f"{v['acf_lag1']:+.4f} | {v['acf_abs_max_lags_1_20']:.4f} | "
          f"±{v['acf_white_noise_band']:.5f} |")
    A("")
    A("Per √second, not annualised. The note expects a diffusive price with "
      "an ACF near zero; where the signature plot is not flat, a simulator "
      "matching only the long-horizon plateau will be too predictable at short "
      "horizons.")
    A("")

    A("**Fact 3 — trades.** `fact3_trades_<key>.png`.")
    A("")
    A("| dataset | executions | raw rate /s | mean size | median size | "
      "μ total /s | μ per side /s |")
    A("|---|---|---|---|---|---|---|")
    for ds in C.DATASETS:
        d = diags[ds.key]
        A(f"| {ds.label} | {int(d['n_market_orders']):,} | "
          f"{d['trade_rate_per_sec']:.4g} | {d['mean_trade_size']:.4g} | "
          f"{d['median_trade_size']:.4g} | {d['mu_total_per_sec']:.4g} | "
          f"{d['mu_per_side_per_sec']:.4g} |")
    A("")

    # ------------------------------------------------------------ simulator
    A("## Drop-in parameters")
    A("")
    A("Per-side rates, the form `Λ(t) = 2μ + 2Σλ_l + Σν_l(V_l^b + V_l^a)` "
      "expects. Sizes in the asset's own base unit.")
    A("")
    for ds in C.DATASETS:
        t, d = tabs[ds.key], diags[ds.key]
        A("```python")
        A(f"# {ds.label}   {ds.dates[0]}..{ds.dates[-1]} UTC")
        A("import pandas as pd")
        A('lv = pd.read_csv("santafe_levels.csv").query(')
        A(f'    "exchange == {ds.exchange!r} and asset == {ds.asset!r}"')
        A(').sort_values("level")')
        A("")
        A(f"tick_size = {ds.tick_size!r}          # USD")
        A(f"L         = {int(t.level.max())}")
        A(f"q0        = {d['q0']:.8g}   # {ds.unit}, "
          + ("median raw limit-order size" if ds.is_l3
             else "PROXY: median positive level change"))
        A(f"mu        = {d['mu_per_side_per_sec']:.8g}   # per side, orders/s")
        A('lam       = lv["lambda_l_per_side_per_sec"].to_numpy()  # per side')
        A('nu        = lv["nu_l_per_sec"].to_numpy()')
        A("")
        A("# sanity targets")
        A('Vbar      = lv["Vbar_l"].to_numpy()   # ' + ds.unit
          + ", mean total bid+ask")
        A(f"peak_level             = {_pk(t, d)}")
        A(f"hump_level             = {_shape(t, d)['hump_level']}")
        A(f"profile_shape          = {_shape(t, d)['shape']!r}")
        A(f"mean_spread_ticks      = {d['mean_spread_ticks']:.4f}")
        A(f"p_spread_1_tick        = {d['frac_time_spread_1_tick']:.4f}")
        A(f"mean_trade_size        = {d['mean_trade_size']:.6g}")
        A(f"trade_rate_per_sec     = {d['trade_rate_per_sec']:.6g}")
        A(f"daily_volatility       = "
          f"{_daily_vol(ds):.6g}   # log return per day, from test 2")
        A("```")
        A("")

    # ------------------------------------------------------------- caveats
    A("## What these numbers rest on")
    A("")
    A("| dataset | events | q₀ basis | traded volume matched to a removal | "
      "cancellation split |")
    A("|---|---|---|---|---|")
    for ds in C.DATASETS:
        d = diags[ds.key]
        A(f"| {ds.label} | {'native L3 order events' if ds.is_l3 else 'L2 snapshot differencing (proxy)'} | "
          f"{d['q0_basis']} | {d['traded_qty_matched_share']:.1%} | "
          f"{'reliable' if d['cancel_split_reliable'] else '**not reliable**'} |")
    A("")
    A("1. **Coinbase has no order-level events.** The three streams are "
      "recovered by differencing consecutive coherent L2 states by price — the "
      "construction Cont, Stoikov and Talreja (2010 §3.2) use to count quote "
      "increases and decreases, and Cont, Kukanov and Stoikov (2014) use for "
      "order-flow imbalance from L1. It recovers **volumes** exactly unless two "
      "events at one price fall between snapshots, and every estimator in the "
      "note is a sum of q rather than a count, so the proxy is well matched to "
      "the task.")
    A("2. **q₀ is the exception**, because it is genuinely a per-order "
      "statistic. On Kraken it is the median raw `add` size. On Coinbase it is "
      "the median positive price-level change, which merges simultaneous "
      "same-price arrivals and so overstates the typical order. q₀ enters μ, λ "
      "and ν as a common 1/q₀, so it sets the unit rather than distorting the "
      "shape — but do not read Coinbase's q₀ as an order size.")
    A("3. **ν excludes executions by matching removals to the trade channel.** "
      "That works on Kraken (97-98% of traded volume finds a passive removal) "
      "and not on Coinbase (9-25%), where the collector conflates updates. On "
      "the Coinbase rows ν is therefore **non-executed depth removal per unit "
      "of size** and is biased up by the fills it still contains.")
    A("4. **Within-state netting.** An arrival and a cancellation at the same "
      "price between two coherent states cancel out and are not counted. "
      "Kraken averages "
      + ", ".join(f"{diags[ds.key]['book_rows_per_state']:.2f} book rows per "
                  f"state ({ds.label.split(' (')[0]})"
                  for ds in C.DATASETS if ds.is_l3)
      + ", so the effect is small there; on Coinbase each row is one state by "
        "construction.")
    A("5. **The two exchanges were sampled three weeks apart**, so any "
      "Kraken-Coinbase difference mixes venue with period.")
    A("")
    A("## Files")
    A("")
    A("| file | contents |")
    A("|---|---|")
    A("| `santafe_levels.csv` | V̄_l, λ_l, ν_l and the attributable share, per level and dataset |")
    A("| `santafe_scalars.csv` | q₀, μ, T, spread, trade and diffusivity diagnostics |")
    A("| `santafe_volatility.csv` | variance signature plot |")
    A("| `santafe_return_acf.csv` | return autocorrelation, lags 1-20 |")
    A("| `fact1_book_shape_<key>.png` | fact 1 |")
    A("| `fact2_volatility_<key>.png` | fact 2 |")
    A("| `fact3_trades_<key>.png` | fact 3 |")
    A("| `params_lambda_nu_<key>.png` | λ_l and ν_l |")
    A("| `compare_santafe_parameters.png` | all four datasets |")
    A("")
    return "\n".join(L) + "\n"


def write(tabs, diags, sigs, vds, out_dir) -> None:
    md = build(tabs, diags, sigs, vds)
    try:
        (out_dir / "santafe_v2.md").write_text(md, encoding="utf-8")
    except PermissionError:
        print("  ! santafe_v2.md is open in another program - not rewritten")
