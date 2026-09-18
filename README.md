# BTC/USD stylized facts — normal week vs stress week

A modular framework that measures the prioritised microstructure stylized facts
from `prioritized_crypto_tca_stylized_facts.md` on real Kraken BTC/USD L3 data,
and reports each measurement next to its literature target.

Two regimes are contrasted:

| Regime | Dates (UTC, inclusive) | Character |
|---|---|---|
| `normal` | 2026-07-18 → 2026-07-24 | quiet, range-bound |
| `stress` | 2026-07-26 → 2026-08-02 | directional sell-off; by 31 Jul options positioning had turned notably bearish, with protection against a decline toward $60k a prominent trade, while spot sold off into month end |

Each regime is preceded by one calendar day of feed used **only** to warm the
order book up; those events update the book but emit nothing.

---

## Running it

Open `run_stylized_facts.py` and press **Run** in VS Code. That is the whole
interface — there are no command-line arguments, and the script resolves all
paths relative to itself, so the working directory does not matter. A
`Run and Debug` entry (`Stylized facts: full run`) is also provided in
`.vscode/launch.json`.

Every parameter lives in **`config.py`**, hard-coded and commented in one place:
regimes and dates, the feed's semantics, the book-reconstruction rules, the
virtual order-size and price-band grids, the event/clock horizons, and the list
of enabled facts.

Two stages run in sequence, both with `tqdm` progress bars:

1. **Ingest** — stream the raw feed once per regime, reconstruct the book event
   by event, and write compact analysis tapes to `cache/<regime>/`. Measured on
   this machine: **145 s for the normal week (85.6M events) and 169 s for the
   stress week (91.8M events)** — roughly 550–590k events/s. Skipped
   automatically when the tapes already exist (set `USE_CACHED_TAPES = False` to
   force a rebuild).
2. **Analysis** — validate the reconstruction, then compute each enabled fact and
   write its figures and tables to `results/<regime>/`. ~100 s for all thirteen.

A cold full run is therefore about **seven minutes** for 177M raw events;
re-running the analysis against cached tapes is under **two**. The tapes take
about 400 MB on disk and are safe to delete.

For a fast end-to-end check of the plumbing, set
`SMOKE_TEST_ROWS_PER_DAY = 900_000` in `config.py`; the whole pipeline then runs
in about a minute. (Numbers from a smoke run are not meaningful — daily files are
truncated, so volumes and the book across day boundaries are wrong.)

---

## What the feed actually is (and why the book code looks the way it does)

These properties were established empirically from the raw data and are
re-checked on every run; the evidence lands in
`results/comparison/fact00_feed_and_reconstruction_diagnostics__compare.csv`.

**The feed is a depth-limited L3 book: the top 100 price levels per side.**
Every snapshot block contains exactly 100 distinct levels on each side. Three
consequences drive the whole design:

1. **Silent scroll-out.** When an order falls out of the 100-level window the
   feed stops reporting it and sends no `delete`. Orders that never receive a
   delete sit at a median of −15.5 bps from the last trade price — exactly the
   window edge — while deleted orders sit at −2.4 bps. A book that only applies
   explicit deletes grows without bound: it reaches >3,000 levels per side and
   $500 of crossing within 1M rows. The reconstruction therefore evicts the
   worst levels itself.

2. **Intra-packet crossing is normal.** A marketable order is published as an
   aggressive `add` *followed* by the `delete`s of the resting orders it swept,
   all inside one `received_at_ns` packet. Reading the book mid-packet reports a
   crossed book ~80% of the time, so book state is only ever evaluated at packet
   boundaries.

3. **Residual ghosts still occur.** An order can be cancelled or filled while
   outside the window (no `delete` is ever sent) and the price can later move
   back through it. A single such ghost pins the window and corrupts the book for
   hours. The repair is to drop the least-recently-updated touch level whenever
   the book is crossed or locked at a packet boundary. It fires only a handful of
   times per million packets, and without it the book is unusable.

