# Kraken SOL/USD — Extended Santa Fe parameters

Estimated from Kraken L3 order events over **2026-08-05 to 2026-08-07 UTC** (3.00 days, 7,698,070 coherent book states), following `santa-fe.pdf` §Parameter Estimation.

- Tick size **0.01 USD**; mean mid over the sample **73.55 USD** (1 tick ≈ 1.36 bps).
- **Level `l` = ticks from the mid**, closest = 1: `l = max(1, (|2p − b − a| + 1) // 2)`. Level 1 is the touch when the spread is one tick, which it is 88% of the time.
- **L = 100**, chosen so the depth hump and its far side are both inside it. All 100 levels are fully observed: the 100-level feed window reaches 101 ticks.

## Scalars

| parameter | value | meaning |
|---|---|---|
| `q0` | **59.4126 SOL** | unit order size — median size of a raw limit order |
| `mu` | **0.0133711 / s** | market-order arrival, **per side**, in orders of size `q0` |
| `L` | 100 | levels, in ticks from the mid |
| `tick_size` | 0.01 USD | |

`mu` counts orders **of size q0**: it is traded volume ÷ q0 ÷ T, not the raw execution count (0.1629/s). The note's estimators sum over both sides while its `Λ(t)` carries explicit factors of 2, so the per-side value is the one to use.

## Per-level parameters

| l | V̄_l (SOL) | V̄_l / q0 | λ_l per side (/s) | ν_l (/s per SOL) |
|---|---|---|---|---|
| 1 | 390.8 | 6.58 | 1.216 | 0.005343 |
| 2 | 1,307 | 22 | 2.022 | 0.002832 |
| 3 | 1,920 | 32.3 | 1.58 | 0.001864 |
| 4 | 2,021 | 34 | 1.131 | 0.001183 |
| 5 | 1,822 | 30.7 | 0.8338 | 0.001058 |
| 6 | 2,740 | 46.1 | 6.549 | 0.004586 |
| 7 ←peak | 4,011 | 67.5 | 9.829 | 0.005033 |
| 8 | 2,526 | 42.5 | 4.413 | 0.003553 |
| 9 | 1,586 | 26.7 | 1.402 | 0.001685 |
| 10 | 1,590 | 26.8 | 1.099 | 0.001336 |
| 12 | 1,832 | 30.8 | 0.6868 | 0.0006734 |
| 15 | 1,893 | 31.9 | 1.483 | 0.001454 |
| 20 | 837.2 | 14.1 | 0.1534 | 0.0003155 |
| 25 | 612.6 | 10.3 | 0.09969 | 0.0004446 |
| 30 | 1,354 | 22.8 | 0.2793 | 0.0003706 |
| 40 | 604.4 | 10.2 | 0.1086 | 0.000262 |
| 50 | 88.77 | 1.49 | 0.005593 | 0.0002942 |
| 75 | 59.56 | 1 | 0.001871 | 4.034e-05 |
| 100 | 126.6 | 2.13 | 0.003529 | 2.101e-05 |

Selected rows; the full 100 are in the code block below and in `santafe_levels.csv`.

**Book shape.** Depth rises from 391 SOL at level 1 to **4,011 SOL at level 7** (0.07 USD from the mid, 9.5 bps), then falls to 127 by level 100. That hump is the main thing to reproduce.

## Drop-in

