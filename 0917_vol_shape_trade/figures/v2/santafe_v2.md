# Extended Santa Fe calibration — v2

Estimated exactly as `santa-fe.pdf` §Parameter Estimation specifies, which is **not** how tests 1-5 in this project did it. Same datasets, dates, reconstruction, coherence filter and gap handling as everything else here.

Levels are **ticks from the mid**, closest = 1: `d = max(1, (|2p − b − a| + 1) // 2)`. Level 1 may be a tick *inside* the spread and therefore empty — that is the model's geometry.

**L is per dataset**, as the note allows ('not estimated but manually chosen'). One tick is 0.0155 bps on Kraken BTC and 1.35 bps on Kraken SOL, so a single L would either truncate the depth hump or run past the data. Each L is set from two measurements on that feed's own snapshots: where 90% of the resting size sits, and how far the published window reaches.

| dataset | L | 90% of resting size within | window reaches | V̄ peaks at |
|---|---|---|---|---|
| Kraken BTC/USD (L3) | 400 | 376 ticks | 405 ticks | **level 291** (29.1 USD, 4.51 bps) |
| Kraken SOL/USD (L3) | 100 | 72 ticks | 101 ticks | **level 7** (0.07 USD, 9.52 bps) |
| Coinbase BTC/USD (L2) | 350 | 297 ticks | 393 ticks | **level 204** (2.04 USD, 0.26 bps) |
| Coinbase SOL/USD (L2) | 10 | 10 ticks | 10 ticks | **level 10** (0.1 USD, 10.28 bps) |

## Scalar parameters

| dataset | q₀ | μ total /s | μ per side /s | T (s) | states | mean spread (ticks) | P(spread = 1 tick) |
|---|---|---|---|---|---|---|---|
| Kraken BTC/USD (L3) | 0.0777 BTC | 0.1781 | 0.08907 | 259,200 | 23,369,939 | 1.457 | 98.5% |
| Kraken SOL/USD (L3) | 59.4126 SOL | 0.02674 | 0.01337 | 259,199 | 7,698,070 | 1.122 | 87.9% |
| Coinbase BTC/USD (L2) | 0.04 BTC | 2.769 | 1.385 | 254,791 | 4,642,511 | 30.447 | 88.0% |
| Coinbase SOL/USD (L2) | 55.0022 SOL | 0.3763 | 0.1882 | 254,832 | 930,719 | 1.219 | 79.2% |

`μ` counts orders **of size q₀**, so it is traded volume ÷ q₀ ÷ T, not the raw execution count. The note's estimators sum over both sides while its simulation writes `Λ(t) = 2μ + 2Σλ_l + Σν_l(V_l^b + V_l^a)`, so **the per-side column is what goes into the simulator**.

## Per-level parameters

**Kraken BTC/USD (L3)** — q₀ = 0.0777 BTC, published window reaches 405 ticks

| l | V̄_l (BTC) | V̄_l / q₀ | λ_l per side /s | ν_l /s | attributable |
|---|---|---|---|---|---|
| 1 | 2.367 | 30.5 | 4.904 | 3.021 | 100.0% |
| 2 | 0.116 | 1.49 | 0.2414 | 3.617 | 100.0% |
| 3 | 0.09027 | 1.16 | 0.2425 | 4.385 | 100.0% |
| 4 | 0.09685 | 1.25 | 0.2481 | 4.161 | 100.0% |
| 5 | 0.09876 | 1.27 | 0.2548 | 4.282 | 100.0% |
| 7 | 0.05671 | 0.73 | 0.2277 | 7.22 | 100.0% |
| 8 | 0.04082 | 0.525 | 0.2385 | 10.78 | 100.0% |
| 10 | 0.04228 | 0.544 | 0.3381 | 15.23 | 100.0% |
| 15 | 0.07306 | 0.94 | 0.379 | 9.681 | 100.0% |
| 20 | 0.06897 | 0.888 | 0.3411 | 9.786 | 100.0% |
| 30 | 0.0557 | 0.717 | 0.3679 | 13.74 | 100.0% |
| 50 | 0.07805 | 1 | 0.3778 | 10.13 | 100.0% |
| 75 | 0.08562 | 1.1 | 0.3675 | 8.56 | 100.0% |
| 100 | 0.1059 | 1.36 | 0.3773 | 7.041 | 100.0% |
| 150 | 0.1445 | 1.86 | 0.3776 | 5.143 | 100.0% |
| 200 | 0.1531 | 1.97 | 0.2951 | 3.793 | 100.0% |
| 291 | 0.4056 | 5.22 | 0.4666 | 1.93 | 100.0% |
| 300 | 0.2434 | 3.13 | 0.177 | 1.537 | 100.0% |
| 400 | 0.3109 | 4 | 0.119 | 0.749 | 100.0% |