Fills need no special handling: a fully consumed maker order produces a `delete`
and a partially consumed one a `modify` with reduced quantity, so subtracting
traded quantity as well would double-count (`APPLY_IMPLIED_FILLS = False`).

**The book and trade channels are separate subscriptions.** Their collector
latencies jitter between ~50 ms and ~400 ms, so a trade row routinely arrives
*after* the book updates it caused. Reading the book at the trade's own receipt
time gives a post-trade book 21% of the time overall, and 37% of the time for the
largest orders. The framework therefore aligns the two channels on **exchange**
time: every packet's closing state is pushed into a ring buffer keyed by exchange
timestamp, and an aggressive order takes the newest state that precedes its own.

The effect is large and is reported on every run:

| Pre-trade book alignment | Normal week | Stress week |
|---|---|---|
| receipt time (naive) | 0.787 | 0.733 |
| exchange time (used here) | **0.992** | **0.988** |

where "consistency" is the share of aggressive orders that print on the correct
side of the pre-trade quote (a buyer lifting the offer must trade at or above the
pre-trade best ask).

### Correctness evidence

Every snapshot block in the stream is a free out-of-sample test: the
reconstruction is compared against it *before* the block resets it. Over the two weeks there are 106 such checks. The reconstructed best bid and
ask match the published ones **exactly** on 78% (normal) and 74% (stress) of
them, with a median error of **0 ticks**, and median visible depth agrees to
within 1%. Where they differ, the bid and ask errors are equal — the whole book
sits at a stale level rather than being damaged — which is the signature of
price moving during the reconnect gap that triggered the snapshot in the first
place. See `results/comparison/fact00_reconstruction_validation__compare.png`.

---

## Time bases

Event time is the primary clock, as it should be for microstructure:

- **aggressive-order time** — one tick per marketable order (a burst of fills
  sharing one packet and one side). Used for the response function, impact,
  resiliency and sign memory.
- **quote-event time** — one tick per change in the top of book. Used for
  order-flow imbalance, queue imbalance, price diffusion and volatility.

Clock time is used only where the literature target is itself a clock-time
statement: the ~6.3 s spread-recovery constant, the 2–3 minute pre-trade
liquidity window, the minute/hourly volatility-clustering exponents, and the
24/7 intraday profile.

**Nothing is sub-sampled to save computation.** Every coherent event in both
weeks is processed. The unconditional book-state distributions (spread, depth,
liquidity cost, queue imbalance) are built from *time-weighted histograms
accumulated at every packet* during the single ingest pass, so they describe the
book you would see sampling at a uniformly random instant, using all states
rather than a sample of them.

---

## Layout

