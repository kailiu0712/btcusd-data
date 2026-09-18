You are extending the existing Kraken BTC/USD L3 stylized-fact pipeline with a new module focused on liquidity refill, resiliency, and liquidation capacity under normal versus stressed market states.

The raw data are located at:

Kraken_bitcoin_l3

Reuse the existing validated Kraken L3 reconstruction logic already present in the repository. Do not create a separate book reconstruction path.

The goal is not merely to compare two calendar weeks. The primary research question is:

Given the market state immediately before a liquidation-like aggressive sell, how quickly and how reliably does usable bid-side liquidity return, and how does that change under locally stressed market conditions?

The outputs should be designed from the perspective of a Coinbase liquidation/risk desk and should also be directly comparable to published findings in the market-microstructure literature.

1. Global data and reconstruction requirements

Use Kraken BTC/USD L3 data from Kraken_bitcoin_l3.

Reuse the existing reconstruction implementation that already handles:

packet-boundary processing;
top-100-level publication-window eviction;
silent scroll-out;
crossed/locked-book repair;
exchange snapshot validation;
aggressive-order reconstruction;
fill/trade alignment.

Use exchange timestamps for all event alignment and timing analysis.

Never calculate a book statistic in the middle of a packet.

For each aggressive-order event define:

$$ t^-=\text{last coherent book state immediately before the aggressive-order packet} $$

and

$$ t^+=\text{first coherent book state after all effects of that packet have been applied}. $$

The feed publishes only the top 100 price levels per side. Therefore:

label all relevant depth measures visible depth;
do not infer liquidity outside the publication window;
use 5 bps as the main depth/capacity band;
use 10 bps as robustness;
do not use \(>10\) bps as a primary result.

All requested plots must use ordinary linear axes, unless explicitly stated otherwise.

Do not smooth, transform, cherry-pick, or filter observations to force a literature-consistent pattern.

Save:

PNG/PDF figures;
CSV or Parquet result tables;
sample counts;
thresholds;
exclusions/censoring logs;
bootstrap confidence intervals where applicable.
2. Stress definition: primary design

Do not use “Jul 26–Aug 2 = stress” as the primary stress definition.

Instead, define a local pre-event liquidity stress state using only information observable strictly before the shock.

For each candidate aggressive sell at time \(t\), compute:

$$ \sigma_{60s} $$

= realized mid-price volatility over the preceding 60 s,

$$ |r_{60s}| $$

= absolute 60 s mid-price return,

$$ s_t $$

= current quoted spread in bps,

$$ D_{5bps,t} $$

= visible bid-side depth within 5 bps,

and optionally

$$ |OFI_{10s}| $$

= absolute OFI over the preceding 10 s.

All thresholds must be estimated from the full available Jul 5–Aug 5 2026 BTC/USD sample, not independently by regime.

Primary binary stress definition

Classify an event as locally stressed if at least 2 of these 3 conditions hold:

$$ \sigma_{60s}>Q_{80}, $$ $$ s_t>Q_{80}, $$ $$ D_{5bps,t}<Q_{20}. $$

Classify as normal if none of the three hold.

Events satisfying exactly one condition may be excluded from the clean primary binary comparison or shown as an intermediate regime.

Report counts for every category.

Continuous stress score

Also construct:

$$ S_t = z(\log \sigma_{60s}) + z(\log s_t) - z(\log D_{5bps,t}). $$

Use:

bottom 50% = normal;
top 20% = stress;
top 10% = extreme stress.

The primary plots should compare normal versus stress. Extreme stress should be shown where sample size is adequate.

Never define stress using the subsequent recovery outcome.

3. Secondary calendar/event validation

Retain the original calendar-week split as a robustness analysis:

Normal week:
2026-07-18 through 2026-07-24 UTC

Stress week:
2026-07-26 through 2026-08-02 UTC

Also create external-event labels:

Whipsaw / liquidation stress:
2026-07-29 through 2026-07-30 UTC

Directional downside stress:
2026-07-31 UTC

Thin-participation / crypto-specific stress:
2026-08-03 UTC

These are validation labels only.

The primary classification remains endogenous local liquidity stress.

Do not assume every timestamp within these external windows is stressed. Explicitly test whether Kraken's own:

$$ \sigma,\quad spread,\quad depth,\quad OFI $$

places those timestamps in the upper tail of the stress score.

4. Shock definitions

Use two shock definitions.

