Coding-agent prompt

Work only inside:

C:\Users\kai\liukh\CALM\Stylized facts\0917_vol_shape_trade

Do not modify files anywhere else.

All input data used by this task must come only from:

C:\Users\kai\liukh\CALM\Stylized facts\0917_vol_shape_trade\data

You may read/reference existing scripts elsewhere under Stylized facts to understand existing ingestion, packet reconstruction, book-update handling, trade parsing, or reusable functions, but do not modify those scripts and do not read raw data from outside the specified data directory.

The goal is deliberately narrow: produce clean, directly comparable results for three basic stylized facts:

average order-book shape;
mid-price volatility;
trade-volume distribution and stability over time.

Run the same methodology on:

Kraken L3:
    BTC/USD
    SOL/USD
    evaluation dates = 2026-08-05 through 2026-08-07 UTC

Coinbase L2:
    BTC/USD
    SOL/USD
    evaluation dates = 2026-08-24 through 2026-08-26 UTC

For Kraken only, 2026-08-04 may be used solely as reconstruction/snapshot warmup if required. No statistics from Aug 4 may enter the reported Aug 5–7 results. If warmup is unnecessary, ignore Aug 4.

Use exchange timestamps and UTC throughout.

Create separate output folders for figures and tables. Every plot must have its underlying exact values saved to CSV.

A. Data handling

For Kraken L3, reuse the existing validated reconstruction logic where possible.

Important:

raw L3 rows
→ process a complete packet
→ obtain a coherent book state
→ calculate bid/ask/mid
→ sample or aggregate statistics

Do not treat temporary intermediate states inside one packet as observable book states.

For Coinbase L2, use the existing correct L2 reconstruction logic available in the project. Only use coherent reconstructed states.

Before running the analysis, print/save a short data-audit table containing for each exchange × asset:

requested dates;
actual first/last timestamp used;
number of raw rows/messages;
number of reconstructed valid book states;
number of trades;
any gaps or missing periods;
whether warmup was required.

If a required dataset is absent, report that clearly rather than substituting another file.

TEST 1 — Average order-book shape

The objective is to measure how displayed size varies with distance from the best quote.

For every valid reconstructed book state, identify price levels by rank:

Bid L1 = best bid
Bid L2 = second-best bid
...
Ask L1 = best ask
Ask L2 = second-best ask
...

Use price levels, not individual L3 orders. For Kraken L3, aggregate all orders at the same price before defining a level.

1A. Top-10 shape

For each exchange × asset calculate:

$$ \bar q^{bid}_k=E[q^{bid}_{k,t}], \qquad \bar q^{ask}_k=E[q^{ask}_{k,t}], \qquad k=1,\ldots,10. $$

Produce one average-book-shape figure showing:

bid levels on the left;
ask levels on the right;
mid/reference center at zero;
average displayed size at each level.

Use level rank/distance from touch on the x-axis rather than absolute dollar prices so that averaging through time is meaningful.

Save exact values:

exchange
asset
side
level
mean_size
median_size
p25_size
p75_size
n_states

to CSV.

1B. Top-20 shape

Repeat identically for levels 1–20.

Produce a separate plot and CSV.

1C. Evolution over time

A three-day average may hide strong nonstationarity.

For top-10 levels, calculate hourly average displayed size separately for every level.

Produce a two-panel time-series figure:

panel 1: Bid L1–L10;
panel 2: Ask L1–L10.

Save:

hour
exchange
asset
side
level
mean_size

to CSV.

Also output a compact day-level summary showing whether average top-10 total depth changes materially across the three evaluation days.

For BTC report size in BTC; for SOL report size in SOL.

TEST 2 — Mid-price volatility robustness

Use reconstructed mid-price

$$ m_t=\frac{bestBid_t+bestAsk_t}{2}. $$

For Kraken, calculate the mid only from completed packet-boundary states.

Construct a regular clock-time mid-price series using previous-tick/as-of sampling within valid uninterrupted data segments. Never forward-fill across a known feed gap.

Evaluate horizons

$$ \tau\in \{0.1,0.25,0.5,1,2,5,10,20,30\}\text{ seconds} $$

where data resolution permits.

For each horizon calculate the following three volatility estimators.

2A. Price-change second-moment estimator — attached formula

Implement exactly:

$$ \boxed{ \sigma_{\Delta P}(\tau) = \sqrt{ \frac{ E[(m_{t+\tau}-m_t)^2] }{ \tau\,\bar m^2 } } } $$

where \(\bar m\) is the average mid price over the evaluation sample.

Plot:

$$ \tau \quad\text{vs}\quad \sigma_{\Delta P}(\tau). $$
2B. Log-return second-moment estimator

Define:

$$ R_{t,\tau} = \log m_{t+\tau}-\log m_t. $$