```
data/Stylized facts/
  run_stylized_facts.py     <- ENTRY POINT (press Run in VS Code)
  config.py                 <- every parameter, hard-coded and commented
  sfcore/
    reader.py               streaming Arrow -> numpy decode; order ids hashed
                            straight out of the Arrow buffer
    book.py                 numba L3 book: depth-window eviction, crossed-book
                            repair, exchange-time pre-trade ring, tape emission,
                            streaming time-weighted accumulators
    ingest.py               stage 1 driver
    tapes.py                tape schema and parquet I/O
    context.py              lazily-loaded per-regime tapes + output plumbing
    stats.py                shared estimators (ACF, power-law and log fits,
                            exponential recovery, variance ratio, Hill, OLS)
    plotting.py             shared figure style
    validate.py             data-quality and reconstruction validation section
    report.py               SUMMARY.md assembly
  sffacts/
    fact05_liquidity_cost.py     P0-C   liquidity-cost curve / cumulative depth
    fact06_spread.py             P0-C   spread distribution + state dependence
    fact07_resiliency.py         P0-C   recovery after large aggressive trades
    fact08_ofi.py                P0-C   order-flow imbalance -> price response
    fact09_response.py           P0-C   trade response function R(l)
    fact10_sign_memory.py        P0-C   long memory of order signs
    fact11_diffusion.py          P0-C   persistent flow + diffusive prices
    fact12_selective.py          P0-C/P1 selective liquidity taking
    fact13_queue_imbalance.py    P1     queue-imbalance predictability
    fact14_volatility.py         P1     volatility clustering
    fact16_trade_size.py         P1     trade-size distribution
    fact17_time_of_day.py        P2     24/7 intraday structure
    fact_meta_impact.py          P0-V   metaorder impact PROXY (facts 1-3)

    -- added 2026-09-05, porting the tests in proxy.ipynb and the ZJ deck --
    fact08b_ofi_tfi.py           P0-C   clock-window OFI vs TFI; beta ~ 1/depth
    fact09b_conditional_response.py P0-C R(l) in price units, R(v,1), R+-(1)
    fact18_return_scaling.py     P0-C   sigma(tau) ~ tau^H, and H for tau >= 2 s
    fact19_arrivals.py           P0-C   interarrival distribution + summary stats
    fact20_book_shape.py         P0-C   tick spread, L1 depth, depth profile
    fact_meta_notebook.py        P0-V   the proxy.ipynb battery x 3 constructions
  cache/<regime>/           intermediate tapes (rebuildable; safe to delete)
  results/
    normal/  stress/  comparison/    figures + tables, one set per regime
    SUMMARY.md                       every headline number vs its literature target
    summary_metrics.csv              the same table, machine-readable
    manifest.json                    index of every output produced
    archive_2026-08-29_run/          the previous run, kept verbatim
```

Output files are named `<fact>_<slug>__<regime>.<ext>`, e.g.
`fact05_liquidity_cost_and_depth__normal.png`,
`fact05_cost_curve__stress.csv`, `fact07_resiliency__compare.png`.

### The tapes

| Tape | Rows per week | Contents |
|---|---|---|
| `trades` | 0.19M / 0.21M | one row per **aggressive order**, with the exchange-time-aligned pre-trade book: best quotes, cumulative depth in six price bands, and the full virtual-market-order cost curve at ten sizes |
| `quotes` | 4.5M / 6.2M | one row per change in the top of book: quotes, sizes, and depth within 10 bps |
| `fills` | 0.44M / 0.50M | one row per printed trade |

Because stage 2 reads only the tapes, adding a stylized fact or re-styling a plot
costs seconds, not another pass over 160M rows.

---

## Fact selection

All P0-C calibration facts are implemented, plus every feasible P1/P2 fact, plus
a clearly-labelled proxy for the P0-V intervention-validation facts.

**Deliberately not implemented, with reasons:**

- **Fact 15 (cross-venue fragmentation / arbitrage)** — requires a second venue.
  This dataset is Kraken-only, so nothing honest can be said about cross-exchange
  arbitrage or the common price component.
- **Facts 1–4 as literal metaorder studies** — require parent-order labels, which
  no public feed carries. Donier & Bonart had account-level data; we do not.

What is provided instead is `fact_meta_impact.py`, which builds
**pseudo-metaorders** from runs of same-signed aggressive orders arriving close
together — the observable footprint of order splitting — and measures concavity
of impact in size, concavity along the execution trajectory, and post-completion
decay. Its limitations are reported alongside its numbers rather than hidden:

- a run may merge several genuine parents that happened to trade together, or
  split one parent that paused longer than the gap tolerance;
- because a run is defined by same-signed flow, its **participation rate is
  mechanically near 1**, so the participation axis of the fact-4 impact surface
  is narrow. Size and duration are measured properly.

Following the source document's methodological caveat, no exponent is assumed:
both a power law and a logarithmic form are fitted and compared by R², and the
estimated `delta` is reported with its standard error rather than pinned at 0.5.

The post-completion decay is reported both raw and **drift-adjusted** against a
random-time control with the same sign vector, because over a directional week
the market's own drift moves the mid regardless of what any metaorder did.

---

## The 2026-09-05 additions