Shock A — literature-comparable volume shock

Use the pooled top 1% largest seller-initiated aggressive orders by BTC quantity, calculated over the whole analysis sample.

Do not calculate separate 99th-percentile thresholds for normal and stress.

Report:

common BTC threshold;
event counts;
size distribution by regime.

This definition is used primarily for comparability with Schnaubelt et al.

Shock B — liquidity-normalized impact shock

Define:

$$ q_t= \frac{Q_t}{D_{5bps,t^-}}. $$

Use:

$$ q_t>Q_{95}(q) $$

or another documented high-impact percentile.

Also record number of bid price levels consumed where identifiable.

Run the main results under Shock A and repeat the most important outputs under Shock B.

5. Censoring and contamination

For all post-event tests:

censor at a feed gap or reconnect;
censor at another major same-side shock;
report surviving observations at every horizon;
do not forward-fill across gaps;
do not interpret another large sell as natural recovery of the initial shock.

Use day-cluster bootstrap confidence intervals where computationally feasible.

TEST 1 — Normalized consumed-side refill curve

For every selected aggressive sell, calculate visible bid depth within 5 bps at:

$$ t^-, t^+, 50\text{ms}, 100\text{ms}, 250\text{ms}, 500\text{ms}, 1s, 2s, 5s, 10s, 30s. $$

Repeat using 10 bps as robustness.

Define:

$$ D^- = D_{5bps}(t^-), $$ $$ D^+ = D_{5bps}(t^+), $$ $$ L=D^- - D^+. $$

Retain only genuine depletion events:

$$ L>0. $$

Use a documented minimum-depletion threshold to avoid unstable denominators, e.g.

$$ L>0.1\text{ BTC} $$

or

$$ L/D^->1\%. $$

Define:

$$ \boxed{ G(\tau) = \frac{D(t+\tau)-D^+}{D^- -D^+} } $$

Do not clip \(G\).

Plot

Use a linear x-axis.

Plot median \(G(\tau)\):

normal;
stress;
extreme stress where feasible.

Add 25–75% bands.

Save mean, median, p25, p75, sample count and bootstrap CI by horizon.

Literature comparison

Primary references:

Large (2007), “Measuring the Resiliency of an Electronic Limit Order Book”
https://www.sciencedirect.com/science/article/pii/S1386418106000528

Obizhaeva & Wang (2013), “Optimal Trading Strategy and Supply/Demand Dynamics”
https://web.mit.edu/wangj/www/pap/ObizhaevaWang13.pdf

In the final summary explicitly write:

what Large/Obizhaeva–Wang identify as the relevant recovery mechanism;
their market/instrument and metric;
our market/instrument:
Kraken;
BTC/USD;
L3;
Jul 5–Aug 5 2026;
our measured refill curve;
whether the shape agrees;
whether the magnitude/timescale differs.

Do not imply numerical comparability when markets or definitions differ.

Example style:

Large (2007), using LSE order-book data, finds rapid but probabilistic replenishment following liquidity shocks. In Kraken BTC/USD during Jul–Aug 2026, we similarly observe monotone recovery in consumed-side visible depth, but the median \(T_{80}\) is ___ under normal states and ___ under stress. Thus the qualitative refill shape is consistent, while recovery speed differs materially.

TEST 2 — Recovery-time distribution

Using \(G(\tau)\), estimate:

$$ T_{50}, \quad T_{80}, \quad T_{90}. $$

Use highest feasible quote-stream temporal resolution.

Right-censor at:

30 s;
next major same-side shock;
data gap/reconnect.

Estimate:

$$ S_k(t)=P(T_k>t) $$

using Kaplan–Meier methodology.

Plot

Three linear-scale panels:

\(T_{50}\);
\(T_{80}\);
\(T_{90}\).

Report:

$$ P(T_k>1s), P(T_k>5s), P(T_k>10s), P(T_k>30s). $$

Show number-at-risk information where possible.

Literature

Large (2007)
https://www.sciencedirect.com/science/article/pii/S1386418106000528

The final literature-comparison table should explicitly state:

literature recovery horizon/probability finding;
our Kraken BTC/USD \(T_{50},T_{80},T_{90}\);
normal vs stress difference;
whether the same broad fast-recovery/long-tail pattern is found.
TEST 3 — Dynamic liquidation capacity / visible fill-rate

For every post-shock book state define:

