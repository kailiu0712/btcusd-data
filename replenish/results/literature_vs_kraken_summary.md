# Literature benchmarks versus Kraken BTC/USD

Each row asks whether Kraken shows the same mechanism or shape as a published result. No estimator in this module was pointed at a published value, and no literature number appears here that was not read out of a paper - where a source is outside this project's local corpus, the numeric field says so instead of carrying a plausible figure.

> literature benchmark != parameter target

## A. Direct replication

### Test 6 - spread recovery after a large trade - Schnaubelt, M., Rende, J. and Krauss, C.

- **Literature.** Schnaubelt, M., Rende, J. and Krauss, C. (2019), Testing Stylized Facts of Bitcoin Limit Order Books, Journal of Risk and Financial Management 12(1), 25. [Source](https://www.mdpi.com/1911-8074/12/1/25). BTC/USD; BitFinex, Coinbase and Bitstamp, Mar 2018 - Sep 2018 (two sub-periods).
- **Literature metric.** Average relative bid-ask spread in event time around the 1% largest trades, fitted with s(tau) ~ exp(-tau / T).
- **Literature finding.** Coinbase BTC/USD: T = 6.3 s (Figure A4 caption). BitFinex BTC/USD: T = 8.3 s, half-life 5.8 s; the average spread rises to roughly 2 bp immediately after the trade and returns to a pre-event level of about 1 bp (Figure 8a, Section 5.1.3). Mean Coinbase bid-ask spread over the whole sample is 0.1984 bp (Table A3, panel A).
- **Benchmark provenance.** read from the paper (local corpus)
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on all / normal / stressed.
- **Kraken metric.** Time-weighted quoted spread in bps on a one-second grid over [-300 s, +300 s] around the 1% largest trades, fitted with s(tau) = s_inf + A exp(-tau / T) over 0-60 s.
- **Kraken result.** All-direction top 1% trades, one-second grid: T = 4.59 s (half-life 3.18 s, R2 = 0.928), spread rising from 0.0719 bps to 0.3377 bps. Seller-initiated: normal T = 1.81 s, stressed T = 5.12 s. On the feed's own sub-second grid T = 0.43 s.
- **Shape.** same - a jump at the trade followed by exponential relaxation toward a level close to the pre-event baseline
- **Magnitude.** broadly similar (0.73x the published value)
- **Interpretation.** Kraken reproduces the published shape. The magnitude lands in the same range as the published value.
- **Caveat.** Closest comparison in the module. Differences that remain: Kraken versus Coinbase, a 0.1 USD tick versus Coinbase's 0.01 USD, 2026 versus 2018, and this test's separate reporting of seller-initiated and all-direction events.

## B. Conceptual replication

### Test 1 - depletion and refill of visible bid depth - Large, J.

- **Literature.** Large, J. (2007), Measuring the Resiliency of an Electronic Limit Order Book, Journal of Financial Markets 10(1), 1-25. [Source](https://www.sciencedirect.com/science/article/pii/S1386418106000528). equities; one stock, London Stock Exchange, 2002 (as reported in the citing paper).
- **Literature metric.** Probability-weighted resiliency: the rate at which a limit order book replenishes after a liquidity shock, estimated as a point-process intensity rather than as a depth ratio.
- **Literature finding.** Replenishment after a shock is rapid but only probabilistic - a shock is followed by full replenishment only part of the time. A half-life of about 20 s for one LSE stock is the figure quoted for this paper in Schnaubelt et al. (2019), p. 21.
- **Benchmark provenance.** quoted in Schnaubelt et al. (2019), local corpus
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on normal / stressed / score-extreme.
- **Kraken metric.** G(tau) = (D_5bps(t+tau) - D_5bps(t+)) / (D_5bps(t-) - D_5bps(t+)), median across shocks, unclipped.
- **Kraken result.** Median G(30 s) = 0.15 normal and 6.27 stressed; half the depletion returns in a median of 0.21 s, but 4% of shocks have not reached even that level within 30 s.
- **Shape.** same qualitative pattern - fast partial recovery followed by a long, probabilistic tail
- **Magnitude.** not directly comparable
- **Interpretation.** Kraken reproduces the published shape. The magnitudes are not on a common scale.
- **Caveat.** Different estimand. Large measures an event intensity; G is a normalised depth ratio. Venue, asset class and era all differ, and the 20 s figure is taken from a citing paper rather than from the source itself.

### Test 2 - recovery-time distribution - Large, J.

- **Literature.** Large, J. (2007), Measuring the Resiliency of an Electronic Limit Order Book, Journal of Financial Markets 10(1), 1-25. [Source](https://www.sciencedirect.com/science/article/pii/S1386418106000528). equities; one stock, London Stock Exchange, 2002 (as reported in the citing paper).
- **Literature metric.** Time to replenishment after a liquidity shock, treated as a random duration rather than a deterministic decay.
- **Literature finding.** Resiliency is probabilistic: a sizeable share of shocks are never fully replenished, so the useful summary is a distribution of recovery times, not a single constant.
- **Benchmark provenance.** no numeric benchmark extracted - source not in local corpus
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on normal / stressed.
- **Kraken metric.** Kaplan-Meier survivor function of T50, T80 and T90, right-censored at 30 s, the next same-definition shock, a feed gap, a snapshot reset or the end of a segment.
- **Kraken result.** T50 median 0.33 s normal versus 0.05 s stressed; P(T50 > 30 s) = 5% and 0% respectively.
- **Shape.** same - replenishment is a distribution with substantial never-recovered mass, not a deterministic decay
- **Magnitude.** not directly comparable
- **Interpretation.** Kraken reproduces the published shape. The magnitudes are not on a common scale.
- **Caveat.** The qualitative claim - recovery is a distribution with a heavy non-recovering mass - is directly testable; the specific estimator and market are not the same.

### Test 4 - order-flow decomposition of the refill - Clapham, B., Haferkorn, M. and Zimmermann, K.

- **Literature.** Clapham, B., Haferkorn, M. and Zimmermann, K. (2020), Does Speed Matter? The Role of High-Frequency Trading for Order Book Resiliency, Journal of Financial Research 43(4), 933-964. [Source](https://onlinelibrary.wiley.com/doi/full/10.1111/jfir.12229). equities; Deutsche Boerse Xetra, not verified.
- **Literature metric.** Order-book resiliency decomposed into the submission and cancellation flows that restore depth after a liquidity shock, with the contribution of fast traders separated out.
- **Literature finding.** Depth is restored mainly by new limit-order submissions arriving quickly after the shock, and faster participants supply a disproportionate share of that replenishment.
- **Benchmark provenance.** no numeric benchmark extracted - source not in local corpus
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on normal / stressed.
- **Kraken metric.** A(tau), C(tau), M(tau) and N = A - C - M in BTC/s, 500 ms bins from -5 s to +30 s, bid side within 5 bps.
- **Kraken result.** In the first 5 s after the shock, normal states add 15.45 BTC/s, cancel 14.43 BTC/s and execute 1.65 BTC/s; stressed states 19.31, 18.80 and 1.72 BTC/s respectively.
- **Shape.** same decomposition; submissions dominate the refill
- **Magnitude.** not directly comparable
- **Interpretation.** Kraken reproduces the published shape. The magnitudes are not on a common scale.
- **Caveat.** Same decomposition in spirit. The venue is an equity market with a different tick regime, and this feed carries no participant identifiers, so the fast-trader split cannot be reproduced.

### Test 4 - order-flow decomposition of the refill - Biais, B., Hillion, P. and Spatt, C.

- **Literature.** Biais, B., Hillion, P. and Spatt, C. (1995), An Empirical Analysis of the Limit Order Book and the Order Flow in the Paris Bourse, Journal of Finance 50(5), 1655-1689. [Source](https://onlinelibrary.wiley.com/doi/10.1111/j.1540-6261.1995.tb05192.x). equities; Paris Bourse (CAC40), 1991.
- **Literature metric.** Event-by-event taxonomy of order submissions, cancellations and trades, conditioned on the state of the book.
- **Literature finding.** Order flow is state-dependent: traders submit limit orders when the book is thin and the spread wide, and market orders when the book is thick and the spread tight - a diagonal effect.
- **Benchmark provenance.** no numeric benchmark extracted - source not in local corpus
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on normal / stressed.
- **Kraken metric.** The same three flows, measured as quantity rates around a shock.
- **Kraken result.** In the first 5 s after the shock, normal states add 15.45 BTC/s, cancel 14.43 BTC/s and execute 1.65 BTC/s; stressed states 19.31, 18.80 and 1.72 BTC/s respectively.
- **Shape.** same decomposition; submissions dominate the refill
- **Magnitude.** not directly comparable
- **Interpretation.** Kraken reproduces the published shape. The magnitudes are not on a common scale.
- **Caveat.** The taxonomy transfers; the 1991 Paris Bourse and a 2026 crypto venue share almost nothing else.

### Test 5 - durability of the refilled liquidity - Lo, D. K. and Hall, A. D.

- **Literature.** Lo, D. K. and Hall, A. D. (2015), Resiliency of the Limit Order Book, Journal of Economic Dynamics and Control 61, 222-244. [Source](https://www.sciencedirect.com/science/article/pii/S0165188915001797). equities; Australian Securities Exchange, not verified.
- **Literature metric.** Survival analysis of limit-order durations - the time between submission and execution or cancellation.
- **Literature finding.** Limit-order lifetimes are short with a heavy tail, and the hazard of cancellation depends on the state of the book, so resiliency measured as returned depth overstates usable liquidity.
- **Benchmark provenance.** no numeric benchmark extracted - source not in local corpus
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on normal / stressed.
- **Kraken metric.** P_rest, P_exec and P_cancel of the original quantity of new in-band bid orders at ages of 50, 100, 500 and 1000 ms.
- **Kraken result.** Of newly posted in-band bid quantity, 29% is still resting after 1 s in normal states and 10% in stressed ones; cancellation takes 71% and 88%.
- **Shape.** same - short lifetimes, with cancellation the dominant exit
- **Magnitude.** not directly comparable
- **Interpretation.** Kraken reproduces the published shape. The magnitudes are not on a common scale.
- **Caveat.** Same question, different summary: a share at fixed ages rather than a fitted hazard. Equity venue and sample differ.

### Test 6 - spread recovery after a large trade - Cummings, J. R. and Frino, A.

- **Literature.** Cummings, J. R. and Frino, A. (2010), Further analysis of the speed of response to large trades in interest rate futures, Journal of Futures Markets 30(2), 705-724. [Source](https://onlinelibrary.wiley.com/doi/10.1002/fut.20444). interest-rate futures; Sydney Futures Exchange, not verified.
- **Literature metric.** Time for the excess bid-ask spread to return to normal after a large block trade.
- **Literature finding.** Excess spreads after the largest block purchases recover on a scale of roughly 7 s, and recovery is faster for larger trades. Figure quoted in Schnaubelt et al. (2019), p. 21.
- **Benchmark provenance.** quoted in Schnaubelt et al. (2019), local corpus
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on all directions.
- **Kraken metric.** Fitted T and the time to return within 5% and 10% of the pre-event baseline spread.
- **Kraken result.** Time to return within 10% of the pre-event baseline: 67.8 s (within 5%: 88.8 s).
- **Shape.** same - fast return to a normal level
- **Magnitude.** larger (9.7x the published value)
- **Interpretation.** Kraken reproduces the published shape. The magnitude is larger on Kraken; the difference is economically meaningful and is reported rather than tuned away.
- **Caveat.** Interest-rate futures on an exchange with a different microstructure; the number is taken from a citing paper, not the source.

### Test 6 - spread recovery after a large trade - Gomber, P., Schweickert, U. and Theissen, E.

- **Literature.** Gomber, P., Schweickert, U. and Theissen, E. (2015), Liquidity Dynamics in an Electronic Open Limit Order Book: An Event Study Approach, European Financial Management 21(1), 52-78. [Source](https://onlinelibrary.wiley.com/doi/10.1111/j.1468-036X.2013.12010.x). equities; Deutsche Boerse Xetra (DAX), not verified.
- **Literature metric.** Event study of the Xetra Liquidity Measure around large trades.
- **Literature finding.** Depth takes materially longer to restore than the spread - about four minutes for liquidity costs at 10^5 EUR - and liquidity improves in the two to three minutes *before* a large trade. Both figures quoted in Schnaubelt et al. (2019), pp. 20-21.
- **Benchmark provenance.** quoted in Schnaubelt et al. (2019), local corpus
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on all / normal / stressed.
- **Kraken metric.** Spread recovery constant T against the depth recovery times T50, T80 and T90 from Test 2, and the pre-event spread path.
- **Kraken result.** Spread relaxes with T = 4.59 s, while 80% of depleted 5 bps bid depth is back within 0.34 s for the median shock and is still missing after 30 s for 4% of them.
- **Shape.** same ordering - the spread comes back before the depth does
- **Magnitude.** not directly comparable
- **Interpretation.** Kraken reproduces the published shape. The magnitudes are not on a common scale.
- **Caveat.** The ordering claim - spread before depth - is directly testable here. The four-minute magnitude is from a DAX sample and is not comparable in level.

## C. Non-comparable findings

*Qualitatively comparable only; numerical magnitudes should not be compared.*

### Test 1 - depletion and refill of visible bid depth - Obizhaeva, A. A. and Wang, J.

- **Literature.** Obizhaeva, A. A. and Wang, J. (2013), Optimal Trading Strategy and Supply/Demand Dynamics, Journal of Financial Markets 16(1), 1-32. [Source](https://web.mit.edu/wangj/www/pap/ObizhaevaWang13.pdf). theoretical; illustrative calibration, not an empirical sample.
- **Literature metric.** Resilience rate rho, with the half-life of a book disturbance defined by exp(-rho * t_half) = 1/2.
- **Literature finding.** Illustrative calibration uses rho = 2.231 per day, a day being 390 minutes, i.e. a half-life near 121 minutes; Table 1 spans half-lives from 0.03 minutes to 693 days. These are model parameters chosen to illustrate the cost of slow replenishment, not estimates from order-book data.
- **Benchmark provenance.** read from the paper (local corpus)
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on normal / stressed.
- **Kraken metric.** Measured half-refill time of visible bid depth within 5 bps.
- **Kraken result.** Measured median half-refill time of 5 bps visible bid depth: 0.21 s pooled (0.33 s in normal states), i.e. of order 0.0035 minutes against the paper's illustrative 121-minute calibration.
- **Shape.** same mechanism - finite resilience with a well-defined half-life
- **Magnitude.** not directly comparable
- **Interpretation.** Mechanism only. The published quantity is a model parameter or an abstract-unit object, so the Kraken number answers the same economic question without being on the same scale.
- **Caveat.** Qualitatively comparable only; numerical magnitudes should not be compared. The published value is a modelling choice, not a measurement, so a Kraken-versus-paper magnitude comparison has no content. Only the mechanism - finite, priced resilience - carries over.

### Test 3 - liquidation capacity - Obizhaeva, A. A. and Wang, J.

- **Literature.** Obizhaeva, A. A. and Wang, J. (2013), Optimal Trading Strategy and Supply/Demand Dynamics, Journal of Financial Markets 16(1), 1-32. [Source](https://web.mit.edu/wangj/www/pap/ObizhaevaWang13.pdf). theoretical; illustrative calibration, not an empirical sample.
- **Literature metric.** Optimal execution with a block-shaped book of depth q that replenishes at rate rho; the cost of a schedule depends on how much of the book each block consumes.
- **Literature finding.** Cost savings from an optimal schedule over an even one rise sharply with the book's recovery time: 0.33% at a 0.90-minute half-life, 1.88% at 5.40 minutes and 7.41% at 27.03 minutes.
- **Benchmark provenance.** read from the paper (local corpus)
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on normal / stressed.
- **Kraken metric.** Q*_90(c, tau) = max{Q : mean_shocks min(1, D_c(t+tau)/Q) >= 0.9}, in BTC.
- **Kraken result.** Q*_90(5 bps, 1 s) = 10.69 BTC normal versus 0.89 BTC stressed.
- **Shape.** same mechanism - capacity is time-dependent and sets slice spacing
- **Magnitude.** not directly comparable
- **Interpretation.** Mechanism only. The published quantity is a model parameter or an abstract-unit object, so the Kraken number answers the same economic question without being on the same scale.
- **Caveat.** Qualitatively comparable only; numerical magnitudes should not be compared. The paper's depth is a model primitive in abstract units; Kraken's is measured visible BTC inside a price band. The comparison that does carry over is directional: how fast capacity returns sets how tightly slices can be spaced.

### Test 3 - liquidation capacity - Alfonsi, A., Fruth, A. and Schied, A.

- **Literature.** Alfonsi, A., Fruth, A. and Schied, A. (2010), Optimal Execution Strategies in Limit Order Books with General Shape Functions, Quantitative Finance 10(2), 143-157. [Source](https://arxiv.org/abs/0708.1756). theoretical, not an empirical sample.
- **Literature metric.** Optimal execution against a general limit-order-book shape function with exponential resilience.
- **Literature finding.** For a general book shape, the optimal strategy is still a block at the start, a continuous middle and a block at the end, and the spacing of trades is set by the resilience rate.
- **Benchmark provenance.** no numeric benchmark extracted - source not in local corpus
- **Kraken setup.** BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable), conditioned on normal / stressed.
- **Kraken metric.** Q*_90(5 bps, tau) and the measured shape of visible depth within 1, 2, 5 and 10 bps.
- **Kraken result.** Q*_90(5 bps, 1 s) = 10.69 BTC normal versus 0.89 BTC stressed.
- **Shape.** same mechanism - capacity is time-dependent and sets slice spacing
- **Magnitude.** not directly comparable
- **Interpretation.** Mechanism only. The published quantity is a model parameter or an abstract-unit object, so the Kraken number answers the same economic question without being on the same scale.
- **Caveat.** Qualitatively comparable only; numerical magnitudes should not be compared. A theory paper: it supplies the structure the capacity curve is used in, not a number to compare against.


## Liquidity Refill and Resiliency under Stress: Literature Benchmarks versus Kraken BTC/USD

### How quickly does visible bid liquidity return after a liquidation-like sell?

**Literature:** Large (2007) finds replenishment after an LSE liquidity shock to be rapid but probabilistic, with a half-life of about 20 s quoted for it in Schnaubelt et al. (2019). **Kraken:** in normal states the median 5 bps bid band has regained 41% of the depletion within one second and 15% within thirty, which puts its depth at 0.91 times the pre-shock level; the median half-refill time is 0.33 s. **Comparison:** the shape is the same - a fast partial return followed by a slow tail - and the timescale is much shorter than the equity benchmark, though the two metrics are not numerically identical. **TCA implication:** slice spacing on Kraken is a seconds-scale decision, not a minutes-scale one.

### How does the recovery-time distribution change under stress?

**Kraken:** median T50 moves from 0.33 s to 0.05 s, and P(T50 > 10 s) from 10% to 0%; P(T90 > 30 s) is 8% normal against 0% stressed. **Comparison:** the direction is the opposite of the intuitive one, and controls (Section 11 of the companion summary) show why: the absolute depletion is the same size in both regimes, so the bar is not lower - but the stress label fires partly on low depth, and a placebo containing no shock at all shows depth at stressed timestamps rising +56% over the next thirty seconds against -0% at normal ones. On a clock that is not normalised by anything regime-specific - time for visible bid depth to reach a fixed number of BTC - the ranking is the expected one: 71% of normal shocks reach 20 BTC inside thirty seconds against 51% of stressed ones. **TCA implication:** never use a recovery-time trigger on its own; an absolute depth threshold is the only one of these measures that means the same thing in both regimes.

### How quickly does 5 bp liquidation capacity recover?

**Kraken:** Q*_90 within 5 bps is 7.4 BTC at 100 ms, 10.7 BTC at 1 s and 12.6 BTC at 30 s in normal states, against 0.3, 0.9 and 5.5 BTC in stressed states. **Comparison:** Obizhaeva-Wang and Alfonsi-Fruth-Schied supply the structure this curve is used in but no comparable magnitude. **TCA implication:** this curve *is* the slice-size schedule; read the waiting time off the horizon axis at the size the desk needs.

### Does stress mean fewer new orders, more cancellations, more follow-on execution, or less durable refill?

**Kraken:** in the first 5 s after a shock, adds run at 15.45 BTC/s normal against 19.31 stressed; cancels at 14.43 against 18.80; executions at 1.65 against 1.72. Durability: 29% of newly posted quantity survives one second in normal states against 10% stressed. **Comparison:** both submission and cancellation run hotter under stress, and the durability figure is where the two regimes part company - the refill arrives and then leaves. **TCA implication:** waiting for makers to return works in normal states; under stress the quotes do return but do not stay, so the realistic choices are a wider price band or a smaller slice, not a longer wait.

### Does the spread recover faster than usable depth?

**Literature:** Gomber et al. (2015), quoted in Schnaubelt et al., report that restoring depth takes far longer than restoring the spread, and that deeper liquidity does not fully return inside a 300 s window. **Kraken:** the quoted spread relaxes with T = 4.59 s, but that constant describes only the fast first phase: the fitted floor over 0-60 s sits at 1.37 times the pre-event baseline, and the averaged spread does not come back within 10% of that baseline until 68 s - roughly fifteen times the fitted time constant. By +300 s it is 0.93 times the baseline. Depth within 5 bps is back to 0.91 of its pre-shock level at 30 s in normal states and 2.31 in stressed ones. **Comparison:** the *ordering* in the literature is reproduced only if the spread is judged by its exponential constant. Judged by full return to the pre-event level, the spread is the slower of the two on this venue - depth is back inside a second or two while the average spread takes a minute or more. **TCA implication:** a spread-based readiness signal is the *conservative* one here. It will hold a schedule back long after the book can absorb the next slice, which costs time rather than money; the reverse mistake - trading on a depth signal alone - is the expensive one.

### Which published patterns are reproduced, and which magnitudes differ?

- *Schnaubelt, M., Rende, J. and Krauss, C.* - shape: same - a jump at the trade followed by exponential relaxation toward a level close to the pre-event baseline; magnitude: broadly similar (0.73x the published value).
- *Cummings, J. R. and Frino, A.* - shape: same - fast return to a normal level; magnitude: larger (9.7x the published value).

Where magnitudes differ, the plausible causes are, in order of how much of the gap they can carry: **different shock definitions** (a top-1% Kraken aggressive order is a fraction of a BTC, not a block trade), **venue and tick regime** (Kraken's 0.1 USD tick is ten times Coinbase's, so the spread has far less room to widen), **asset class and era** (2026 crypto market making against 2018 crypto or 1990s equities), and **stress conditioning** (the published studies pool across states, this one does not).

### Do 29-30 July, 31 July and 3 August correspond to genuinely stressed Kraken microstructure?

- **whipsaw 29 30 jul**: 12.2% of candidate sells labelled stressed against a whole-sample 10.4% (1.17x), median stress score -0.15. partly - elevated but not dramatically so.
- **directional downside 31 jul**: 12.4% of candidate sells labelled stressed against a whole-sample 10.4% (1.19x), median stress score +0.00. partly - elevated but not dramatically so.
- **thin participation 3 aug**: 9.7% of candidate sells labelled stressed against a whole-sample 10.4% (0.93x), median stress score -0.10. no - Kraken's own state does not place it in the upper tail.

The calendar week labels are tested the same way in `stress_definition_diagnostics.csv`. They are reported as validation of the endogenous definition, and they never entered it.

### Slice size, waiting time and impact budget

Putting the three together for a normal-state liquidation: slices of at most 10.7 BTC one second apart keep 90% of each slice inside 5 bps on average; waiting until capacity is back to 90% of its pre-shock level takes 1 s. The impact budget should then be discounted by the 29% of returned quantity that is actually still resting a second later. In a stressed book the same 90% standard allows 0.9 BTC at one second, the wait for capacity to return to 90% of its own (already much lower) pre-shock level is 2 s, and the durability discount tightens to 10%. Those three adjustments are multiplicative, which is the whole argument for conditioning a liquidation schedule on live microstructure rather than on a pooled calibration. Note that the stressed wait is short in seconds and long in what it buys: 90% of a small number is still a small number.