Six modules were added to cover the tests in `proxy.ipynb` and
`Stylied facts ZJ.pdf` that this framework did not already run.
`PROGRESS_RECORD.md` holds the full slide-by-slide and cell-by-cell coverage
audit, the conventions each new number uses, and what was deliberately left
out. The short version:

| From | Test | New module |
|---|---|---|
| ZJ p3 | interarrival distribution, clustering, and the summary-statistics table | `fact19_arrivals` |
| ZJ p5–p7 | spread **in ticks**, L1 depth distribution, depth profile away from the touch | `fact20_book_shape` |
| ZJ p8–p10 | Δmid ~ OFI on 1/5/10/30/60 s **clock** windows, OFI vs TFI vs joint, β against 1/depth | `fact08b_ofi_tfi` |
| ZJ p12–p14 | R(l) in price units, R(v,1) against v/V̄_best, and the sign-conditioned R±(1) | `fact09b_conditional_response` |
| notebook 7, 9 | σ(τ) ~ τ^H on a 100 ms grid, and the refit above 2 s | `fact18_return_scaling` |
| notebook 2–7, 11–13 | broken power law, duration scaling, trajectory, propagator decay on z = t/T, shuffled-sign null, volume clock ν, joint Q–T regressions | `fact_meta_notebook` |

The estimators those tests need live in `sfcore/fits.py`. They are numpy-only:
the broken power law is linear in its two slopes once the breakpoint is fixed,
and the propagator is linear in its amplitude once β is fixed, so both are
solved exactly on a dense grid of the one awkward parameter rather than handed
to an optimiser.

### Facts 1–4 are run over three proxy constructions, not one

Metaorder impact is proxy evidence, so the construction is a variable. Every
figure and every row of `fact_meta_nb_proxy_battery_summary__compare.csv`
carries all three:

- `current_run` — this framework's own pseudo-metaorder, a run of same-sign
  aggressive orders separated by less than `PSEUDO_METAORDER_GAP_S`;
- `random_n6` — proxy.ipynb's mapping, and Maitrier et al. arXiv:2503.18199:
  assign each order to one of six synthetic traders at random, then cut each
  trader's stream at its own sign changes;
- `maitrier_threshold` — the local `Maitrier et al. (2025).pdf`
  (arXiv:2509.05065) Algorithm 2: split by side, draw a child count from a
  truncated power law, walk forward on exponential waiting times, and stop when
  the next same-sign trade overshoots the target.

All three are built per UTC day by `sfcore/metaorder_proxies.py` and then
measured by identical code, so a difference between them is a difference
between grouping operators and nothing else.

**The notebook's `I_norm > 0` pre-filter is not applied.** It selects on the
outcome, so it estimates the impact of metaorders that happened to be followed
by a favourable move rather than the average signed impact of a metaorder — on
this data it roughly doubles the apparent concavity exponent. Every primary
result keeps negative and zero impacts; the filtered version is still computed
and reported beside it as `selection = positive_only`, so the size of the effect
is visible rather than hidden.

### Where these outputs disagree with the source documents

They frequently do, and that is the point of running them. The largest
divergence is OFI vs TFI: on this data OFI explains 0.31–0.61 of the
contemporaneous mid change against 0.03–0.07 for TFI, with a positive slope
rising in 1/depth — the ordering and the sign that Cont, Kukanov & Stoikov
predict, and the reverse of what ZJ p9 report. The likely cause is the quote
input rather than the market, since OFI here comes from a full L3
reconstruction read at packet boundaries and aligned on exchange time. The
findings section of `PROGRESS_RECORD.md` lists the rest.

None of these figures reproduces either source document. ZJ cover
BTC/ETH/SOL/DOGE on 2026-08-25 and the notebook's saved output is DOGE_USD on
that same day; this framework measures Kraken BTC/USD over two weeks in July
and August. Every figure with a counterpart carries the source document's
numbers in its caption as a reference point, not as a target.