$$ F(Q,c,\tau) = \min \left( 1, \frac{D_c(t+\tau)}{Q} \right). $$

Use:

$$ Q=\{1,2,5,10,20\}\text{ BTC} $$

and

$$ c=\{1,2,5,10\}\text{ bps}. $$

Primary emphasis: 5 and 10 bps.

Derive:

$$ Q^*_{90}(c,\tau) = \max\{Q:F(Q,c,\tau)\ge0.9\}. $$
Plot

For each \(c\):

x-axis = seconds since shock;
y-axis = visible fill fraction;
lines by \(Q\);
normal vs stress comparison.

Also create a Coinbase-facing summary plot:

$$ Q^*_{90}(5bps,\tau) $$

normal versus stress.

Literature

Obizhaeva & Wang (2013)
https://web.mit.edu/wangj/www/pap/ObizhaevaWang13.pdf

Also cite:

Alfonsi, Fruth & Schied (2010), “Optimal Execution Strategies in Limit Order Books with General Shape Functions”
https://arxiv.org/abs/0708.1756

For comparison, explain that these papers establish that optimal execution depends on dynamic book recovery/resilience. Our Kraken test converts that concept into a concrete visible-capacity metric:

$$ Q^*_{90}(c,\tau). $$

Clearly distinguish theoretical model predictions from empirical Kraken measurements.

TEST 4 — Add / cancel / execution decomposition

For each selected aggressive sell, examine consumed-side bid liquidity within 5 bps.

Construct:

$$ A(\tau) = \text{new bid-side limit volume added}, $$ $$ C(\tau) = \text{bid-side volume cancelled}, $$ $$ M(\tau) = \text{bid-side volume removed through executions}. $$

Use L3 lifecycle semantics:

new order = add;
quantity increase = incremental add;
non-trade reduction = cancellation;
fill-related reduction = execution;
never double-count a fill-related delete/modify as cancellation.

Use 500 ms bins from:

$$ -5s \rightarrow +30s. $$

Compute BTC/s.

Also define:

$$ N(\tau) = A-C-M. $$
Plot

Four panels:

additions;
cancellations;
executions;
net provision.

Normal vs stress, all linear-scale.

Literature

Clapham, Haferkorn & Zimmermann (2020), “Does Speed Matter? The Role of High-Frequency Trading for Order Book Resiliency”
https://onlinelibrary.wiley.com/doi/full/10.1111/jfir.12229

Biais, Hillion & Spatt (1995), “An Empirical Analysis of the Limit Order Book and the Order Flow in the Paris Bourse”
https://onlinelibrary.wiley.com/doi/10.1111/j.1540-6261.1995.tb05192.x

Lo & Hall (2015), “Resiliency of the Limit Order Book”
https://www.sciencedirect.com/science/article/pii/S0165188915001797

In the final comparison explicitly identify whether Kraken stress differs because of:

fewer additions;
more cancellations;
more continued executions;
or combinations thereof.

Example style:

Clapham et al. find that spread restoration can be very fast while depth replenishment occurs on a slower timescale. Kraken BTC/USD exhibits the same qualitative separation / does not exhibit the same separation: additions peak after ___ ms, while net usable depth recovers after ___ s.

TEST 5 — Persistent / effective refill

For every selected shock, identify new bid-side L3 orders posted within 5 bps during the first 1 s after the shock.

For each new order, track its original added quantity after:

$$ 50, 100, 500, 1000\text{ ms}. $$

Classify original quantity into:

resting;
executed;
cancelled.

Handle partial fill/cancel at quantity level.

Calculate:

$$ P_{\text{rest}}(h), \quad P_{\text{exec}}(h), \quad P_{\text{cancel}}(h). $$
Plot

Use either:

four horizon panels with stacked shares normal vs stress;

or

three fraction lines versus horizon.

All axes linear.

Literature

Lo & Hall (2015)
https://www.sciencedirect.com/science/article/pii/S0165188915001797

Clapham et al. (2020)
https://onlinelibrary.wiley.com/doi/full/10.1111/jfir.12229

The final literature comparison should explicitly discuss whether Kraken stress exhibits stronger defensive cancellation / fleeting liquidity than normal conditions.

If literature only supports a qualitative mechanism and not a directly comparable numeric statistic, say so.

TEST 6 — Spread resiliency after large trades

This is the closest direct replication of:

Schnaubelt, Rende & Krauss (2019), “Testing Stylized Facts of Bitcoin Limit Order Books”
https://www.mdpi.com/1911-8074/12/1/25

Use Shock A:

\text{pooled top 1% largest aggressive sells}.

Also generate an all-directions top-1% replication.

For every event calculate time-weighted quoted spread in bps over:

$$ [-300s,+300s]. $$

Sample on a regular 1-second clock grid.

Do not normalize away pre-event dynamics.

Plot

Linear axes:

x-axis: \(-300\) to \(+300\) seconds;
y-axis: quoted spread bps.

Plot:

local normal;
local stress;
extreme stress if feasible.

Add:

uncertainty bands;
\(t=0\) vertical line.
Recovery fit

Fit over a fixed interval such as:

$$ 0\text{–}60s $$

using

$$ s(\tau) = s_\infty+A e^{-\tau/T}. $$

Report:

\(T\);
\(T\ln 2\);
\(s_\infty\);
\(A\);
fit goodness.

Also report recovery to within 5% and 10% of pre-event spread baseline.

Literature comparison requirement

Schnaubelt et al. report a Coinbase BTC/USD spread-recovery time constant around 6.3 s in their historical sample.

The final report must explicitly compare:

Item	Literature	Our Kraken result
Venue	Coinbase	Kraken
Asset	BTC/USD	BTC/USD
Period	historical paper sample	Jul–Aug 2026
Shock selection	largest trades	pooled top-1% aggressive sells
Recovery metric	exponential spread recovery	same
Time constant	~6.3 s	measured \(T=\_\_\_\)
Qualitative shape	exponential-style recovery	same / different
Interpretation	benchmark	Kraken-specific result

Do not force Kraken toward 6.3 s.

Example language:

Schnaubelt et al. report an approximately exponential spread recovery for Coinbase BTC/USD, with \(T\approx6.3\) s. Kraken BTC/USD in Jul–Aug 2026 also shows an exponential-like recovery, but with \(T=\_\_\_\) s under normal states and \(T=\_\_\_\) s under stress. Thus the functional shape is similar while the recovery timescale is materially different.

6. External-event validation

Repeat key summaries for:

2026-07-29 to 2026-07-30
whipsaw / liquidation stress

2026-07-31
directional downside stress

2026-08-03
thin-participation / crypto-specific stress

For each report:

Shock A count;
Shock B count;
stress-score distribution;
refill metrics;
capacity metrics;
spread resiliency.

Do not call these periods “stressed” without first confirming that Kraken microstructure itself is extreme.

7. Required literature-vs-Kraken comparison deliverable

This is a mandatory deliverable, not an optional discussion section.

Create a dedicated output:

literature_vs_kraken_summary.md

and preferably also:

literature_vs_kraken_summary.csv

For every one of the six tests, include:

Field	Required content
Test	Name of our test
Literature	Full paper title and authors
Source link	Direct DOI / journal / open-access link
Literature market	Equity / BTC / venue / market where known
Literature sample period	If reported
Literature metric	Exact statistic / definition
Literature finding	Numeric result if directly stated
Kraken setup	BTC/USD, Kraken L3, Jul 5–Aug 5 2026
Kraken conditioning	Local normal / stress / extreme stress
Kraken metric	Same or closest comparable statistic
Kraken result	Numeric result with uncertainty
Shape comparison	same / broadly similar / different
Magnitude comparison	larger / smaller / not directly comparable
Interpretation	concise explanation
Comparability caveat	differences in venue, sample, measurement, shock definition, etc.

The prose should explicitly separate:

A. Direct replication

Same or nearly same metric.

Example:

Schnaubelt et al. estimate exponential spread resiliency on BTC/USD and report \(T\approx6.3\) s for Coinbase. Applying the same event-study structure to Kraken BTC/USD in Jul–Aug 2026 gives \(T=\_\_\_\) s in normal states and \(\_\_\_\) s in stressed states. The recovery shape is similar, but Kraken's stressed recovery is slower/faster.

B. Conceptual replication

Related mechanism but not identical metric.

Example:

Large (2007) finds rapid but probabilistic replenishment following LSE liquidity shocks. Our Kraken analysis uses normalized depleted-depth recovery \(G(\tau)\), which is not numerically identical to Large's specification. We nevertheless find the same qualitative pattern of rapid initial recovery followed by a slower tail / a materially different pattern.

C. Non-comparable findings

