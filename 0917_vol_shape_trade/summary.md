# Book shape, mid-price volatility and trade volume

Four datasets, one methodology, three questions. Kraken BTC/USD and SOL/USD are L3 order-by-order feeds reconstructed with the project's existing validated kernel over **2026-08-05 to 2026-08-07 UTC** (2026-08-04 fed through the book as warm-up, contributing no statistic). Coinbase BTC/USD and SOL/USD are L2 top-of-book images over **2026-08-24 to 2026-08-26 UTC**. Exchange timestamps, UTC, throughout. Nothing is pooled across exchanges or assets.

Every number below is in `tables/`; every plot's exact values are in the CSV of the same name. **`tables/summary_<exchange>_<asset>.csv` is the one-table-per-pair digest**: mean displayed size at levels 1-10 on each side, volatility at every configured horizon, and the trade-rate figures, all for a single market.

All three volatility estimators were measured and agree to within 0.7% at every horizon on every dataset, so the **headline figures quote 2A** (the price-change second moment) and one line carries all three. The four-panel `volatility_tau_*.png` and the three-line `volatility_hourly_1s_*.png` are kept as the evidence for that, and 2B and 2C are still in `volatility_by_tau.csv`.

## At a glance

| dataset | book shape, L1 → L10 | σ(1 s), per √s | daily σ | 3 estimators | σ(τ) across τ | mean volume | CV | zero-trade seconds |
|---|---|---|---|---|---|---|---|---|
| Kraken BTC/USD (L3) | falls then partly recovers, 0.25× | 3.44e-05 | 1.26% | agree closely (0.1%) | strongly horizon-dependent (1.43×) | 0.01389 BTC/s | 32.4 | 81.0% |
| Kraken SOL/USD (L3) | rises, 4.07× | 5.3e-05 | 1.69% | agree closely (0.1%) | mildly horizon-dependent (1.18×) | 1.595 SOL/s | 26.6 | 91.0% |
| Coinbase BTC/USD (L2) | falls then partly recovers, 0.84× | 8.39e-05 | 2.51% | agree closely (0.2%) | mildly horizon-dependent (1.22×) | 0.1108 BTC/s | 5.9 | 0.5% |
| Coinbase SOL/USD (L2) | rises, 12.19× | 0.000149 | 4.32% | agree closely (0.7%) | mildly horizon-dependent (1.12×) | 20.7 SOL/s | 7.4 | 42.1% |

## Kraken BTC/USD (L3)

*Headline: `sigma2A_vs_tau_kraken_btc.png`, `sigma2A_over_time_kraken_btc.png`, and the one-pair table `tables/summary_kraken_btc.csv`.*

*Both clocks: `book_shape_clocks_kraken_btc.png`, `tables/book_shape_clock_comparison.csv`.*

*Supporting figures: `book_shape_top10_kraken_btc.png`, `book_shape_top20_kraken_btc.png`, `book_shape_hourly_kraken_btc.png`, `volatility_tau_kraken_btc.png`, `volatility_hourly_1s_kraken_btc.png`, `trade_volume_distribution_kraken_btc.png`, `trade_volume_hourly_kraken_btc.png`.*

**Book shape.** Displayed size **drops sharply off the touch - level 2 holds only 0.19x the level-1 size - and then climbs back, reaching 0.25x level 1 by level 10**: level 1 averages 1.184 BTC (bid 0.8776, ask 1.491 — the ask side carries 1.70x the bid at the touch) and level 10 0.297 BTC, a ratio of 0.25. Over the three days, total top-10 depth varies by a factor of 1.27 between the quietest and busiest day and 3.0 between hours; the three-day average is therefore a fair summary of the level, though not of any individual hour.

**Volatility.** The three estimators **agree closely** - the widest relative spread between them at any horizon is 0.1%. σ(τ) is **strongly horizon-dependent**: 3.02e-05 at τ = 0.1 s against 4.32e-05 at τ = 30 s, a factor of 1.43 (rising with horizon). Hourly estimates at τ = 1 s span 16.9× and daily estimates 1.25×. **A single full-sample volatility number is misleading here.**

**Trade volume.** Mean 0.01389 BTC/s over 258,210 valid seconds (3,588 BTC in three days, 137,348 executions). The distribution is heavy: median 0, p99 0.1629 (12× the mean), max 163.2 (11,745× the mean), coefficient of variation 32.4, and 81.0% of seconds carry no trade at all. The typical execution is 0.000389 BTC against a mean of 0.0261, at 0.5 executions per second. Daily means span 1.33× and hourly means 35.3×. **The full-sample mean is not representative across the three days.**

## Kraken SOL/USD (L3)

*Headline: `sigma2A_vs_tau_kraken_sol.png`, `sigma2A_over_time_kraken_sol.png`, and the one-pair table `tables/summary_kraken_sol.csv`.*

*Both clocks: `book_shape_clocks_kraken_sol.png`, `tables/book_shape_clock_comparison.csv`.*

