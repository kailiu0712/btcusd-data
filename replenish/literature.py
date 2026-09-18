"""
The published benchmarks this module compares itself against.

Two rules govern this file.

**No number is entered here unless it was read out of the paper.**  Where a
paper is cited for a mechanism but no figure could be verified, the numeric
field says so instead of carrying a plausible-looking value.  Several
references in the prompt's source hierarchy are not in the project's local
corpus; those rows carry the qualitative claim only, and the flag
``verified_from`` records whether the number came from the paper itself, from a
quotation of it inside a paper that *is* in the corpus, or not at all.

**A benchmark is not a target.**  Every row is a question - does Kraken show
the same mechanism or shape - and never a value the estimator should be steered
toward.  A disagreement is a result.

Verified in this project's corpus
---------------------------------
``papers/Testing Stylized Facts of Bitcoin Limit Order Books.pdf``
    Schnaubelt, Rende and Krauss (2019).  Figure 8a and its caption give the
    BitFinex BTC/USD spread-resiliency constant T = 8.3 s (half-life 5.8 s);
    Figure A4's caption gives the Coinbase BTC/USD constant T = 6.3 s.  Section
    5.1.3 gives the spread level: roughly 2 bp immediately after the trade,
    recovering to a pre-event level of about 1 bp on BitFinex.  Table A3 panel A
    gives the mean Coinbase bid-ask spread of 0.1984 bp.  Events are the 1%
    largest trades.

``papers/Optimal trading strategy and supply demand dynamics.pdf``
    Obizhaeva and Wang (2013).  Resilience enters as a rate rho with half-life
    ln 2 / rho; Table 1 tabulates the mapping, and the paper's worked
    calibration uses rho = 2.231 per day of 390 minutes, i.e. a half-life near
    121 minutes.  Those are illustrative model parameters, not estimates from
    data, and are labelled as such.
"""

from __future__ import annotations

import pandas as pd

# Verification provenance for a numeric benchmark.
VERIFIED_PAPER = "read from the paper (local corpus)"
VERIFIED_QUOTED = "quoted in Schnaubelt et al. (2019), local corpus"
NOT_VERIFIED = "no numeric benchmark extracted - source not in local corpus"

NOT_COMPARABLE = ("Qualitatively comparable only; numerical magnitudes should "
                  "not be compared.")

