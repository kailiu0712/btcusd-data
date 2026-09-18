# Kraken SOL/USD — validation of the book shape and rates

The pooled profile has features sharp enough to look like artefacts: a spike at level 7, a cliff after level 15, and further spikes out past level 30. This re-estimates each of the three days **independently** — same estimator, same code path, previous day fed through as warmup — and then asks what the spikes are made of.

## 1. The profile reproduces day by day

| parameter | median day/pooled | p10 | p90 | worst day, levels 1–20 | worst day, levels 1–45 |
|---|---|---|---|---|---|
| V̄ | 1.000 | 0.68 | 1.25 | 1.22x | 1.34x |
| λ | 0.940 | 0.33 | 1.64 | 2.04x | 2.04x |
| ν | 0.990 | 0.49 | 1.58 | 1.87x | 1.94x |

Every wiggle in the pooled curve is present, in the same place, on all three days — see `kraken_sol_shape_by_day.png` and `kraken_sol_lambda_by_day.png`. The structure is not noise and not a reconstruction artefact. Beyond roughly level 45 the daily estimates do scatter, because the arrival rates there are small.

## 2. Per-day scalars

| | 2026-08-05 | 2026-08-06 | 2026-08-07 |
|---|---|---|---|
| coherent states | 2,775,025 | 2,269,980 | 2,653,063 |
| q₀ (SOL) | 55.00 | 53.22 | 77.10 |
| μ per side (/s) | 0.01469 | 0.01542 | 0.00979 |
| mean spread (ticks) | 1.122 | 1.127 | 1.116 |
| trade rate (/s) | 0.1661 | 0.1620 | 0.1606 |
| traded qty matched | 97.4% | 95.0% | 97.2% |

**One thing does move.** `q0` is 55.0, 53.2, 77.1 SOL on the three days — a 45% spread, driven by the third day. Because λ and ν are quoted in orders of size `q0`, that rescales both by the same factor without changing the shape of either. Against the pooled `q0` of 59.4 the three days run -7%, -10%, +30%, so treat it as a unit good to about a third either way, not a constant of nature.

## 3. What the level 6–8 spike actually is

- Levels 6–8 carry **50.8% of all limit-order arrival volume**.
- **75.7% of that is a single repeated order size: 1,500 SOL.** Elsewhere in the book the five most common sizes together account for only 21.5% of volume.
- Those orders live a median of **0.223 s** and **0.0006% of them ever trade** (2 of 323,635), against 0.85% for every other size and 0.018% for all orders resting at the same level.
- That is not mysterious once the geometry is checked. They sit 6–8 ticks from the mid while the spread is one tick most of the time, so the price has to travel about 6 ticks to reach them — which it does within a 0.223 s window only **0.0170%** of the time, in either direction. (p99 move over that window: 2 ticks.) They are also pulled when the price moves, which takes the realised rate below even that bound.
- It is not one session: the band splits 38% on 2026-08-05, 29% on 2026-08-06, 33% on 2026-08-07, and the busiest single hour is only 9.3% of it.
- It is not round-number clustering: arrival volume on round 10-cent prices is 10.1% inside the band against 10.0% outside it, where 10% is indifference (`kraken_sol_cent_grid.png`).

So the spike is one algorithm quoting a fixed size at a fixed distance from the mid and re-posting it several times a second. The same signature repeats further out — level 15 is 78% 1,300 SOL, level 40 is 73% 2,160 SOL — which is what produces the spikes at 15 and 40 (`kraken_sol_ladder_fingerprint.png`).

## 4. What this means for the simulator

The numbers are **reproducible**, so they are safe to calibrate to. What they are *not* is a description of executable liquidity.

| | |
|---|---|
| λ at levels 6–8 | dominated by quote churn; roughly 27% of it survives if the repeated size is stripped out |
| ν at the same levels | high for the same reason — the same orders being pulled |
| V̄ at the same levels | genuinely resting size, but held by orders that withdraw within a fraction of a second |

Two options, depending on what the simulator is for. If the goal is to reproduce the *message traffic* of this venue, keep the parameters as estimated. If the goal is to reproduce the *cost of trading* it, the flicker at levels 6–8 will overstate available depth, and it is worth re-estimating with orders of the dominant size excluded — at a 0.0006% execution rate they contribute almost nothing a marketable order could have hit.

## 5. How execution was measured

Worth stating, because the obvious method is wrong on this feed. A `delete` with `qty == 0` marks an order **fully consumed**, and that is how only 53% of trades appear; 78% coincide instead with a `modify` that reduces a resting order's size, which is a partial fill. Judging execution on deletes alone therefore undercounts it — by about 2.5× at every level here — and undercounts worst for large orders, which are least likely to be eaten whole. The rates above follow each order through every row carrying its `order_id`, treat any drop in its size as a removal, and call that removal an execution when a trade printed at the same price and resting side within a millisecond. Order ids are reused, so each life is delimited by its own `add`.

## 6. A caveat on lifetimes

Roughly **0%** of orders at a typical level are removed on the *same exchange timestamp* they arrived on. Those pairs do reach the book in different packets — they never share a `received_at_ns` — so the estimator counts both the arrival and the removal, which is why λ from packet differencing still matches λ from the raw event stream to 0.01%. But it means per-order lifetimes below the exchange clock's resolution are not measurable from this feed, and the median lifetimes in `kraken_sol_ladder_fingerprint.csv` are floored at zero for levels where most orders are in that bucket.

## Files

- `kraken_sol_cent_grid.png`
- `kraken_sol_dispersion.png`
- `kraken_sol_ladder_fingerprint.png`
- `kraken_sol_lambda_by_day.png`
- `kraken_sol_nu_by_day.png`
- `kraken_sol_shape_by_day.png`
- `kraken_sol_cent_grid.csv`
- `kraken_sol_ladder_fingerprint.csv`
- `kraken_sol_levels_by_day.csv`
- `kraken_sol_scalars_by_day.csv`