*Supporting figures: `book_shape_top10_kraken_sol.png`, `book_shape_top20_kraken_sol.png`, `book_shape_hourly_kraken_sol.png`, `volatility_tau_kraken_sol.png`, `volatility_hourly_1s_kraken_sol.png`, `trade_volume_distribution_kraken_sol.png`, `trade_volume_hourly_kraken_sol.png`.*

**Book shape.** Displayed size **rises** away from the touch: level 1 averages 195.1 SOL (bid 170.9, ask 219.4 — the ask side carries 1.28x the bid at the touch) and level 10 793.4 SOL, a ratio of 4.07. Over the three days, total top-10 depth varies by a factor of 1.06 between the quietest and busiest day and 1.9 between hours; the three-day average is therefore a fair summary of the level, though not of any individual hour.

**Volatility.** The three estimators **agree closely** - the widest relative spread between them at any horizon is 0.1%. σ(τ) is **mildly horizon-dependent**: 5.05e-05 at τ = 0.1 s against 5.96e-05 at τ = 30 s, a factor of 1.18 (rising with horizon). Hourly estimates at τ = 1 s span 4.1× and daily estimates 1.13×. **A single full-sample volatility number is misleading here.**

**Trade volume.** Mean 1.595 SOL/s over 258,209 valid seconds (411,809 SOL in three days, 42,223 executions). The distribution is heavy: median 0, p99 13.08 (8× the mean), max 9213 (5,777× the mean), coefficient of variation 26.6, and 91.0% of seconds carry no trade at all. The typical execution is 0.873 SOL against a mean of 9.75, at 0.2 executions per second. Daily means span 1.10× and hourly means 20.0×. The full-sample mean is representative at the daily level, but not within a day.

## Coinbase BTC/USD (L2)

*Headline: `sigma2A_vs_tau_coinbase_btc.png`, `sigma2A_over_time_coinbase_btc.png`, and the one-pair table `tables/summary_coinbase_btc.csv`.*

*Both clocks: `book_shape_clocks_coinbase_btc.png`, `tables/book_shape_clock_comparison.csv`.*

*Supporting figures: `book_shape_top10_coinbase_btc.png`, `book_shape_hourly_coinbase_btc.png`, `volatility_tau_coinbase_btc.png`, `volatility_hourly_1s_coinbase_btc.png`, `trade_volume_distribution_coinbase_btc.png`, `trade_volume_hourly_coinbase_btc.png`.*

**Book shape.** Displayed size **drops sharply off the touch - level 2 holds only 0.37x the level-1 size - and then climbs back, reaching 0.84x level 1 by level 10**: level 1 averages 0.1453 BTC (bid 0.1354, ask 0.1551 — the ask side carries 1.15x the bid at the touch) and level 10 0.1227 BTC, a ratio of 0.84. Over the three days, total top-10 depth varies by a factor of 1.09 between the quietest and busiest day and 2.1 between hours; the three-day average is therefore a fair summary of the level, though not of any individual hour.

> Levels 11-20 do not exist for this feed: it publishes 10 price levels per side. Test 1B is reported for the Kraken datasets only, and no Coinbase figure is extrapolated to fill it.

**Volatility.** The three estimators **agree closely** - the widest relative spread between them at any horizon is 0.2%. σ(τ) is **mildly horizon-dependent**: 7.49e-05 at τ = 0.1 s against 9.01e-05 at τ = 30 s, a factor of 1.22 (rising with horizon). Hourly estimates at τ = 1 s span 4.2× and daily estimates 1.41×. **A single full-sample volatility number is misleading here.**

**Trade volume.** Mean 0.1108 BTC/s over 254,790 valid seconds (28,223 BTC in three days, 4,507,443 executions). The distribution is heavy: median 0.002084, p99 1.601 (14× the mean), max 130 (1,174× the mean), coefficient of variation 5.9, and 0.5% of seconds carry no trade at all. The typical execution is 1e-08 BTC against a mean of 0.00626, at 17.7 executions per second. Daily means span 1.77× and hourly means 17.4×. **The full-sample mean is not representative across the three days.**

## Coinbase SOL/USD (L2)

*Headline: `sigma2A_vs_tau_coinbase_sol.png`, `sigma2A_over_time_coinbase_sol.png`, and the one-pair table `tables/summary_coinbase_sol.csv`.*

*Both clocks: `book_shape_clocks_coinbase_sol.png`, `tables/book_shape_clock_comparison.csv`.*

*Supporting figures: `book_shape_top10_coinbase_sol.png`, `book_shape_hourly_coinbase_sol.png`, `volatility_tau_coinbase_sol.png`, `volatility_hourly_1s_coinbase_sol.png`, `trade_volume_distribution_coinbase_sol.png`, `trade_volume_hourly_coinbase_sol.png`.*