```python
# Kraken SOL/USD, 2026-08-05..2026-08-07 UTC
tick_size = 0.01          # USD
L         = 100             # levels, ticks from the mid
q0        = 59.412609    # SOL, unit order size
mu        = 0.01337107   # per side, orders/s

# limit-order arrival, per side, orders/s, level 1..L
lam = [
    1.21571, 2.02163, 1.58009, 1.13053, 0.833796, 6.54901, 9.82875, 4.4134, 1.40171, 1.099,
    0.867775, 0.686759, 0.724013, 1.01438, 1.48328, 0.240782, 0.185094, 0.142614, 0.132623, 0.153412,
    0.120958, 0.100621, 0.0930222, 0.0918856, 0.0996946, 0.122743, 0.188076, 0.18025, 0.120462, 0.279328,
    0.448426, 0.254824, 0.097588, 0.0489978, 0.0348533, 0.0349334, 0.0360027, 0.039435, 0.0450931, 0.108609,
    0.140567, 0.0542775, 0.0341965, 0.0409852, 0.0494874, 0.0392537, 0.0257913, 0.0182632, 0.00887414, 0.00559312,
    0.00254122, 0.00199027, 0.00156868, 0.00123922, 0.00179502, 0.00606784, 0.0253663, 0.0470769, 0.0738723, 0.10634,
    0.18597, 0.22233, 0.195674, 0.15266, 0.105773, 0.0674676, 0.0465911, 0.0247315, 0.0153903, 0.00927589,
    0.00382726, 0.00145125, 0.000780268, 0.000870134, 0.00187076, 0.000756786, 0.000515328, 0.000353934, 0.000432533, 0.000433977,
    0.0015508, 0.00359042, 0.0127922, 0.0297405, 0.0439494, 0.0787066, 0.117132, 0.1244, 0.116343, 0.0997107,
    0.0742558, 0.060555, 0.0384067, 0.0204167, 0.0096477, 0.0055322, 0.00349557, 0.00241701, 0.00316702, 0.00352879,
]

# cancellation, 1/(s * SOL), level 1..L
nu = [
    0.00534299, 0.00283194, 0.00186378, 0.00118286, 0.0010582, 0.00458593, 0.00503333, 0.00355266, 0.0016853, 0.00133612,
    0.000962117, 0.000673421, 0.000730142, 0.00111243, 0.00145351, 0.000827574, 0.000438318, 0.000377528, 0.000336455, 0.000315536,
    0.000275509, 0.000315597, 0.000306192, 0.000357795, 0.0004446, 0.000479695, 0.000343584, 0.000312926, 0.000299984, 0.000370644,
    0.000530947, 0.000548772, 0.000336355, 0.000219917, 0.000250162, 0.000367619, 0.000440729, 0.00037012, 0.000320111, 0.000261968,
    0.000213076, 0.000244535, 0.000237415, 0.000198489, 0.00016522, 0.00016887, 0.000210103, 0.000316791, 0.000320886, 0.00029419,
    0.00024892, 0.00015935, 0.000187696, 0.000147484, 0.000331563, 0.000453289, 0.000594593, 0.000407545, 0.000462544, 0.000446943,
    0.000377253, 0.00024467, 0.000270196, 0.000360144, 0.000307335, 0.000276007, 0.000338835, 0.000296467, 0.000343597, 0.000347501,
    0.000311465, 0.000171436, 5.54122e-05, 4.27591e-05, 4.03396e-05, 4.33406e-05, 1.85251e-05, 1.7128e-05, 2.75797e-05, 7.54635e-05,
    0.000180048, 0.000296044, 0.000378245, 0.000539405, 0.000540938, 0.000524753, 0.000380397, 0.000277456, 0.000244174, 0.000244837,
    0.000298195, 0.00025387, 0.000224456, 0.000226476, 0.000203107, 0.000137978, 8.09032e-05, 4.60279e-05, 4.2523e-05, 2.10138e-05,
]

# mean TOTAL (bid+ask) resting size, SOL, level 1..L - the shape to match.
# Initialise each side at Vbar/2.
Vbar = [
    390.77, 1306.87, 1920.07, 2021.4, 1821.87, 2740.16, 4010.91, 2525.63, 1586.41, 1590.33,
    1729.37, 1832.15, 1789.36, 1772.45, 1892.66, 1192.03, 914.553, 828.872, 822.419, 837.247,
    777.43, 696.984, 643.526, 611.672, 612.614, 750.277, 1030.63, 1144.39, 1139.9, 1353.62,
    1267.41, 789.379, 571.178, 446.948, 361.897, 294.583, 274.984, 312.415, 401.589, 604.392,
    687.842, 511.133, 430.753, 400.33, 391.015, 348.737, 250.441, 172.167, 117.823, 88.7694,
    68.4945, 62.8677, 60.4182, 60.5134, 64.9105, 76.6353, 146.262, 273.297, 383.547, 560.075,
    910.981, 1190.23, 1059.82, 810.207, 666.299, 498.327, 392.97, 255.375, 160.593, 102.924,
    71.7624, 64.1047, 55.6886, 62.7043, 59.5603, 54.8866, 53.5989, 50.2444, 52.867, 52.197,
    55.3879, 65.3307, 105.815, 138.417, 210.671, 358.185, 533.074, 652.524, 740.535, 661.417,
    529.11, 467.908, 359.948, 275.249, 203.822, 169.527, 151.746, 134.986, 132.018, 126.623,
]
```