*Selected levels; all 400 are in `santafe_levels.csv`. The peak row is included.*

**Kraken SOL/USD (L3)** — q₀ = 59.4126 SOL, published window reaches 101 ticks

| l | V̄_l (SOL) | V̄_l / q₀ | λ_l per side /s | ν_l /s | attributable |
|---|---|---|---|---|---|
| 1 | 390.8 | 6.58 | 1.216 | 0.005343 | 100.0% |
| 2 | 1,307 | 22 | 2.022 | 0.002832 | 100.0% |
| 3 | 1,920 | 32.3 | 1.58 | 0.001864 | 100.0% |
| 4 | 2,021 | 34 | 1.131 | 0.001183 | 100.0% |
| 5 | 1,822 | 30.7 | 0.8338 | 0.001058 | 100.0% |
| 7 | 4,011 | 67.5 | 9.829 | 0.005033 | 100.0% |
| 10 | 1,590 | 26.8 | 1.099 | 0.001336 | 100.0% |
| 15 | 1,893 | 31.9 | 1.483 | 0.001454 | 100.0% |
| 20 | 837.2 | 14.1 | 0.1534 | 0.0003155 | 100.0% |
| 30 | 1,354 | 22.8 | 0.2793 | 0.0003706 | 100.0% |
| 50 | 88.77 | 1.49 | 0.005593 | 0.0002942 | 100.0% |
| 75 | 59.56 | 1 | 0.001871 | 4.034e-05 | 100.0% |
| 100 | 126.6 | 2.13 | 0.003529 | 2.101e-05 | 100.0% |

*Selected levels; all 100 are in `santafe_levels.csv`. The peak row is included.*

**Coinbase BTC/USD (L2)** — q₀ = 0.04 BTC, published window reaches 393 ticks

| l | V̄_l (BTC) | V̄_l / q₀ | λ_l per side /s | ν_l /s | attributable |
|---|---|---|---|---|---|
| 1 | 0.2751 | 6.88 | 1.954 | 19.13 | 94.5% ⚠ |
| 2 | 0.01384 | 0.346 | 0.2148 | 18.83 | 96.5% |
| 3 | 0.007532 | 0.188 | 0.1183 | 21.4 | 95.9% |
| 4 | 0.004994 | 0.125 | 0.0781 | 19.84 | 95.7% |
| 5 | 0.003127 | 0.0782 | 0.06657 | 26.56 | 96.1% |
| 7 | 0.002057 | 0.0514 | 0.04392 | 28.13 | 96.9% |
| 10 | 0.001852 | 0.0463 | 0.03929 | 27.87 | 96.3% |
| 15 | 0.00137 | 0.0342 | 0.03546 | 31.83 | 96.6% |
| 20 | 0.00131 | 0.0327 | 0.03631 | 35.35 | 95.8% |
| 30 | 0.001404 | 0.0351 | 0.03309 | 29.94 | 95.0% |
| 50 | 0.001411 | 0.0353 | 0.03528 | 33.92 | 96.0% |
| 75 | 0.001482 | 0.0371 | 0.03144 | 28.09 | 94.8% ⚠ |
| 100 | 0.001733 | 0.0433 | 0.05331 | 35.65 | 95.8% |
| 150 | 0.001356 | 0.0339 | 0.0283 | 31.38 | 93.6% ⚠ |
| 188 | 0.0008613 | 0.0215 | 0.02444 | 41.04 | 95.3% |
| 200 | 0.001539 | 0.0385 | 0.03627 | 30.06 | 93.7% ⚠ |
| 204 | 0.003095 | 0.0774 | 0.02351 | 12.41 | 85.6% ⚠ |
| 300 | 0.001834 | 0.0458 | 0.03024 | 25.63 | 89.6% ⚠ |
| 350 | 0.001605 | 0.0401 | 0.02703 | 28.36 | 86.7% ⚠ |

*Selected levels; all 350 are in `santafe_levels.csv`. The peak row is included.*