**Book shape.** Displayed size **rises** away from the touch: level 1 averages 36.76 SOL (bid 39.56, ask 33.96 — the ask side carries 0.86x the bid at the touch) and level 10 448.2 SOL, a ratio of 12.19. Over the three days, total top-10 depth varies by a factor of 1.07 between the quietest and busiest day and 2.9 between hours; the three-day average is therefore a fair summary of the level, though not of any individual hour.

> Levels 11-20 do not exist for this feed: it publishes 10 price levels per side. Test 1B is reported for the Kraken datasets only, and no Coinbase figure is extrapolated to fill it.

**Volatility.** The three estimators **agree closely** - the widest relative spread between them at any horizon is 0.7%. σ(τ) is **mildly horizon-dependent**: 0.000141 at τ = 0.1 s against 0.000153 at τ = 30 s, a factor of 1.12 (rising with horizon). Hourly estimates at τ = 1 s span 6.0× and daily estimates 1.43×. **A single full-sample volatility number is misleading here.**

**Trade volume.** Mean 20.7 SOL/s over 254,832 valid seconds (5,274,718 SOL in three days, 825,142 executions). The distribution is heavy: median 0.08396, p99 365.7 (18× the mean), max 2.669e+04 (1,290× the mean), coefficient of variation 7.4, and 42.1% of seconds carry no trade at all. The typical execution is 0.674 SOL against a mean of 6.39, at 3.2 executions per second. Daily means span 1.84× and hourly means 48.4×. **The full-sample mean is not representative across the three days.**

## Across the four datasets

Figures: `compare_book_shape_top10.png`, `compare_volatility.png`, `compare_trade_volume.png`. Nothing below pools exchanges or assets, and BTC and SOL sizes are never put on one axis.

**Book shape splits by asset, not by venue.** Both BTC books carry less at level 10 than at the touch (Kraken 0.25x, Coinbase 0.84x) and both SOL books carry far more (Kraken 4.07x, Coinbase 12.19x). On the shared-scale panel the two SOL ladders sit 4-12x above their own touch while the two BTC ladders sit below it. The venue does not reorder that; the asset does.

**Volatility: the estimator choice does not matter, the horizon does.** The widest disagreement between 2A, 2B and 2C at any horizon on any of the four datasets is 0.7%, so the three are the same measurement here and nothing below depends on which is used. What does vary is the horizon: every one of the four rises with tau rather than falling, by factors of 1.12 to 1.43 between 0.1 s and 30 s. A falling curve is what bid-ask bounce produces, and it is absent on all four - consistent with ticks this fine (0.1 USD on a 64,000 USD asset is 0.016 bps). At tau = 1 s the four span 3.44e-05 to 0.000149 per sqrt-second, Kraken BTC/USD (L3) to Coinbase SOL/USD (L2), but the two exchanges were sampled three weeks apart, so that range mixes venue and period.

**Trade volume: the venues differ in what an execution *is*.** Coinbase BTC/USD records 4,507,443 executions against Kraken's 137,348 - 33x as many - for 8x the volume, because the median Coinbase execution is 1e-08 BTC, a single satoshi, against 0.000389 BTC on Kraken. Trade *counts* are therefore not comparable across these two venues; base volume is. The same split shows in the zero-volume share: 81% of Kraken BTC seconds carry no trade at all against 0.5% on Coinbase. Every one of the four is heavy-tailed - coefficients of variation 5.9 to 32.4 - and on every one the largest single second is over a thousand times the mean.

## Where a single mean is misleading

Flagged when hour-to-hour variation exceeds 3× or day-to-day variation exceeds 1.3×.

| dataset | quantity | day-to-day | hour-to-hour | flag |
|---|---|---|---|---|
| Kraken BTC/USD (L3) | top-10 depth | 1.27× | 3.0× | no |
| Kraken BTC/USD (L3) | volatility at 1 s | 1.25× | 16.9× | **yes** |
| Kraken BTC/USD (L3) | volume per second | 1.33× | 35.3× | **yes** |
| Kraken SOL/USD (L3) | top-10 depth | 1.06× | 1.9× | no |
| Kraken SOL/USD (L3) | volatility at 1 s | 1.13× | 4.1× | **yes** |
| Kraken SOL/USD (L3) | volume per second | 1.10× | 20.0× | **yes** |
| Coinbase BTC/USD (L2) | top-10 depth | 1.09× | 2.1× | no |
| Coinbase BTC/USD (L2) | volatility at 1 s | 1.41× | 4.2× | **yes** |
| Coinbase BTC/USD (L2) | volume per second | 1.77× | 17.4× | **yes** |
| Coinbase SOL/USD (L2) | top-10 depth | 1.07× | 2.9× | no |
| Coinbase SOL/USD (L2) | volatility at 1 s | 1.43× | 6.0× | **yes** |
| Coinbase SOL/USD (L2) | volume per second | 1.84× | 48.4× | **yes** |

## What was checked, and what it showed

Three checks, all reproducible from `src/`:

| check | what it tests | result |
|---|---|---|
| `logs/flush_equivalence.txt` | that reading full-depth states out of the kernel does not perturb it | quote tape **identical row for row** with and without the read-out splice (728,994 rows), and every kernel diagnostic identical: packets, rows consumed, crossed packets, ghost repairs, evictions, orphan deletes, snapshot blocks |
| `logs/shape_vs_snapshot.txt`, check A | that the rank ladder is extracted correctly | the top-20 sizes per side, rebuilt by a second independent route, match **400 / 400** sampled states exactly on both Kraken assets |
| `logs/shape_weighting.txt` | whether a 1 s clock grid is the right way to average the book | the grid recovers the exact dwell-weighted mean to within **0.6%** at every level (Coinbase, where it can be computed in closed form), and sampling 20x finer on Kraken moves no level by more than **0.8%**. Weighting by *event* instead is a different quantity, and it moves the headline level-10/level-1 ratio by **-15% to +16%** |
| `logs/shape_vs_snapshot.txt`, check B | the reconstruction against the exchange's own published book | over 35 snapshot blocks per asset, the published mean size lands inside the 95% band of 35 draws from the sampled states in **38 / 40** rank x side cells (BTC) and **39 / 40** (SOL) — which is what a 95% band should do |

One integrity check runs on every pass and is in `tables/data_audit.csv`: the kernel's own row counter equals the raw row count exactly (44,627,394 for Kraken BTC, 10,931,447 for SOL), so no row was silently skipped, and crossed packets after repair are **0** on both assets.

## Method, in one place

- **Kraken L3.** Raw rows → the project's existing kernel (`sfcore/book.py`, unmodified) → coherent packet-boundary state → best bid/ask/mid → sampling. Mid-packet states are never read: a marketable order is published as an aggressive add followed by the deletes it swept, so the book inside a packet is crossed most of the time. Full-depth states are read out by splicing an inert row at each sampling instant, which makes the kernel run its ordinary packet close; the splice was verified to leave the quote tape and every kernel diagnostic bit-identical (`logs/flush_equivalence.txt`).
- **Coinbase L2.** Each row already carries a coherent top-10 image from the collector's own book. Rows are used only if best bid < best ask, level-1 price and size are present and positive, and the ladder is strictly monotone over the levels present.
- **Book shape is reported on two clocks.** The headline tables and figures use the **time clock** - a sample every 1 s, so each counts for an equal slice of wall-clock time. The **event clock** samples every N-th book update instead, so each state counts once however briefly it held; it is in `book_shape_top10_event_clock.csv`, `book_shape_top20_event_clock.csv` and `book_shape_clock_comparison.csv`, and plotted per market in `book_shape_clocks_*.png`. The two are different quantities, not two estimates of one: the event clock moves the level-10/level-1 ratio by -15% to +18%, and not in the same direction on every feed, because an event is a book update on Kraken and mostly a trade on Coinbase.
- **Book shape** is sampled on a 1 s clock grid rather than per event, so a millisecond of frantic quoting does not outweigh a quiet second. Levels are price levels by rank; for Kraken the kernel aggregates every order resting at a tick before the level exists. That choice was checked, not assumed: the grid recovers the exact time-weighted mean to within 0.6%, and is converged (20x finer moves nothing), while event weighting answers a different question and moves the headline shape ratio by up to 16% — see `logs/shape_weighting.txt`. Time weighting is the one an arriving order cares about: it meets the book at a clock moment, not at a book-update moment.
- **Volatility** uses a 0.05 s previous-tick grid (fine enough that every required τ is an exact integer number of steps, including 0.25 s). Increments overlap. Nothing is forward-filled across a feed gap and no return straddles one. A gap is silence in the raw message stream, not absence of price movement, and the threshold is relative to each feed's own arrival rate — 10× its 0.9999 inter-message quantile, floored at 5 s — because these feeds differ by 35× in message rate. Units are return per √second; nothing is annualised.
- **Daily volatility**, the figure a simulator is tuned against, is reported in every `summary_<key>.csv` and in `daily_volatility_realized.csv`. It is the realized volatility of the mid inside each UTC day - the root of the summed squared 300-second log returns - averaged over the three days. Nothing is scaled up from a shorter horizon, which matters because sigma(tau) was measured here and is not flat; the CSV carries the sqrt-t shortcut alongside so the size of that error is visible. Intervals straddling a feed gap are dropped and the day is rescaled by the intervals actually used.
- **Trade volume** is executed base volume in 1 s clock bins from actual execution records — `event_type == "trade"` on Kraken, `is_trade` on Coinbase — never inferred from quantity changes. Zero-trade seconds are included; seconds inside a feed gap are excluded rather than counted as zero.

### Caveats that bound the comparison