## Wiring

```
Lambda(t) = 2*mu + 2*sum_l lam[l] + sum_l nu[l] * (V_bid[l] + V_ask[l])

next event at t + Exp(Lambda(t)), then pick:
  market order            prob 2*mu / Lambda                 random side, size q0
  limit order at level l  prob 2*lam[l] / Lambda             random side, size q0
  cancel at level l       prob nu[l]*(V_bid[l]+V_ask[l]) / Lambda
                                                            one order, side drawn
                                                            in proportion to V
```

`nu[l]` multiplies the **combined** bid+ask size at level `l`, which is how it was estimated — do not apply it per side. `lam` and `mu` are per-side and carry the explicit factor 2 above.

## Sanity targets

| target | value |
|---|---|
| mean spread | 1.122 ticks |
| P(spread = 1 tick) | 87.9% |
| trade rate | 0.1629 executions/s (42,223 over the sample) |
| mean trade size | 9.753 SOL |
| median trade size | 0.8731 SOL |
| daily volatility | 1.69% per day (realized, 5-min returns) |
| σ(1 s) | 5.3e-05 per √s |
| σ(300 s) | 5.98e-05 per √s |
| return ACF, lag 1 (1 s returns) | +0.061 |

σ(τ) rises 5.05e-05 → 5.98e-05 between 0.1 s and 300 s (1.18×), so the price is not exactly diffusive — the lag-1 autocorrelation of 1-second returns is +0.061 against a white-noise band of ±0.0039. The model will produce a flat signature plot and a zero ACF; that gap is expected and is not a calibration failure.

## Caveats

1. **ν excludes executions.** Removals are matched against the trade channel; 96.5% of traded volume finds a passive removal, so the cancellation/execution split is sound here.
2. **λ and ν come from differencing consecutive book states**, not from reading the raw event rows one at a time, so an arrival and a cancellation at the same price inside one packet net out. Both were cross-checked against the raw event stream (`check_kraken_strict_lambda.csv`, `check_kraken_strict_nu.csv`): λ agrees to 0.01% and ν to 0.02% in total volume, and both agree to three decimal places level by level. The netting is not material here.
3. **Both sides share parameters**, as the model assumes. λ and ν were estimated with bid and ask pooled; the note's model does the same.
4. **The peak at level 7 is one algorithm, not a crowd.** 51% of all arrival volume lands in levels 6–8, and 76% of that is a single repeated 1,500 SOL order that rests for 0.22 s and is executed 0.0006% of the time (2 fills in 323,635 orders), against 0.85% for every other size. It sits 6+ ticks behind the touch and the mid travels that far inside its lifetime only 0.0170% of the time, so this is geometry, not an anomaly. The same signature makes the spikes at levels 15 and 40. The profile reproduces on all three days, so it is safe to calibrate to — but λ and ν there describe quote churn, and V̄ there will overstate depth that a marketable order could actually reach. See `validation/Kraken_Sol_validation.md`.
5. **One three-day sample.** Daily volatility ranged 1.56%–1.81% across the three days, so treat the numbers as a central case rather than a tolerance.

Full estimation, all four markets and the method: `santafe_v2.md`.