> ⚠ Levels 1, 24, 48, 52, 55, 56, 60, 63, 67, 69, 70, 74, 75, 76, 79, 80, 84, 86, 89, 90, 91, 92, 94, 96, 108, 109, 110, 119, 120, 124, 125, 132, 133, 136, 144, 146, 147, 148, 149, 150, 153, 159, 160, 161, 166, 168, 172, 173, 175, 178, 179, 185, 186, 187, 189, 192, 196, 198, 199, 200, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211, 212, 213, 214, 215, 216, 218, 219, 220, 221, 222, 223, 224, 225, 226, 227, 228, 229, 230, 231, 232, 233, 234, 235, 236, 237, 238, 239, 240, 241, 242, 243, 244, 245, 246, 247, 248, 249, 250, 251, 252, 253, 254, 255, 256, 257, 258, 259, 260, 261, 262, 263, 264, 265, 266, 267, 268, 269, 270, 271, 272, 273, 274, 275, 276, 277, 278, 279, 280, 281, 282, 283, 284, 285, 286, 287, 288, 289, 290, 291, 292, 293, 294, 295, 296, 297, 298, 299, 300, 301, 302, 303, 304, 305, 306, 307, 308, 309, 310, 311, 312, 313, 314, 315, 316, 317, 318, 319, 320, 321, 322, 323, 324, 325, 326, 327, 328, 329, 330, 331, 332, 333, 334, 335, 336, 337, 338, 339, 340, 341, 342, 343, 344, 345, 346, 347, 348, 349, 350 lie at or beyond this feed's published window, so part of the flow there is unobserved and λ and ν are **lower bounds**. Use levels 1–217 for calibration.

**Coinbase SOL/USD (L2)** — q₀ = 55.0022 SOL, published window reaches 10 ticks

| l | V̄_l (SOL) | V̄_l / q₀ | λ_l per side /s | ν_l /s | attributable |
|---|---|---|---|---|---|
| 1 | 72.42 | 1.32 | 0.7363 | 0.005224 | 100.0% |
| 2 | 220 | 4 | 0.6579 | 0.004236 | 100.0% |
| 3 | 401.3 | 7.3 | 0.7358 | 0.003641 | 99.9% |
| 4 | 566.2 | 10.3 | 0.8092 | 0.003213 | 99.8% |
| 5 | 696.9 | 12.7 | 0.8238 | 0.002937 | 99.5% |
| 7 | 833.4 | 15.2 | 0.7698 | 0.002192 | 96.4% |
| 10 | 892.3 | 16.2 | 0.6556 | 0.001694 | 40.6% ⚠ |

*Selected levels; all 10 are in `santafe_levels.csv`. The peak row is included.*

> ⚠ Levels 8, 9, 10 lie at or beyond this feed's published window, so part of the flow there is unobserved and λ and ν are **lower bounds**. Use levels 1–7 for calibration.

## The three facts

**Fact 1 — mean book shape.** V̄_l above, and `fact1_book_shape_<key>.png`. In q₀ units it is literally the simulation's state vector at rest.

- **Kraken BTC/USD (L3)** (touch hump) — Depth peaks at the touch (2.37 BTC), thins to 0.0408 at level 8, then rebuilds to 0.406 at level 291 - 29.1 USD out, 4.51 bps - before falling to 0.311 at level 400. In q₀ units that is 30.46 at the peak and 5.22 at level 291.
- **Kraken SOL/USD (L3)** (hump) — Depth rises from 391 SOL at level 1 to 4.01e+03 at level 7 - 0.07 USD out, 9.52 bps - then falls to 127 by level 100. In q₀ units that is 67.51 at the peak and 67.51 at level 7.
- **Coinbase BTC/USD (L2)** (touch hump) — Depth peaks at the touch (0.275 BTC), thins to 0.000861 at level 188, then rebuilds to 0.0031 at level 204 - 2.04 USD out, 0.26 bps - before falling to 0.0016 at level 350. In q₀ units that is 6.88 at the peak and 0.08 at level 204.
- **Coinbase SOL/USD (L2)** (hump) — Depth rises from 72.4 SOL at level 1 to 892 at level 10 - 0.1 USD out, 10.28 bps, and is still rising at the window edge. In q₀ units that is 16.22 at the peak and 16.22 at level 10.

**Fact 2 — diffusivity and volatility.** `fact2_volatility_<key>.png`, `santafe_volatility.csv`, `santafe_return_acf.csv`.