SOURCES = {
    "schnaubelt2019": {
        "citation": "Schnaubelt, M., Rende, J. and Krauss, C. (2019), "
                    "Testing Stylized Facts of Bitcoin Limit Order Books, "
                    "Journal of Risk and Financial Management 12(1), 25",
        "link": "https://www.mdpi.com/1911-8074/12/1/25",
        "market": "BTC/USD; BitFinex, Coinbase and Bitstamp",
        "sample": "Mar 2018 - Sep 2018 (two sub-periods)",
        "in_corpus": True,
    },
    "obizhaeva2013": {
        "citation": "Obizhaeva, A. A. and Wang, J. (2013), Optimal Trading "
                    "Strategy and Supply/Demand Dynamics, Journal of Financial "
                    "Markets 16(1), 1-32",
        "link": "https://web.mit.edu/wangj/www/pap/ObizhaevaWang13.pdf",
        "market": "theoretical; illustrative calibration",
        "sample": "not an empirical sample",
        "in_corpus": True,
    },
    "large2007": {
        "citation": "Large, J. (2007), Measuring the Resiliency of an "
                    "Electronic Limit Order Book, Journal of Financial Markets "
                    "10(1), 1-25",
        "link": "https://www.sciencedirect.com/science/article/pii/S1386418106000528",
        "market": "equities; one stock, London Stock Exchange",
        "sample": "2002 (as reported in the citing paper)",
        "in_corpus": False,
    },
    "alfonsi2010": {
        "citation": "Alfonsi, A., Fruth, A. and Schied, A. (2010), Optimal "
                    "Execution Strategies in Limit Order Books with General "
                    "Shape Functions, Quantitative Finance 10(2), 143-157",
        "link": "https://arxiv.org/abs/0708.1756",
        "market": "theoretical",
        "sample": "not an empirical sample",
        "in_corpus": False,
    },
    "lohall2015": {
        "citation": "Lo, D. K. and Hall, A. D. (2015), Resiliency of the Limit "
                    "Order Book, Journal of Economic Dynamics and Control 61, "
                    "222-244",
        "link": "https://www.sciencedirect.com/science/article/pii/S0165188915001797",
        "market": "equities; Australian Securities Exchange",
        "sample": "not verified",
        "in_corpus": False,
    },
    "clapham2020": {
        "citation": "Clapham, B., Haferkorn, M. and Zimmermann, K. (2020), "
                    "Does Speed Matter? The Role of High-Frequency Trading for "
                    "Order Book Resiliency, Journal of Financial Research 43(4), "
                    "933-964",
        "link": "https://onlinelibrary.wiley.com/doi/full/10.1111/jfir.12229",
        "market": "equities; Deutsche Boerse Xetra",
        "sample": "not verified",
        "in_corpus": False,
    },
    "biais1995": {
        "citation": "Biais, B., Hillion, P. and Spatt, C. (1995), An Empirical "
                    "Analysis of the Limit Order Book and the Order Flow in the "
                    "Paris Bourse, Journal of Finance 50(5), 1655-1689",
        "link": "https://onlinelibrary.wiley.com/doi/10.1111/j.1540-6261.1995.tb05192.x",
        "market": "equities; Paris Bourse (CAC40)",
        "sample": "1991",
        "in_corpus": False,
    },
    "cummings2010": {
        "citation": "Cummings, J. R. and Frino, A. (2010), Further analysis of "
                    "the speed of response to large trades in interest rate "
                    "futures, Journal of Futures Markets 30(2), 705-724",
        "link": "https://onlinelibrary.wiley.com/doi/10.1002/fut.20444",
        "market": "interest-rate futures; Sydney Futures Exchange",
        "sample": "not verified",
        "in_corpus": False,
    },
    "gomber2015": {
        "citation": "Gomber, P., Schweickert, U. and Theissen, E. (2015), "
                    "Liquidity Dynamics in an Electronic Open Limit Order Book: "
                    "An Event Study Approach, European Financial Management "
                    "21(1), 52-78",
        "link": "https://onlinelibrary.wiley.com/doi/10.1111/j.1468-036X.2013.12010.x",
        "market": "equities; Deutsche Boerse Xetra (DAX)",
        "sample": "not verified",
        "in_corpus": False,
    },
}