Calculate:

$$ \boxed{ \sigma_{R^2}(\tau) = \sqrt{ \frac{E[R_{t,\tau}^2]}{\tau} }. } $$

Plot:

$$ \tau \quad\text{vs}\quad \sigma_{R^2}(\tau). $$

This is the non-demeaned realized second-moment version.

2C. Demeaned return volatility

Using the same log returns:

$$ \boxed{ \sigma_{\mathrm{demeaned}}(\tau) = \sqrt{ \frac{ E[(R_{t,\tau}-E[R_{t,\tau}])^2] }{\tau} } = \frac{\mathrm{Std}(R_{t,\tau})}{\sqrt{\tau}}. } $$

Do not divide standard deviation by \(\tau\); divide by \(\sqrt{\tau}\).

Plot:

$$ \tau \quad\text{vs}\quad \sigma_{\mathrm{demeaned}}(\tau). $$

For all three plots, use the same horizons and save exact numbers to one CSV:

exchange
asset
tau_seconds
sigma_price_change
sigma_return_second_moment
sigma_return_demeaned
n_returns

The purpose is robustness comparison, not to force the three estimators to agree.

2D. Stability over time

For a simple time-varying validation, choose \(\tau=1s\) as the primary horizon and calculate each of the three volatility measures in hourly windows.

Produce one time-series figure with the three hourly estimates.

Also save daily estimates for each of the three evaluation days.

This should show whether one full-sample volatility number is representative or hides strong variation.

Do not annualize. Report units as return per \(\sqrt{\text{second}}\).

TEST 3 — Trade-volume distribution

Use actual trade/execution records from each dataset.

Do not infer trades from ordinary L2/L3 quantity changes unless the project's existing validated ingestion explicitly identifies those changes as executions.

For every exchange × asset, aggregate executed base-asset volume into 1-second clock bins:

$$ V_t = \sum_{\text{trades in second }t}q_i. $$

Include valid zero-trade seconds, so the statistic means actual volume per second rather than volume conditional on a trade occurring.

For BTC report BTC/s.
For SOL report SOL/s.

3A. Overall statistics

Report at minimum:

mean volume/sec;
median;
standard deviation;
p90;
p95;
p99;
maximum;
coefficient of variation;
fraction of seconds with zero volume;
total three-day volume.

Save to CSV.

3B. Distribution

Produce a histogram of 1-second volume:

$$ V_t. $$

Because the distribution may be heavy-tailed, make the plot readable without deleting outliers. If useful, show a second panel or log-y version, but keep the raw statistic unchanged.

3C. Evolution over time

Calculate hourly:

$$ \bar V_h = \text{mean 1-second volume during hour }h. $$

Plot the hourly volume-rate time series across all three days.

Also save daily mean/median/p95/p99.

The purpose is to determine whether a single overall mean is representative or whether volume is strongly time-varying.

Cross-market comparison

Run the identical pipeline for all available combinations:

Kraken BTC/USD
Kraken SOL/USD
Coinbase BTC/USD
Coinbase SOL/USD

Do not pool the exchanges or assets when estimating the main statistics.

After the individual outputs, create three compact comparison figures/tables:

Order-book shape comparison

Compare top-10 shape across the four datasets. Because BTC and SOL have different units, do not imply that raw BTC and SOL size are directly comparable; label units clearly.

Volatility comparison

Overlay the three volatility estimators versus \(\tau\) for each dataset in a clean comparison figure or small-multiple layout.

Trade-volume comparison

Compare time-series stability and distribution summaries, again keeping BTC/s and SOL/s clearly separated.

Required output structure

Create outputs under the working directory only, for example:

figures/
tables/
logs/

At minimum produce:

tables/data_audit.csv

tables/book_shape_top10.csv
tables/book_shape_top20.csv
tables/book_shape_hourly_top10.csv

tables/volatility_by_tau.csv
tables/volatility_hourly_1s.csv
tables/volatility_daily.csv

tables/trade_volume_summary.csv
tables/trade_volume_hourly.csv
tables/trade_volume_daily.csv

and the corresponding figures.

Use filenames that include exchange and asset where individual files are produced.

Final summary

Write a concise summary.md.

For each exchange × asset, answer only:

Book shape: does displayed depth generally rise, fall, or remain flat away from the touch, and is the three-day average stable over time?
Volatility: do the three estimators agree approximately, and is \(\sigma(\tau)\) stable across horizons or strongly horizon-dependent?
Trade volume: what is the average volume/sec, how heavy-tailed is the distribution, and is the full-sample mean representative across the three days?

Explicitly flag cases where:

$$ \text{time variation is large enough that a single mean is misleading.} $$

Do not add unrelated stylized facts or expand the analysis beyond these three questions.