| dataset | σ(0.1 s) | σ(300 s) | ratio | ACF lag 1 | max |ACF| lags 1-20 | white-noise band |
|---|---|---|---|---|---|---|
| Kraken BTC/USD (L3) | 3.018e-05 | 4.492e-05 | 1.49× | +0.0933 | 0.0933 | ±0.00394 |
| Kraken SOL/USD (L3) | 5.053e-05 | 5.977e-05 | 1.18× | +0.0605 | 0.0605 | ±0.00394 |
| Coinbase BTC/USD (L2) | 7.491e-05 | 8.827e-05 | 1.18× | +0.0828 | 0.0828 | ±0.00396 |
| Coinbase SOL/USD (L2) | 0.0001408 | 0.0001489 | 1.06× | +0.0430 | 0.0430 | ±0.00396 |

Per √second, not annualised. The note expects a diffusive price with an ACF near zero; where the signature plot is not flat, a simulator matching only the long-horizon plateau will be too predictable at short horizons.

**Fact 3 — trades.** `fact3_trades_<key>.png`.

| dataset | executions | raw rate /s | mean size | median size | μ total /s | μ per side /s |
|---|---|---|---|---|---|---|
| Kraken BTC/USD (L3) | 137,348 | 0.5299 | 0.02612 | 0.0003891 | 0.1781 | 0.08907 |
| Kraken SOL/USD (L3) | 42,223 | 0.1629 | 9.753 | 0.8731 | 0.02674 | 0.01337 |
| Coinbase BTC/USD (L2) | 4,507,443 | 17.69 | 0.006261 | 1e-08 | 2.769 | 1.385 |
| Coinbase SOL/USD (L2) | 825,142 | 3.238 | 6.393 | 0.6738 | 0.3763 | 0.1882 |

## Drop-in parameters

Per-side rates, the form `Λ(t) = 2μ + 2Σλ_l + Σν_l(V_l^b + V_l^a)` expects. Sizes in the asset's own base unit.

```python
# Kraken BTC/USD (L3)   2026-08-05..2026-08-07 UTC
import pandas as pd
lv = pd.read_csv("santafe_levels.csv").query(
    "exchange == 'Kraken' and asset == 'BTC/USD'"
).sort_values("level")

tick_size = 0.1          # USD
L         = 400
q0        = 0.0777   # BTC, median raw limit-order size
mu        = 0.089070415   # per side, orders/s
lam       = lv["lambda_l_per_side_per_sec"].to_numpy()  # per side
nu        = lv["nu_l_per_sec"].to_numpy()

# sanity targets
Vbar      = lv["Vbar_l"].to_numpy()   # BTC, mean total bid+ask
peak_level             = 1
hump_level             = 291
profile_shape          = 'touch_hump'
mean_spread_ticks      = 1.4568
p_spread_1_tick        = 0.9848
mean_trade_size        = 0.0261214
trade_rate_per_sec     = 0.529892
daily_volatility       = 0.0126443   # log return per day, from test 2
```

```python
# Kraken SOL/USD (L3)   2026-08-05..2026-08-07 UTC
import pandas as pd
lv = pd.read_csv("santafe_levels.csv").query(
    "exchange == 'Kraken' and asset == 'SOL/USD'"
).sort_values("level")

tick_size = 0.01          # USD
L         = 100
q0        = 59.412609   # SOL, median raw limit-order size
mu        = 0.01337107   # per side, orders/s
lam       = lv["lambda_l_per_side_per_sec"].to_numpy()  # per side
nu        = lv["nu_l_per_sec"].to_numpy()

# sanity targets
Vbar      = lv["Vbar_l"].to_numpy()   # SOL, mean total bid+ask
peak_level             = 7
hump_level             = 7
profile_shape          = 'hump'
mean_spread_ticks      = 1.1215
p_spread_1_tick        = 0.8788
mean_trade_size        = 9.75348
trade_rate_per_sec     = 0.162898
daily_volatility       = 0.0168887   # log return per day, from test 2
```

```python
# Coinbase BTC/USD (L2)   2026-08-24..2026-08-26 UTC
import pandas as pd
lv = pd.read_csv("santafe_levels.csv").query(
    "exchange == 'Coinbase' and asset == 'BTC/USD'"
).sort_values("level")

tick_size = 0.01          # USD
L         = 350
q0        = 0.04   # BTC, PROXY: median positive level change
mu        = 1.3846035   # per side, orders/s
lam       = lv["lambda_l_per_side_per_sec"].to_numpy()  # per side
nu        = lv["nu_l_per_sec"].to_numpy()

# sanity targets
Vbar      = lv["Vbar_l"].to_numpy()   # BTC, mean total bid+ask
peak_level             = 1
hump_level             = 204
profile_shape          = 'touch_hump'
mean_spread_ticks      = 30.4470
p_spread_1_tick        = 0.8795
mean_trade_size        = 0.00626136
trade_rate_per_sec     = 17.6908
daily_volatility       = 0.0250558   # log return per day, from test 2
```