1. **The two exchanges were sampled three weeks apart** (Kraken 5-7 Aug, Coinbase 24-26 Aug) at different price levels. Differences between them mix venue and period and cannot be separated from these samples.
2. **BTC sizes and SOL sizes share no units.** They are never plotted on one axis. The only cross-asset shape comparison is the panel where each book is divided by its own level-1 size.
3. **Coinbase book depth is 10 levels**, so there is no Coinbase top-20 shape.
4. **Coinbase book images ride on trade rows.** The collector materialises its book only when it writes a row, and most rows are trades, so the book-observation rate tracks the trade rate. On a trade row the attached image is the book as of *receipt*, stamped with the trade's exchange time — a sub-second shift that matters only at the shortest τ.
5. **Overlapping increments** mean `n_returns` overstates the independent sample size at long horizons. The counts are in the CSV; treat long-τ points as indicative.

## Data audit

| exchange   | asset   | feed   | requested_dates                  | first_timestamp_used                | last_timestamp_used                 |   raw_rows_total |   reconstructed_valid_book_states |   n_trades |   feed_gaps |   seconds_lost_to_gaps |   gap_threshold_s |   grid_coverage |   levels_published_per_side | warmup_required                                                      |
|:-----------|:--------|:-------|:---------------------------------|:------------------------------------|:------------------------------------|-----------------:|----------------------------------:|-----------:|------------:|-----------------------:|------------------:|----------------:|----------------------------:|:---------------------------------------------------------------------|
| Kraken     | BTC/USD | L3     | 2026-08-05 2026-08-06 2026-08-07 | 2026-08-05T00:00:00.410800+00:00    | 2026-08-07T23:59:58.936815340+00:00 |         44627394 |                            259193 |     137348 |           2 |                  989.2 |            10.593 |         0.99618 |                         100 | yes - 2026-08-04 fed through the book, no statistic from it reported |
| Kraken     | SOL/USD | L3     | 2026-08-05 2026-08-06 2026-08-07 | 2026-08-05T00:00:00.946845656+00:00 | 2026-08-07T23:59:58.328223514+00:00 |         10931447 |                            259190 |      42223 |           2 |                  990   |            23.714 |         0.99618 |                         100 | yes - 2026-08-04 fed through the book, no statistic from it reported |
| Coinbase   | BTC/USD | L2     | 2026-08-24 2026-08-25 2026-08-26 | 2026-08-24T01:13:29.475060+00:00    | 2026-08-26T23:59:59.874285+00:00    |          4645608 |                            254790 |    4507443 |           0 |                    0   |            15.849 |         0.98299 |                          10 | no                                                                   |
| Coinbase   | SOL/USD | L2     | 2026-08-24 2026-08-25 2026-08-26 | 2026-08-24T01:12:47.488457+00:00    | 2026-08-26T23:59:59.790452+00:00    |           931130 |                            254832 |     825142 |           0 |                    0   |           149.624 |         0.98315 |                          10 | no                                                                   |

`feed_gaps` counts stretches with no message at all for longer than `gap_threshold_s`, which is set per feed from its own arrival rate. Kraken's two gaps are the same collector outage on 2026-08-06 seen on both assets (960 s) plus one shorter break. Coinbase has none: its longest silences (12 s on BTC, 24 s on SOL) sit below its own threshold, because on that feed silence means nobody traded, not that the feed stopped. `grid_coverage` below 1 for Coinbase is the 1.2 h before the first message on 2026-08-24, not a gap.

Full audit, including gap counts, seconds lost, per-kernel diagnostics and per-feed notes: `tables/data_audit.csv`.

<!-- test4:begin -->

## Test 4 - level-by-level liquidity arrival, cancellation and turnover

For every price-level rank 1-10 on each side: how much quantity arrives, how much is removed, how much of the removal was bought rather than pulled, and how fast all of that runs relative to the quantity actually resting there. Same datasets, dates, reconstruction and gap handling as tests 1-3; the unit of observation is one coherent book state, and **every** one is visited rather than a sample, because a subsample cannot recover gross flow.

Figures: `level_flow_raw_<key>.png`, `level_flow_standardized_<key>.png`, `level_flow_hourly_<key>.png`, `compare_level_flow.png`. Tables: `level_flow_rates.csv`, `level_flow_rates_hourly.csv`, `level_flow_diagnostics.csv`.

These are arrival, removal and turnover rates of displayed quantity. They are **not** evidence about anyone's intent, and nothing below should be read as inferring it.

| dataset | raw flow L1 → L10 | standardised L1 → L10 | busiest level | removed per unit added, L1 | same, L10 |
|---|---|---|---|---|---|
| Kraken BTC/USD (L3) | roughly flat (0.78×) | rises (3.09×) | L4 (2.17/s) | 0.68 | 1.03 |
| Kraken SOL/USD (L3) | roughly flat (0.93×) | falls (0.23×) | L1 (0.694/s) | 0.87 | 0.97 |
| Coinbase BTC/USD (L2) | falls (0.56×) | falls (0.67×) | L2 (3.44/s) | 0.83 | 0.82 |
| Coinbase SOL/USD (L2) | rises (3.17×) | falls (0.26×) | L1 (0.684/s) | 0.89 | 1.08 |

