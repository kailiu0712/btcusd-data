# Prioritized Stylized Facts for a Crypto TCA / Liquidation Market Simulator

## Priority notation

- **P0-V** = must-pass **TCA intervention validation** after the background market is calibrated.
- **P0-C** = must-match **background-market calibration** target.
- **P1** = important second-stage realism, particularly for adaptive execution and stress testing.
- **P2** = useful realism check, but should not delay the core TCA simulator.

> **Implementation note.** These facts have been measured on Kraken BTC/USD L3 data
> for a normal week (2026-07-18 → 24) and a stress week (2026-07-26 → 08-02) by the
> framework in this directory (`run_stylized_facts.py`). The section
> [**Which literature method was used, and where it was not**](#which-literature-method-was-used-and-where-it-was-not)
> states, fact by fact, whether the estimator is the one from the cited paper, an
> adaptation, or a proxy — and every reference in
> [Core references](#core-references) now carries a link for checking the method
> against the original.

| Priority | Stylized fact / target | Empirically observed pattern | Strongest justification / source | Why it matters for the TCA simulator |
|---|---|---|---|---|
| **1 — P0-V** | **Square-root / concave metaorder market impact** | Peak impact is approximately \(I_{\rm peak}\sim Y\sigma (Q/V)^\delta\), commonly with \(\delta\approx 1/2\). **Direct Bitcoin evidence:** Donier–Bonart reconstruct more than one million BTC/USD metaorders and report square-root impact over about **four decades** of metaorder size. Tóth et al. provide influential latent-liquidity theory and empirical support. Important caveat: Zarinelli et al. find square-root is a good approximation over a limited range, while a logarithmic form fits a wider range. | **Donier & Bonart** (Bitcoin metaorder evidence); **Tóth et al.** (latent-liquidity / square-root literature); **Zarinelli, Treccani, Farmer & Lillo** (impact surface and functional-form caveats). | Core external sanity test of the liquidation engine. After calibrating the organic market, inject TWAP/metaorders of different \(Q/V\) and estimate \(\delta\). **Do not hard-code \(\delta=0.5\); test whether concavity emerges.** |
| **2 — P0-V** | **Impact trajectory during execution** | Impact builds progressively during the metaorder and is generally **concave rather than proportional to executed quantity**. Donier–Bonart report that Bitcoin square-root behavior holds along the metaorder trajectory, not only at completion. | **Donier & Bonart**, direct BTC metaorder evidence; also standard metaorder-impact literature. | Two strategies can have the same final \(Q\) but very different cost paths. Essential for comparing Instant MO, TWAP, POV/VWAP and RL execution. |
| **3 — P0-V** | **Post-metaorder impact decay / liquidity recovery** | Impact begins to relax after execution. The exact permanent fraction is **not universal**. Zarinelli et al. report relaxation toward roughly \(2/3\) of peak in their U.S. equity setting; Bucci et al. show continued slow decay; Donier–Bonart find that the uninformed component of Bitcoin impact can decay almost completely in the long run. | **Bucci, Benzaquen, Lillo & Bouchaud**; **Zarinelli et al.**; **Donier & Bonart** for Bitcoin. | Critical for cascade risk. A 50 bp peak that recovers in seconds is radically different from a 50 bp displacement that persists for minutes. Match the **decay curve**, not a universal “2/3 rule.” |
| **4 — P0-V** | **Impact surface: size × participation rate × duration** | Impact is not solely a function of \(Q\). Zarinelli et al. show strong dependence on metaorder size and participation rate/duration. Almgren et al.'s classic institutional-data study estimates temporary impact as a concave function of trading rate, with an exponent near \(0.6\) in their sample. | **Almgren et al. (2005)**, classic direct estimation of equity market impact; **Zarinelli et al.**, metaorder impact surface. | For liquidation optimization, the key question is not just “How big is \(Q\)?” but “How aggressively should I execute \(Q\)?” The simulator must distinguish \(Q/T\), participation rate and duration. |
| **5 — P0-C** | **Instantaneous liquidity-cost curve / cumulative LOB depth** | Bitcoin books are relatively shallow and liquidity costs rise rapidly as virtual market-order size increases. Schnaubelt–Rende–Krauss explicitly study BTC/USD bid–ask and VWAP spreads at increasing order sizes. | **Schnaubelt, Rende & Krauss (2019), “Testing Stylized Facts of Bitcoin Limit Order Books”**, direct Coinbase/Bitstamp/Bitfinex BTC/USD evidence. | Mechanical starting point of liquidation slippage. Match \(Q\mapsto\) VWAP execution cost, not merely mean top-of-book depth. |
| **6 — P0-C** | **Bid–ask spread distribution and state dependence** | BTC spreads and liquidity costs vary materially through time and market state. Crypto does **not** exhibit one universal traditional-equity U-shaped intraday spread pattern across venues; Coinbase shows substantial hourly variation but no single universal shape. | **Schnaubelt, Rende & Krauss**, direct crypto LOB study. | The spread is the first cost paid by aggressive liquidation. Calibrate the full distribution and conditional tails, not only the average. |
| **7 — P0-C** | **Liquidity resiliency after large aggressive trades** | In BTC, large trades widen the spread and liquidity subsequently recovers. In the Coinbase BTC/USD evidence reported by Schnaubelt et al., the spread-recovery exponential fit has a time constant of about **6.3 seconds**; deeper-book VWAP liquidity recovers more slowly than top-of-book spread. | **Schnaubelt, Rende & Krauss**, direct Coinbase BTC/USD evidence; broader LOB resiliency literature. | One of the most important TWAP calibration targets. If recovery is too fast, order splitting becomes unrealistically cheap; if too slow, TWAP becomes unrealistically expensive. |
| **8 — P0-C** | **Order-flow imbalance (OFI) → short-horizon price response** | Cont–Kukanov–Stoikov show short-horizon price changes are approximately **linear in OFI**, with the impact coefficient **inversely related to market depth**; this relation is more robust than raw volume–impact relationships. | **Cont, Kukanov & Stoikov (2014), Journal of Financial Econometrics**, foundational microstructure paper. | A liquidation is an extreme signed-flow shock. The simulator should reproduce \(\Delta m\mid OFI,D\), especially that thinner books create larger response to the same imbalance. |
| **9 — P0-C** | **Trade-response function \(R(\ell)\)** | Signed trades move price in their own direction, but the observable response is shaped by subsequent correlated order flow and adaptive liquidity. Bouchaud et al. document a relatively stable aggregate response despite persistent order flow. | **Bouchaud, Gefen, Potters & Wyart (2004), Quantitative Finance**, foundational price-impact literature. | Tests whether individual liquidation slices have realistic immediate and delayed consequences before complete-metaorder experiments. |
| **10 — P0-C** | **Long memory of order signs** | Buy/sell signs are strongly persistent. Lillo–Farmer find the sign ACF decays approximately as a power law with exponent around **0.6** in their LSE sample, corresponding to long memory. The mechanism is widely linked to parent-order splitting. | **Lillo & Farmer (2004)** and subsequent Farmer/Bouchaud literature, canonical order-flow stylized fact. | An IID buy/sell Poisson taker is too simple. Liquidations interact with persistent organic flow. **Estimate the actual Coinbase exponent instead of copying 0.6.** |
| **11 — P0-C** | **Persistent order flow + approximately diffusive prices / asymmetric liquidity** | Despite persistent order signs, returns remain close to unpredictable because liquidity adapts. Lillo–Farmer and Bouchaud et al. show how adaptive liquidity offsets predictable flow. For Bitcoin, Schnaubelt et al. report little return autocorrelation from minutes to days, while tick-level trade-price changes show negative first-lag autocorrelation from bid–ask bounce. | **Lillo–Farmer**; **Bouchaud et al.**; **Schnaubelt et al.** for Bitcoin. | This is a **joint constraint** on agents. If persistent sell flow mechanically creates strongly predictable negative returns, liquidity providers are too passive. |
| **12 — P0-C / P1** | **Selective liquidity taking / timing of large trades** | Large trades are **not randomly placed into book states**. Schnaubelt et al. find liquidity improves roughly **2–3 minutes before large BTC trades**, consistent with traders timing large orders when liquidity is relatively favorable. | **Schnaubelt, Rende & Krauss**, direct Bitcoin evidence, supported by earlier liquidity-taking literature. | Drawing trade size independently of depth exaggerates ordinary impact. Organic taker size/arrival should depend on available liquidity and state. |
| **13 — P1** | **Queue imbalance predicts near-term price direction** | Top-of-book bid/ask queue imbalance has statistically significant predictive power for the next mid-price move; Gould–Bonart find the effect strongest for large-tick equities and weaker but still meaningful for small-tick stocks. | **Gould & Bonart (2016), Market Microstructure and Liquidity**. Strong microstructure evidence, though **not Bitcoin-specific**. | Crucial once the liquidation policy reacts to LOB state or uses RL. Otherwise an adaptive agent may exploit simulator-specific fake predictability. Must be verified directly on Coinbase before setting numerical targets. |
| **14 — P1** | **Volatility clustering at short horizons** | Bitcoin squared/absolute returns show positive, slowly decaying autocorrelation. Schnaubelt et al. estimate squared-return ACF decay exponents around **0.16 at minute scale** and **0.24 hourly** in their historical sample. | **Schnaubelt, Rende & Krauss**, direct Bitcoin evidence; volatility clustering also belongs to the classic Cont stylized facts. | A liquidation started in a volatile state should remain risky for some time. Otherwise stress conditions disappear unrealistically quickly. |
| **15 — P1** | **Cross-venue fragmentation and external price anchoring** | Crypto is fragmented across independently operated exchanges. Makarov–Schoar document recurrent cross-exchange arbitrage opportunities and a strong common component in Bitcoin price formation. | **Makarov & Schoar (2020), Journal of Financial Economics**, influential crypto-market paper. | A Coinbase-only simulator should not let price wander independently forever. Arbitrage/value agents or an external reference price are important for realistic post-liquidation recovery. |
| **16 — P1** | **BTC trade-size distribution / many small trades + heavy upper tail** | Schnaubelt et al. report many small BTC trades and a heavy upper tail; they fit a q-Gamma specification over the relevant upper region and also observe round-number clustering. | **Schnaubelt, Rende & Krauss**, direct Bitcoin trade/LOB evidence. | Needed for realistic organic flow, but the current Coinbase BTC-USD distribution should be re-estimated rather than importing historical parameters. |
| **17 — P2** | **24/7 time-of-day liquidity/activity structure** | Unlike equities, BTC has no exchange open/close and does not exhibit one robust universal U-shaped intraday liquidity pattern. Hourly activity and liquidity vary across venues and time zones. | **Schnaubelt, Rende & Krauss**, crypto-specific evidence. | Useful for 24/7 realism and time-conditioned stress testing, but less important than actual state variables such as spread, depth, OFI and volatility. |

## Which literature method was used, and where it was not

Each row states the estimator actually run on the Kraken BTC/USD data, tagged by how
closely it follows the cited paper:

- **ADOPTED** — the paper's own estimator, implemented as specified.
- **ADAPTED** — the paper's construct, with a stated change forced by this dataset.
- **PROXY** — the paper's *question*, answered with a substitute the data can support;
  the substitution is not equivalent and is flagged in the output.
- **NOT IMPLEMENTED** — out of reach with a single venue and no order labels.

| # | Tag | Method taken from the literature | What was actually run here | Module |
|---|---|---|---|---|
| **1** | **PROXY** | Tóth et al. / Donier–Bonart functional form \(I_{\rm peak}\sim Y\sigma(Q/V)^\delta\), fitted in log–log; Zarinelli et al.'s logarithmic alternative fitted alongside and compared by \(R^2\) rather than assumed away. \(\delta\) is **estimated, never pinned at 0.5**, as this document instructs. | No metaorder labels exist in public data, so "parents" are **runs of same-signed aggressive orders** within a 1 s gap (contra-flow tolerated to 0.5×Q). This is the observable footprint of order splitting — the same mechanism this document invokes for fact 10, and fact 10's measured γ<1 is independent evidence that splitting is present. **Not equivalent to a metaorder:** median run is 3 children, 0.0085 BTC, 0.43 s, versus the minutes-to-days parents of Donier–Bonart. | `sffacts/fact_meta_impact.py` |
| **2** | **PROXY** | Donier–Bonart's test that concavity holds *along* the trajectory, not only at completion. | Impact vs fraction-executed, with each parent interpolated onto a common grid before averaging (pooling raw points makes the curve a composition artefact). Restricted to runs with ≥5 children. | `sffacts/fact_meta_impact.py` |
| **3** | **PROXY** | Post-completion relaxation measured as a fraction of peak; Zarinelli et al.'s ≈2/3 level and Bucci et al.'s continued slow decay drawn as reference lines, explicitly *not* as a universal constant. | Decay reported in both event and clock time. **Addition not from these papers:** a random-time control with the same sign vector, subtracted to separate the market's own drift from the parent's residual impact — needed because the stress week is strongly directional. | `sffacts/fact_meta_impact.py` |
| **4** | **PARTIAL** | Zarinelli et al.'s impact surface (size × participation × duration); Almgren et al.'s concave dependence on trading rate. | **Size and duration axes measured; the participation axis is not.** Runs are defined by same-signed flow, so participation is mechanically ≈1 (median exactly 1.0). Almgren's ≈0.6 rate exponent is *not* estimated here. | `sffacts/fact_meta_impact.py` |
| **5** | **ADAPTED** | Schnaubelt–Rende–Krauss's VWAP spread at increasing virtual order size, walked through the book. | Same construction, but evaluated at **every packet** and accumulated into time-weighted histograms rather than sampled — so the curve is the unconditional distribution over all book states. A `feasible_share` column is added because this feed publishes only 100 price levels per side. | `sffacts/fact05_liquidity_cost.py` |
| **6** | **ADAPTED** | Schnaubelt et al.'s hourly-variation test and their finding of no universal U-shape. | Same test, plus both **time-weighted and event-weighted** spread distributions (they answer different questions for a simulator), and conditioning on depth, \|queue imbalance\| and realised volatility. | `sffacts/fact06_spread.py` |
| **7** | **ADAPTED** | Schnaubelt et al.'s exponential fit of post-large-trade spread recovery (their τ ≈ 6.3 s on Coinbase), and their ordering that deep-book liquidity recovers more slowly than the touch. | Same exponential form, but **fitted from the peak of the dislocation rather than from t=0**: the book channel needs a moment to publish the sweep, so fitting from zero lets τ absorb the rise. The unconditional mean is drawn on every panel because large orders arrive when the spread is already ~9× wider than usual, so the pre-event level is not the steady state. | `sffacts/fact07_resiliency.py` |
| **8** | **ADOPTED** | Cont–Kukanov–Stoikov's OFI definition \(e_n\) implemented verbatim from consecutive best-quote states, with both of their tests: linearity of Δmid in OFI, and the impact coefficient falling with depth. | Only change: OFI is summed over **50 quote events** rather than a fixed clock interval, so blocks stay comparable between quiet and busy periods. | `sffacts/fact08_ofi.py` |
| **9** | **ADOPTED** | Bouchaud–Gefen–Potters–Wyart response function \(R(\ell)=\mathbb{E}[\varepsilon_0(m_\ell-m_0)]\) in trade time. | As specified, in aggressive-order time; additionally split by size quintile and compared against the effective half-spread paid. | `sffacts/fact09_response.py` |
| **10** | **ADOPTED** | Lillo–Farmer sign autocorrelation \(C(\ell)\sim\ell^{-\gamma}\), log–log OLS, long memory iff γ<1. | As specified. Per this document's instruction, γ is **estimated on this venue, not copied from 0.6**. Reported at two granularities, with the fill-level series flagged as mechanically inflated (one sweep prints several same-signed fills). | `sffacts/fact10_sign_memory.py` |
| **11** | **ADAPTED** | The Lillo–Farmer / Bouchaud et al. joint constraint; Schnaubelt et al.'s "little autocorrelation from minutes to days"; the Roll bid–ask bounce as a negative first-lag autocorrelation in trade prices. | The clock-time claim is tested on clock bars, where it holds (60 s variance ratio 0.94/1.04). **The bounce does not appear in the raw series** and had to be conditioned on an aggressor-sign flip to be recovered — sign persistence (fact 10) swamps it. **Estimator not in this document's reference list:** the Lo–MacKinlay variance ratio, added as the sharper test of the joint constraint. | `sffacts/fact11_diffusion.py` |
| **12** | **ADAPTED** | Schnaubelt et al.'s event study of liquidity in the minutes before large BTC trades. | Same event study, plus an **event-weighted control** (the book the *average* aggressive order sees) that they do not use: comparing large orders only against the time-weighted mean conflates deliberate timing with the fact that trades cluster in busy moments. With that control, the result **contradicts** theirs on this venue. | `sffacts/fact12_selective.py` |
| **13** | **ADAPTED** | Gould–Bonart queue imbalance \(I=(Q_b-Q_a)/(Q_b+Q_a)\) as a predictor of the next mid move, including their large-tick vs small-tick caveat. | Their logistic regression is replaced by **binned conditional means plus a sign-agreement rate** across several horizons — non-parametric, and it reports the same directional-accuracy quantity. | `sffacts/fact13_queue_imbalance.py` |
| **14** | **ADAPTED** | Schnaubelt et al.'s power-law decay exponent of the squared-return ACF at minute and hourly scale. | Primary measure is the \|return\| ACF in **quote-event time**; clock bars are built only to compare against their exponents. The fit window is reported alongside every exponent because the estimate is window-sensitive, and the ~168 hourly bars a one-week regime yields are few. | `sffacts/fact14_volatility.py` |
| **15** | **NOT IMPLEMENTED** | Makarov–Schoar cross-exchange arbitrage and common price component. | **Requires a second venue.** This dataset is Kraken-only, so nothing honest can be said about cross-venue dislocation or the common component. | — |
| **16** | **ADAPTED** | Schnaubelt et al.'s "many small trades, heavy upper tail, round-number clustering". | Their **q-Gamma fit is not reproduced.** The tail is characterised instead by the log–log CCDF and a **Hill** tail index (another estimator not in this document's reference list), and round-number clustering is measured on the 0.01/0.1/0.5/1 BTC grids. | `sffacts/fact16_trade_size.py` |
| **17** | **ADOPTED** | Schnaubelt et al.'s hourly liquidity/activity profile and absence of a universal U-shape. | As specified, with liquidity variables taken time-weighted and activity variables per hour of observed clock time. | `sffacts/fact17_time_of_day.py` |

### Methods that are **not** from the literature

Three parts of the pipeline were derived from the feed itself and have no paper behind
them. They are the load-bearing pieces, so they are validated directly rather than by
citation (see `results/comparison/fact00_reconstruction_validation__compare.png`):

1. **Depth-window eviction.** The feed publishes only the top 100 price levels per side
   and sends no `delete` when an order scrolls out, so the reconstruction evicts the
   worst levels itself. Without this the book reaches >3,000 levels per side and $500 of
   crossing within 1M rows.
2. **Crossed-book repair.** At each packet boundary, while the book is crossed or locked,
   the least-recently-updated touch level is dropped.
3. **Exchange-time channel alignment.** The book and trade channels are separate
   subscriptions whose latencies jitter by hundreds of milliseconds, so pre-trade book
   state is looked up on the *exchange* clock, not on receipt order. This moves the
   aggressor-side consistency check from 0.73 to 0.99 and is the single largest
   methodological trap in this dataset.

Validation is out-of-sample against the exchange's own snapshot blocks: 106 checks,
median best-quote error **0 ticks**, visible depth within 1%, zero crossed packets.

## Recommended interpretation

The most defensible workflow is:

1. **Calibrate the background market** to directly observable public-data microstructure facts:
   - spread,
   - depth / liquidity-cost curve,
   - OFI response,
   - single-trade response,
   - trade-sign persistence,
   - resiliency,
   - price diffusion,
   - state dependence.

2. **Freeze the calibrated background simulator.**

3. **Inject controlled synthetic liquidation metaorders** such as TWAP.

4. Use the following as **intervention-validation targets**:
   - square-root / concave impact,
   - impact trajectory,
   - post-execution decay,
   - participation-rate and duration dependence,
   - implementation shortfall,
   - cascade amplification.

### Important methodological caveat

The square-root law should be a **high-priority validation target**, but should not initially be hard-coded or directly calibrated if true Coinbase metaorder labels are unavailable. A scientifically stronger result is to show that a background market calibrated to observable microstructure statistics produces approximately square-root / concave impact **emergently** when synthetic liquidation flow is injected.

## Core references

Links are to the publisher of record plus a freely readable copy where one exists, so
the methods above can be checked against the originals.

1. **Donier, J. & Bonart, J. (2015)** — *A Million Metaorder Analysis of Market Impact on the Bitcoin.* Market Microstructure and Liquidity 1(2), 1550008. Bitcoin metaorder market impact and square-root behaviour.
   [Journal](https://www.worldscientific.com/doi/10.1142/S2382626615500082) · [arXiv:1412.4503](https://arxiv.org/abs/1412.4503) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2536001)
2. **Tóth, B., Lempérière, Y., Deremble, C., de Lataillade, J., Kockelkoren, J. & Bouchaud, J.-P. (2011)** — *Anomalous Price Impact and the Critical Nature of Liquidity in Financial Markets.* Physical Review X 1, 021006. Latent-liquidity explanation of square-root impact.
   [Phys. Rev. X (open access)](https://link.aps.org/doi/10.1103/PhysRevX.1.021006) · [arXiv:1105.1694](https://arxiv.org/abs/1105.1694)
3. **Zarinelli, E., Treccani, M., Farmer, J. D. & Lillo, F. (2015)** — *Beyond the Square Root: Evidence for Logarithmic Dependence of Market Impact on Size and Participation Rate.* Market Microstructure and Liquidity 1(2), 1550004. Impact surface and the limits of a universal square-root specification.
   [Journal](https://dx.doi.org/10.1142/S2382626615500045) · [arXiv:1412.2152](https://arxiv.org/abs/1412.2152)
4. **Almgren, R., Thum, C., Hauptmann, E. & Li, H. (2005)** — *Direct Estimation of Equity Market Impact.* Risk 18(7), 58–62. Institutional-data estimation; temporary impact concave in trading rate (exponent ≈ 0.6 in their sample).
   [Author's copy (NYU)](https://cims.nyu.edu/~almgren/papers/costestim.pdf) · [Semantic Scholar](https://www.semanticscholar.org/paper/Direct-Estimation-of-Equity-Market-Impact-Almgren-Thum/00777edc168f26633de9f5b9ff4c4f74bd9790e3)
5. **Cont, R., Kukanov, A. & Stoikov, S. (2014)** — *The Price Impact of Order Book Events.* Journal of Financial Econometrics 12(1), 47–88. Order-flow imbalance and short-horizon price impact.
   [Journal](https://academic.oup.com/jfec/article-abstract/12/1/47/816163) · [arXiv:1011.6402](https://arxiv.org/abs/1011.6402) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1712822)
6. **Bouchaud, J.-P., Gefen, Y., Potters, M. & Wyart, M. (2004)** — *Fluctuations and Response in Financial Markets: The Subtle Nature of "Random" Price Changes.* Quantitative Finance 4(2), 176–190. Response functions, order-flow persistence and liquidity adaptation.
   [arXiv:cond-mat/0307332](https://arxiv.org/abs/cond-mat/0307332)
7. **Lillo, F. & Farmer, J. D. (2004)** — *The Long Memory of the Efficient Market.* Studies in Nonlinear Dynamics & Econometrics 8(3). Long memory of order signs and the compensating liquidity response.
   [Journal](https://www.degruyterbrill.com/document/doi/10.2202/1558-3708.1226/html) · [arXiv:cond-mat/0311053](https://arxiv.org/abs/cond-mat/0311053) · [PDF](https://oms-inet.files.svdcdn.com/production/files/longmemory.pdf)
8. **Gould, M. D. & Bonart, J. (2016)** — *Queue Imbalance as a One-Tick-Ahead Price Predictor in a Limit Order Book.* Market Microstructure and Liquidity 2(2), 1650006. Queue imbalance and next-price-move predictability.
   [Journal](https://www.worldscientific.com/doi/10.1142/S2382626616500064) · [arXiv:1512.03492](https://arxiv.org/abs/1512.03492)
9. **Schnaubelt, M., Rende, J. & Krauss, C. (2019)** — *Testing Stylized Facts of Bitcoin Limit Order Books.* Journal of Risk and Financial Management 12(1), 25. Bitcoin LOB stylized facts across Coinbase, Bitstamp and Bitfinex. **Open access — the single most-used source in this framework.**
   [MDPI (open access)](https://www.mdpi.com/1911-8074/12/1/25) · [doi:10.3390/jrfm12010025](https://doi.org/10.3390/jrfm12010025) · [EconStor](https://www.econstor.eu/handle/10419/239032)
10. **Makarov, I. & Schoar, A. (2020)** — *Trading and Arbitrage in Cryptocurrency Markets.* Journal of Financial Economics 135(2), 293–319. Fragmented crypto markets and cross-exchange arbitrage.
    [Journal (RePEc listing)](https://ideas.repec.org/a/eee/jfinec/v135y2020i2p293-319.html) · [MIT DSpace](https://dspace.mit.edu/entities/publication/7f91bfb5-ba77-4d0e-9c79-ec75e104e6cc)
11. **Bucci, F., Benzaquen, M., Lillo, F. & Bouchaud, J.-P. (2018)** — *Slow Decay of Impact in Equity Markets: Insights from the ANcerno Database.* Market Microstructure and Liquidity 4(3–4), 1950006. Continued slow decay of metaorder impact after completion.
    [Journal](https://www.worldscientific.com/doi/abs/10.1142/S2382626619500060) · [arXiv:1901.05332](https://arxiv.org/abs/1901.05332)
    *Not to be confused with Brokmann, Sérié, Kockelkoren & Bouchaud (2015), "Slow decay of impact in equity markets", [arXiv:1407.3390](https://arxiv.org/abs/1407.3390) — a different paper with a nearly identical title.*

### Additional estimators used by the framework but not in the list above

12. **Lo, A. W. & MacKinlay, A. C. (1988)** — *Stock Market Prices Do Not Follow Random Walks: Evidence from a Simple Specification Test.* Review of Financial Studies 1(1), 41–66. Source of the variance-ratio test used for fact 11.
    [Journal](https://academic.oup.com/rfs/article-abstract/1/1/41/1601244) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=346975)
13. **Hill, B. M. (1975)** — *A Simple General Approach to Inference About the Tail of a Distribution.* Annals of Statistics 3(5), 1163–1174. Source of the tail index used for fact 16 in place of a q-Gamma fit.
    [Project Euclid (open access)](https://projecteuclid.org/journals/annals-of-statistics/volume-3/issue-5/A-Simple-General-Approach-to-Inference-About-the-Tail-of/10.1214/aos/1176343247.full) · [doi:10.1214/aos/1176343247](https://doi.org/10.1214/aos/1176343247)