```python
# Coinbase SOL/USD (L2)   2026-08-24..2026-08-26 UTC
import pandas as pd
lv = pd.read_csv("santafe_levels.csv").query(
    "exchange == 'Coinbase' and asset == 'SOL/USD'"
).sort_values("level")

tick_size = 0.01          # USD
L         = 10
q0        = 55.00219   # SOL, PROXY: median positive level change
mu        = 0.18816369   # per side, orders/s
lam       = lv["lambda_l_per_side_per_sec"].to_numpy()  # per side
nu        = lv["nu_l_per_sec"].to_numpy()

# sanity targets
Vbar      = lv["Vbar_l"].to_numpy()   # SOL, mean total bid+ask
peak_level             = 10
hump_level             = 10
profile_shape          = 'hump'
mean_spread_ticks      = 1.2192
p_spread_1_tick        = 0.7924
mean_trade_size        = 6.39251
trade_rate_per_sec     = 3.23798
daily_volatility       = 0.0432019   # log return per day, from test 2
```

## What these numbers rest on

| dataset | events | q₀ basis | traded volume matched to a removal | cancellation split |
|---|---|---|---|---|
| Kraken BTC/USD (L3) | native L3 order events | median size of raw `add` rows (exact, per the note) | 96.5% | reliable |
| Kraken SOL/USD (L3) | native L3 order events | median size of raw `add` rows (exact, per the note) | 96.5% | reliable |
| Coinbase BTC/USD (L2) | L2 snapshot differencing (proxy) | median positive price-level size change (proxy: this feed has no order-level events) | 7.7% | **not reliable** |
| Coinbase SOL/USD (L2) | L2 snapshot differencing (proxy) | median positive price-level size change (proxy: this feed has no order-level events) | 24.7% | **not reliable** |

1. **Coinbase has no order-level events.** The three streams are recovered by differencing consecutive coherent L2 states by price — the construction Cont, Stoikov and Talreja (2010 §3.2) use to count quote increases and decreases, and Cont, Kukanov and Stoikov (2014) use for order-flow imbalance from L1. It recovers **volumes** exactly unless two events at one price fall between snapshots, and every estimator in the note is a sum of q rather than a count, so the proxy is well matched to the task.
2. **q₀ is the exception**, because it is genuinely a per-order statistic. On Kraken it is the median raw `add` size. On Coinbase it is the median positive price-level change, which merges simultaneous same-price arrivals and so overstates the typical order. q₀ enters μ, λ and ν as a common 1/q₀, so it sets the unit rather than distorting the shape — but do not read Coinbase's q₀ as an order size.
3. **ν excludes executions by matching removals to the trade channel.** That works on Kraken (97-98% of traded volume finds a passive removal) and not on Coinbase (9-25%), where the collector conflates updates. On the Coinbase rows ν is therefore **non-executed depth removal per unit of size** and is biased up by the fills it still contains.
4. **Within-state netting.** An arrival and a cancellation at the same price between two coherent states cancel out and are not counted. Kraken averages 2.90 book rows per state (Kraken BTC/USD), 2.41 book rows per state (Kraken SOL/USD), so the effect is small there; on Coinbase each row is one state by construction.
5. **The two exchanges were sampled three weeks apart**, so any Kraken-Coinbase difference mixes venue with period.

## Files

| file | contents |
|---|---|
| `santafe_levels.csv` | V̄_l, λ_l, ν_l and the attributable share, per level and dataset |
| `santafe_scalars.csv` | q₀, μ, T, spread, trade and diffusivity diagnostics |
| `santafe_volatility.csv` | variance signature plot |
| `santafe_return_acf.csv` | return autocorrelation, lags 1-20 |
| `fact1_book_shape_<key>.png` | fact 1 |
| `fact2_volatility_<key>.png` | fact 2 |
| `fact3_trades_<key>.png` | fact 3 |
| `params_lambda_nu_<key>.png` | λ_l and ν_l |
| `compare_santafe_parameters.png` | all four datasets |