**Away from the touch, in raw terms.** Raw quantity flow per second at level 10 relative to the touch goes both ways - higher on 1 of the four, lower on 3: Kraken BTC/USD 0.78×, Kraken SOL/USD 0.93×, Coinbase BTC/USD 0.56×, Coinbase SOL/USD 3.17×. Raw flow confounds how fast a level turns over with how much it holds, so on its own it settles nothing - which is what the standardisation is for.

**After standardising by resting depth,** the picture changes on every dataset:

- **Kraken BTC/USD (L3)** - turnover 0.631/s at L1 against 1.95/s at L10 (3.09×), peaking at L4. Arrival 0.375/s and removal 0.256/s at the touch; 0.962/s and 0.986/s at L10. Removed quantity per unit added runs 0.68 at L1 and 0.68-1.05 across the ten levels.
- **Kraken SOL/USD (L3)** - turnover 0.694/s at L1 against 0.16/s at L10 (0.23×), peaking at L1. Arrival 0.371/s and removal 0.323/s at the touch; 0.081/s and 0.0786/s at L10. Removed quantity per unit added runs 0.87 at L1 and 0.87-1.16 across the ten levels.
- **Coinbase BTC/USD (L2)** - turnover 2.07/s at L1 against 1.39/s at L10 (0.67×), peaking at L2. Arrival 1.13/s and removal 0.942/s at the touch; 0.764/s and 0.623/s at L10. Removed quantity per unit added runs 0.83 at L1 and 0.82-0.85 across the ten levels.
- **Coinbase SOL/USD (L2)** - turnover 0.684/s at L1 against 0.178/s at L10 (0.26×), peaking at L1. Arrival 0.362/s and removal 0.321/s at the touch; 0.0853/s and 0.0924/s at L10. Removed quantity per unit added runs 0.89 at L1 and 0.89-1.11 across the ten levels.

**Highest turnover.** On a depth-standardised basis the busiest level is Kraken BTC/USD L4, Kraken SOL/USD L1, Coinbase BTC/USD L2, Coinbase SOL/USD L1. Raw flow peaks elsewhere, which is the whole reason for standardising.

**Removal against arrival near the touch.** Removed quantity per unit added at L1: Kraken BTC/USD 0.68, Kraken SOL/USD 0.87, Coinbase BTC/USD 0.83, Coinbase SOL/USD 0.89. Removal here is cancellation **and** execution together, so this is not a cancel-to-add ratio. All four run below 1 at the touch, meaning more quantity was booked as arriving at L1 than as leaving it - which does not imply the touch grew over three days, because a rank is not a price: quantity that arrives at the touch and is still there when the price moves away departs from a deeper rank. The ratio is unaffected by the standardisation, since the exposure divides out of both sides.

**Stability.**

| dataset | hourly swing, λ_add | hourly swing, λ_removal | daily swing, λ_removal | single mean representative? |
|---|---|---|---|---|
| Kraken BTC/USD (L3) | 20.1× | 17.5× | 1.16× | at the daily level yes, within a day no |
| Kraken SOL/USD (L3) | 6.6× | 6.9× | 1.29× | at the daily level yes, within a day no |
| Coinbase BTC/USD (L2) | 9.3× | 10.2× | 1.65× | no - hour to hour it varies too much |
| Coinbase SOL/USD (L2) | 6.7× | 8.4× | 1.36× | no - hour to hour it varies too much |

Measured at L1, sides pooled, over the 72 evaluation hours and the three days. All ten levels are in `level_flow_rates_hourly.csv`.

**Consistency across venue and asset.** The standardised profile does **not** point the same way on all four, so it is not a single cross-market regularity. Venue and asset cannot be separated cleanly here in any case: the two exchanges were sampled three weeks apart, so any Kraken-Coinbase difference mixes venue with period.

**What the split rests on.**

| dataset | states visited | book rows per packet | traded quantity matched to a removal | fill-match tolerance | flow unattributed at the window edge |
|---|---|---|---|---|---|
| Kraken BTC/USD (L3) | 23,369,939 | 1.38 | 97.6% | 1 ms | 0.0% |
| Kraken SOL/USD (L3) | 7,698,070 | 1.02 | 96.5% | 1 ms | 0.0% |
| Coinbase BTC/USD (L2) | 4,642,511 | 1.00 | 9.6% | 1 ms | 32.2% |
| Coinbase SOL/USD (L2) | 930,719 | 1.00 | 24.7% | 1 ms | 29.4% |

Removals that cannot be matched to a trade are counted as cancellations, so a low matched share moves quantity from the executed column into the cancelled one. On Coinbase the book image rides on whatever row the collector next writes, so the two channels are not on the same clock to the millisecond and the tolerance has to be looser - see `logs/test4_fill_tolerance.txt`. Where the matched share is well below 1, read the cancellation figures as **non-executed depth removal** rather than as pure cancellation.