If there is no defensible direct numeric comparison, explicitly say:

“Qualitatively comparable only; numerical magnitudes should not be compared.”

Never manufacture a literature number merely to complete the table.

8. Literature source hierarchy

Prioritize the following sources in this order when interpreting results.

Foundational / highest priority

Biais, Hillion & Spatt (1995)
An Empirical Analysis of the Limit Order Book and the Order Flow in the Paris Bourse
https://onlinelibrary.wiley.com/doi/10.1111/j.1540-6261.1995.tb05192.x

Large (2007)
Measuring the Resiliency of an Electronic Limit Order Book
https://www.sciencedirect.com/science/article/pii/S1386418106000528

Obizhaeva & Wang (2013)
Optimal Trading Strategy and Supply/Demand Dynamics
https://web.mit.edu/wangj/www/pap/ObizhaevaWang13.pdf

Strong execution / LOB references

Alfonsi, Fruth & Schied (2010)
Optimal Execution Strategies in Limit Order Books with General Shape Functions
https://arxiv.org/abs/0708.1756

Lo & Hall (2015)
Resiliency of the Limit Order Book
https://www.sciencedirect.com/science/article/pii/S0165188915001797

Clapham, Haferkorn & Zimmermann (2020)
Does Speed Matter? The Role of High-Frequency Trading for Order Book Resiliency
https://onlinelibrary.wiley.com/doi/full/10.1111/jfir.12229

Crypto-specific benchmark

Schnaubelt, Rende & Krauss (2019)
Testing Stylized Facts of Bitcoin Limit Order Books
https://www.mdpi.com/1911-8074/12/1/25

If additional literature is used, prefer peer-reviewed, highly cited, foundational papers over blogs, working notes, or unverified secondary summaries.

9. Required diagnostics before interpreting regime effects

Produce:

quantity	normal	stress	extreme stress
number of shocks			
median shock BTC			
median \(Q/D_{5bps}\)			
median spread			
median \(D_{5bps}\)			
median 60s volatility			
median 60s return			

Also create shock-size-matched normal/stress comparisons.

Prefer matching/binning on:

$$ Q $$

and

$$ Q/D_{5bps}. $$

Do not interpret regime differences until shock severity imbalance is checked.

10. Final Coinbase-facing summary

Create a final section titled:

Liquidity Refill and Resiliency under Stress:
Literature Benchmarks versus Kraken BTC/USD

The summary must answer:

After a liquidation-like sell consumes visible bid liquidity, how quickly does it return?
How does the recovery-time distribution change in stressed states?
How quickly does 5-bp liquidation capacity recover?
Does stress cause:
fewer new orders,
more cancellations,
more follow-on execution,
or less durable refill?
Does spread recover faster than usable depth?
Which literature patterns are reproduced qualitatively?
Which published magnitudes differ on Kraken?
Are the differences plausibly due to:
crypto versus equities,
Kraken versus Coinbase,
modern 2026 liquidity conditions,
different shock definitions,
stress conditioning?
Do Jul 29–30, Jul 31, and Aug 3 correspond to genuinely stressed Kraken microstructure?
What does this imply for:
$$ \boxed{ \text{liquidation slice size} + \text{waiting time} + \text{acceptable impact budget} } $$

For each main result, use wording of the form:

Literature: [paper] finds [specific qualitative/numeric pattern] on [market/sample].
Kraken: applying the corresponding test to BTC/USD L3 during Jul–Aug 2026 gives [our result].
Comparison: the shape is similar/different; the magnitude is larger/smaller/not directly comparable.
TCA implication: [one-sentence consequence for liquidation design].

The goal is not to maximize agreement with the literature.

A credible result may be:

“The literature reports fast exponential spread recovery, while Kraken stress episodes exhibit a much longer recovery tail.”

That disagreement is itself economically meaningful and should be reported rather than tuned away.

11. Final output files

At minimum produce:

liquidity_refill_summary.md
literature_vs_kraken_summary.md
literature_vs_kraken_summary.csv
stress_definition_diagnostics.csv
shock_sample_diagnostics.csv

plus all six tests' figures and underlying result tables.

The most important scientific distinction throughout the output is:

$$ \boxed{ \text{literature benchmark} \neq \text{parameter target} } $$

Published findings are used to answer:

“Does Kraken BTC/USD exhibit the same broad mechanism or stylized shape?”

They are not values the analysis should be engineered to reproduce.