# Every row states what the paper says.  The Kraken side is filled in from the
# result tables at report time; nothing here anticipates it.
BENCHMARKS = [
    # ---------------------------------------------------------------- Test 1
    {
        "test": "Test 1 - depletion and refill of visible bid depth",
        "category": "B. Conceptual replication",
        "source": "large2007",
        "literature_metric":
            "Probability-weighted resiliency: the rate at which a limit order "
            "book replenishes after a liquidity shock, estimated as a "
            "point-process intensity rather than as a depth ratio.",
        "literature_finding":
            "Replenishment after a shock is rapid but only probabilistic - a "
            "shock is followed by full replenishment only part of the time. "
            "A half-life of about 20 s for one LSE stock is the figure quoted "
            "for this paper in Schnaubelt et al. (2019), p. 21.",
        "literature_number": 20.0,
        "literature_number_units": "seconds (half-life)",
        "verified_from": VERIFIED_QUOTED,
        "kraken_metric":
            "G(tau) = (D_5bps(t+tau) - D_5bps(t+)) / (D_5bps(t-) - D_5bps(t+)), "
            "median across shocks, unclipped.",
        "comparability_caveat":
            "Different estimand. Large measures an event intensity; G is a "
            "normalised depth ratio. Venue, asset class and era all differ, "
            "and the 20 s figure is taken from a citing paper rather than from "
            "the source itself.",
    },
    {
        "test": "Test 1 - depletion and refill of visible bid depth",
        "category": "C. Non-comparable findings",
        "source": "obizhaeva2013",
        "literature_metric":
            "Resilience rate rho, with the half-life of a book disturbance "
            "defined by exp(-rho * t_half) = 1/2.",
        "literature_finding":
            "Illustrative calibration uses rho = 2.231 per day, a day being "
            "390 minutes, i.e. a half-life near 121 minutes; Table 1 spans "
            "half-lives from 0.03 minutes to 693 days. These are model "
            "parameters chosen to illustrate the cost of slow replenishment, "
            "not estimates from order-book data.",
        "literature_number": 121.2,
        "literature_number_units": "minutes (half-life, illustrative parameter)",
        "verified_from": VERIFIED_PAPER,
        "kraken_metric":
            "Measured half-refill time of visible bid depth within 5 bps.",
        "comparability_caveat":
            NOT_COMPARABLE + " The published value is a modelling choice, not "
            "a measurement, so a Kraken-versus-paper magnitude comparison has "
            "no content. Only the mechanism - finite, priced resilience - "
            "carries over.",
    },
    # ---------------------------------------------------------------- Test 2
    {
        "test": "Test 2 - recovery-time distribution",
        "category": "B. Conceptual replication",
        "source": "large2007",
        "literature_metric":
            "Time to replenishment after a liquidity shock, treated as a "
            "random duration rather than a deterministic decay.",
        "literature_finding":
            "Resiliency is probabilistic: a sizeable share of shocks are never "
            "fully replenished, so the useful summary is a distribution of "
            "recovery times, not a single constant.",
        "literature_number": None,
        "literature_number_units": "",
        "verified_from": NOT_VERIFIED,
        "kraken_metric":
            "Kaplan-Meier survivor function of T50, T80 and T90, right-censored "
            "at 30 s, the next same-definition shock, a feed gap, a snapshot "
            "reset or the end of a segment.",
        "comparability_caveat":
            "The qualitative claim - recovery is a distribution with a heavy "
            "non-recovering mass - is directly testable; the specific "
            "estimator and market are not the same.",
    },
    # ---------------------------------------------------------------- Test 3
    {
        "test": "Test 3 - liquidation capacity",
        "category": "C. Non-comparable findings",
        "source": "obizhaeva2013",
        "literature_metric":
            "Optimal execution with a block-shaped book of depth q that "
            "replenishes at rate rho; the cost of a schedule depends on how "
            "much of the book each block consumes.",
        "literature_finding":
            "Cost savings from an optimal schedule over an even one rise "
            "sharply with the book's recovery time: 0.33% at a 0.90-minute "
            "half-life, 1.88% at 5.40 minutes and 7.41% at 27.03 minutes.",
        "literature_number": None,
        "literature_number_units": "percent cost saving",
        "verified_from": VERIFIED_PAPER,
        "kraken_metric":
            "Q*_90(c, tau) = max{Q : mean_shocks min(1, D_c(t+tau)/Q) >= 0.9}, "
            "in BTC.",
        "comparability_caveat":
            NOT_COMPARABLE + " The paper's depth is a model primitive in "
            "abstract units; Kraken's is measured visible BTC inside a price "
            "band. The comparison that does carry over is directional: how "
            "fast capacity returns sets how tightly slices can be spaced.",
    },
    {
        "test": "Test 3 - liquidation capacity",
        "category": "C. Non-comparable findings",
        "source": "alfonsi2010",
        "literature_metric":
            "Optimal execution against a general limit-order-book shape "
            "function with exponential resilience.",
        "literature_finding":
            "For a general book shape, the optimal strategy is still a block "
            "at the start, a continuous middle and a block at the end, and the "
            "spacing of trades is set by the resilience rate.",
        "literature_number": None,
        "literature_number_units": "",
        "verified_from": NOT_VERIFIED,
        "kraken_metric":
            "Q*_90(5 bps, tau) and the measured shape of visible depth "
            "within 1, 2, 5 and 10 bps.",
        "comparability_caveat":
            NOT_COMPARABLE + " A theory paper: it supplies the structure the "
            "capacity curve is used in, not a number to compare against.",
    },
    # ---------------------------------------------------------------- Test 4
    {
        "test": "Test 4 - order-flow decomposition of the refill",
        "category": "B. Conceptual replication",
        "source": "clapham2020",
        "literature_metric":
            "Order-book resiliency decomposed into the submission and "
            "cancellation flows that restore depth after a liquidity shock, "
            "with the contribution of fast traders separated out.",
        "literature_finding":
            "Depth is restored mainly by new limit-order submissions arriving "
            "quickly after the shock, and faster participants supply a "
            "disproportionate share of that replenishment.",
        "literature_number": None,
        "literature_number_units": "",
        "verified_from": NOT_VERIFIED,
        "kraken_metric":
            "A(tau), C(tau), M(tau) and N = A - C - M in BTC/s, 500 ms bins "
            "from -5 s to +30 s, bid side within 5 bps.",
        "comparability_caveat":
            "Same decomposition in spirit. The venue is an equity market with "
            "a different tick regime, and this feed carries no participant "
            "identifiers, so the fast-trader split cannot be reproduced.",
    },
    {
        "test": "Test 4 - order-flow decomposition of the refill",
        "category": "B. Conceptual replication",
        "source": "biais1995",
        "literature_metric":
            "Event-by-event taxonomy of order submissions, cancellations and "
            "trades, conditioned on the state of the book.",
        "literature_finding":
            "Order flow is state-dependent: traders submit limit orders when "
            "the book is thin and the spread wide, and market orders when the "
            "book is thick and the spread tight - a diagonal effect.",
        "literature_number": None,
        "literature_number_units": "",
        "verified_from": NOT_VERIFIED,
        "kraken_metric":
            "The same three flows, measured as quantity rates around a shock.",
        "comparability_caveat":
            "The taxonomy transfers; the 1991 Paris Bourse and a 2026 crypto "
            "venue share almost nothing else.",
    },
    # ---------------------------------------------------------------- Test 5
    {
        "test": "Test 5 - durability of the refilled liquidity",
        "category": "B. Conceptual replication",
        "source": "lohall2015",
        "literature_metric":
            "Survival analysis of limit-order durations - the time between "
            "submission and execution or cancellation.",
        "literature_finding":
            "Limit-order lifetimes are short with a heavy tail, and the hazard "
            "of cancellation depends on the state of the book, so resiliency "
            "measured as returned depth overstates usable liquidity.",
        "literature_number": None,
        "literature_number_units": "",
        "verified_from": NOT_VERIFIED,
        "kraken_metric":
            "P_rest, P_exec and P_cancel of the original quantity of new "
            "in-band bid orders at ages of 50, 100, 500 and 1000 ms.",
        "comparability_caveat":
            "Same question, different summary: a share at fixed ages rather "
            "than a fitted hazard. Equity venue and sample differ.",
    },
    # ---------------------------------------------------------------- Test 6
    {
        "test": "Test 6 - spread recovery after a large trade",
        "category": "A. Direct replication",
        "source": "schnaubelt2019",
        "literature_metric":
            "Average relative bid-ask spread in event time around the 1% "
            "largest trades, fitted with s(tau) ~ exp(-tau / T).",
        "literature_finding":
            "Coinbase BTC/USD: T = 6.3 s (Figure A4 caption). BitFinex "
            "BTC/USD: T = 8.3 s, half-life 5.8 s; the average spread rises to "
            "roughly 2 bp immediately after the trade and returns to a "
            "pre-event level of about 1 bp (Figure 8a, Section 5.1.3). "
            "Mean Coinbase bid-ask spread over the whole sample is 0.1984 bp "
            "(Table A3, panel A).",
        "literature_number": 6.3,
        "literature_number_units": "seconds (exponential time constant, Coinbase)",
        "verified_from": VERIFIED_PAPER,
        "kraken_metric":
            "Time-weighted quoted spread in bps on a one-second grid over "
            "[-300 s, +300 s] around the 1% largest trades, fitted with "
            "s(tau) = s_inf + A exp(-tau / T) over 0-60 s.",
        "comparability_caveat":
            "Closest comparison in the module. Differences that remain: "
            "Kraken versus Coinbase, a 0.1 USD tick versus Coinbase's 0.01 "
            "USD, 2026 versus 2018, and this test's separate reporting of "
            "seller-initiated and all-direction events.",
    },
    {
        "test": "Test 6 - spread recovery after a large trade",
        "category": "B. Conceptual replication",
        "source": "cummings2010",
        "literature_metric":
            "Time for the excess bid-ask spread to return to normal after a "
            "large block trade.",
        "literature_finding":
            "Excess spreads after the largest block purchases recover on a "
            "scale of roughly 7 s, and recovery is faster for larger trades. "
            "Figure quoted in Schnaubelt et al. (2019), p. 21.",
        "literature_number": 7.0,
        "literature_number_units": "seconds",
        "verified_from": VERIFIED_QUOTED,
        "kraken_metric":
            "Fitted T and the time to return within 5% and 10% of the "
            "pre-event baseline spread.",
        "comparability_caveat":
            "Interest-rate futures on an exchange with a different microstructure; "
            "the number is taken from a citing paper, not the source.",
    },
    {
        "test": "Test 6 - spread recovery after a large trade",
        "category": "B. Conceptual replication",
        "source": "gomber2015",
        "literature_metric":
            "Event study of the Xetra Liquidity Measure around large trades.",
        "literature_finding":
            "Depth takes materially longer to restore than the spread - about "
            "four minutes for liquidity costs at 10^5 EUR - and liquidity "
            "improves in the two to three minutes *before* a large trade. "
            "Both figures quoted in Schnaubelt et al. (2019), pp. 20-21.",
        "literature_number": 240.0,
        "literature_number_units": "seconds (depth restoration at 10^5 EUR)",
        "verified_from": VERIFIED_QUOTED,
        "kraken_metric":
            "Spread recovery constant T against the depth recovery times T50, "
            "T80 and T90 from Test 2, and the pre-event spread path.",
        "comparability_caveat":
            "The ordering claim - spread before depth - is directly testable "
            "here. The four-minute magnitude is from a DAX sample and is not "
            "comparable in level.",
    },
]