**That censoring is not uniform across levels, and it runs the same way as the result.** On Coinbase the share of observed movement that could be attributed falls from about 0.95-1.00 at L1 to 0.25-0.28 at L10, so the deep-level rates there are **lower bounds**, and the apparent decline in turnover with depth on Coinbase is partly this censoring rather than the book. Treat Coinbase L1-L5 as measured, L6-L7 as indicative and L8-L10 as censored; the per-level shares are in `flow_attributed_share`. Kraken attributes 1.00 at every one of the ten ranks, so its profile is not affected.

**Why arrival and removal need not balance at a given rank.** They balance exactly at a given *price* - every order that arrives leaves eventually - but a rank is not a price. An order posted at the touch that is still resting when the price moves away books its arrival at L1 and its departure at L3. A rank that runs add-heavy is one the book tends to move away from after quantity lands there; a remove-heavy rank is one it tends to move toward. This is why the ratio is reported per level rather than assumed to be one.

Coinbase publishes ten levels, so a price can leave the visible window when the book moves; that is not a cancellation, and quantity at prices outside the overlap of two consecutive windows is left unattributed rather than booked as flow. The share left out is in the table above and in `unattributed_qty_window_edge`. Kraken's window is 100 levels deep, so ranks 1-10 are effectively always inside it.

<!-- test4:end -->

<!-- test5:begin -->

## Test 5 - arrival and cancellation rates, Cont-Stoikov-Talreja

Cont, Stoikov and Talreja (2010), *A stochastic model for order book dynamics*, section 3.2. Same datasets, dates, reconstruction and gap handling as everything else here. The estimator is simpler than test 4's, and on this data it is better posed, for one reason: **it indexes levels by distance in ticks from the opposite best quote rather than by rank from the own-side touch**.

Figures: `cst_rates_<key>.png`, `compare_cst_rates.png`. Tables: `cst_rates.csv`, `cst_parameters.csv`.

### Why the coordinate fixed test 4's flat profile

In rank coordinates a price with no quantity does not exist and the ranks close up behind it, so "L2" means one tick away in a dense book and fifty in a sparse one. Averaging over three days mixes those together, which is what flattened test 4's standardised profile from L2 outward. In tick coordinates level *i* is the same price relative to the spread whether or not anything is resting there, and a thin book shows up as a small Q rather than as a compressed ladder.

It also removes the censoring that spoiled test 4 on Coinbase. Ten ticks is 1.00 USD on Kraken BTC and 0.10 USD on the other three, while the published windows reach 100 levels or about 8 USD - so distances 1-10 are fully observable on every feed, and nothing has to be left unattributed.

### Estimates

| dataset | λ(1) | λ(10) | θ(1) | θ(10) | θ(1)/θ(10) | μ | k | α |
|---|---|---|---|---|---|---|---|---|
| Kraken BTC/USD (L3) | 121.8 | 4.4 | 27.0 | 76.7 | 0.4× | 3.49 | 121.77 | 4.16 |
| Kraken SOL/USD (L3) | 56.2 | 15.6 | 142.6 | 7.8 | 18.4× | 0.25 | 64.67 | 0.35 |
| Coinbase BTC/USD (L2) | 76.5 | 1.2 | 46.2 | 76.4 | 0.6× | 84.71 | 76.42 | 3.17 |
| Coinbase SOL/USD (L2) | 26.0 | 24.0 | 101.0 | 7.0 | 14.4× | 10.27 | 27.26 | -0.04 |

All rates are **events per minute**, the paper's units, so they can be read directly against its Table 2 (Sky Perfect Communications, Tokyo Stock Exchange): λ falls 1.85 → 0.77 over i = 1..5, θ runs 0.71-0.47, μ = 0.94, k = 1.92, α = 0.52. That is a different market in a different decade and is quoted for shape only - it is not a target and no parameter here is tuned toward it.

**Cancellation splits by asset, not by venue: it falls away from the touch on both SOL books and rises on both BTC books.** The paper's shape - fastest at the touch - holds for Kraken SOL/USD and Coinbase SOL/USD, and is inverted for Kraken BTC/USD and Coinbase BTC/USD.

- **Kraken BTC/USD (L3)** — θ rises from 27.0/min at one tick to 76.7/min at ten (2.8× up). At the touch that is 0.45 times the resting quantity cancelled per second. λ goes 121.8 → 4.4/min (0.04×), and Q collapses from 4.18 to 0.08 limit-order units.
- **Kraken SOL/USD (L3)** — θ falls from 142.6/min at one tick to 7.8/min at ten (18.4× down). At the touch that is 2.38 times the resting quantity cancelled per second. λ goes 56.2 → 15.6/min (0.28×), and Q builds from 0.35 to 2.07 limit-order units.
- **Coinbase BTC/USD (L2)** — θ rises from 46.2/min at one tick to 76.4/min at ten (1.7× up). At the touch that is 0.77 times the resting quantity cancelled per second. λ goes 76.5 → 1.2/min (0.02×), and Q collapses from 1.76 to 0.01 limit-order units.
- **Coinbase SOL/USD (L2)** — θ falls from 101.0/min at one tick to 7.0/min at ten (14.4× down). At the touch that is 1.68 times the resting quantity cancelled per second. λ goes 26.0 → 24.0/min (0.92×), and Q builds from 0.26 to 3.58 limit-order units.