CSV_FIELDS = [
    "Test", "Literature", "Source link", "Literature market",
    "Literature sample period", "Literature metric", "Literature finding",
    "Kraken setup", "Kraken conditioning", "Kraken metric", "Kraken result",
    "Shape comparison", "Magnitude comparison", "Interpretation",
    "Comparability caveat",
]

KRAKEN_SETUP = "BTC/USD, Kraken L3, 5 Jul - 5 Aug 2026 (31 of 32 days usable)"


def frame() -> pd.DataFrame:
    """The benchmark registry as a table, before Kraken results are attached."""
    rows = []
    for b in BENCHMARKS:
        src = SOURCES[b["source"]]
        rows.append({
            "test": b["test"],
            "category": b["category"],
            "source_key": b["source"],
            "Literature": src["citation"],
            "Source link": src["link"],
            "Literature market": src["market"],
            "Literature sample period": src["sample"],
            "Literature metric": b["literature_metric"],
            "Literature finding": b["literature_finding"],
            "literature_number": b["literature_number"],
            "literature_number_units": b["literature_number_units"],
            "verified_from": b["verified_from"],
            "in_local_corpus": src["in_corpus"],
            "Kraken metric": b["kraken_metric"],
            "Comparability caveat": b["comparability_caveat"],
        })
    return pd.DataFrame(rows)