**The split is the tick.** Kraken BTC quotes a 0.1 USD tick on a 64,000 USD asset and Coinbase BTC a 0.01 tick on 78,000, so one tick is well under a basis point and the spread is one tick almost all the time. Essentially every resting order and every arrival therefore sits at i = 1, and levels 2-10 are close to empty — Q falls to 0.08 and 0.01 limit-order units respectively. On the SOL books one tick is a far coarser fraction of the price, the first ten ticks hold real quantity, and the CST picture appears as the paper draws it.

> Where Q is that small, θ is a ratio of two small numbers: it is the cancellation rate of the handful of fleeting orders that do appear there, and it is both genuinely high and statistically fragile. The rising θ on the BTC books should be read as "deep levels are transient", not as a precisely estimated rate.

**Arrival.** λ(10)/λ(1) is Kraken BTC/USD 0.04×, Kraken SOL/USD 0.28×, Coinbase BTC/USD 0.02×, Coinbase SOL/USD 0.92× — again the two BTC books collapse and the two SOL books do not. The fitted power-law exponents are Kraken BTC/USD α = 4.16, Kraken SOL/USD α = 0.35, Coinbase BTC/USD α = 3.17, Coinbase SOL/USD α = -0.04, against 0.52 in the paper — so the steep arrival decay CST fit on Tokyo equities is not what these books do over the first ten ticks.

Between them the two rates produce the book shape test 1 measured from the other direction, and they reproduce its split. On the SOL books orders arrive at a broadly similar rate across the first ten ticks but survive far longer a few ticks back, so quantity accumulates with depth — which is the rising ladder test 1 found. On the BTC books both arrival and survival collapse past the first tick, so quantity does not accumulate — which is the falling ladder test 1 found. Nothing here says why anyone cancels: these are arrival, removal and survival rates of displayed quantity, not evidence about intent.

### One deviation from the paper, measured rather than assumed

Taken literally, CST compare the size at distance *i* between consecutive quote rows. When the opposite best quote moves between two rows, distance *i* points at a different price in each, and the difference is the coordinate sliding rather than an order arriving or being cancelled. Their data is 5-level Tokyo equity quotes, where that is rarer than it is here.

Both are therefore computed: the paper's fixed-index comparison, and the same comparison between the *same price* in the two states. They are plotted together.

| dataset | opposite quote moved | λ(1) fixed vs anchored | λ(3) fixed vs anchored | θ(1) fixed vs anchored |
|---|---|---|---|---|
| Kraken BTC/USD (L3) | 0.6% of side-transitions | 121.8 vs 116.1 | 4.0 vs 3.2 | 27.0 vs 27.8 |
| Kraken SOL/USD (L3) | 0.6% of side-transitions | 56.2 vs 51.5 | 47.4 vs 48.8 | 142.6 vs 135.2 |
| Coinbase BTC/USD (L2) | 7.0% of side-transitions | 76.5 vs 62.0 | 3.9 vs 2.3 | 46.2 vs 65.8 |
| Coinbase SOL/USD (L2) | 14.8% of side-transitions | 26.0 vs 17.1 | 29.7 vs 31.0 | 101.0 vs 73.4 |

The two separate at one and two ticks and converge from three outward, which is what a coordinate anchored to the opposite quote should do. **Where they differ, the price-anchored column is the defensible number**; the fixed-index one is reported because it is what the paper specifies and what a reader reproducing it would get.

### What the split rests on

| dataset | states | mean limit order S_l | mean market order S_m | traded quantity matched | cancellation split reliable |
|---|---|---|---|---|---|
| Kraken BTC/USD (L3) | 23,369,939 | 0.2376 BTC | 0.02612 BTC | 59.6% | yes |
| Kraken SOL/USD (L3) | 7,698,070 | 382.4 SOL | 9.753 SOL | 93.9% | yes |
| Coinbase BTC/USD (L2) | 4,642,511 | 0.07846 BTC | 0.006261 BTC | 5.2% | no - see test 4 |
| Coinbase SOL/USD (L2) | 930,719 | 121 SOL | 6.393 SOL | 18.1% | no - see test 4 |

θ excludes executions by matching removals against the trade channel, the same attribution test 4 uses and with the same limitation: it works on Kraken and not on Coinbase, where the collector conflates updates. On the Coinbase rows θ is therefore **non-executed depth removal per resting order**, and it is biased upward by however much execution it still contains.

<!-- test5:end -->
